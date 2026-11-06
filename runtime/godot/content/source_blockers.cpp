#include "source_blockers.hpp"

#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/json.hpp>
#include <godot_cpp/classes/physics_server3d.hpp>
#include <godot_cpp/classes/thread.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/basis.hpp>
#include <godot_cpp/variant/quaternion.hpp>
#include <godot_cpp/variant/transform3d.hpp>
#include <godot_cpp/variant/vector3.hpp>

#include <cmath>
#include <utility>

namespace godot {
namespace {
constexpr int64_t PLAYER_MASK = OVSourceBlockers::PLAYER_BLOCKER_TYPE | OVSourceBlockers::VEHICLE_BLOCKER_TYPE;
constexpr int64_t VEHICLE_MASK = OVSourceBlockers::VEHICLE_BLOCKER_TYPE;
const char *const SCHEMA = "ovu.source-blockers.v1";

Dictionary failure(const String &code, const String &object_id = String()) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = code;
    if (!object_id.is_empty()) result["object_id"] = object_id;
    return result;
}

bool number(const Variant &value) {
    return (value.get_type() == Variant::INT || value.get_type() == Variant::FLOAT) && std::isfinite(static_cast<double>(value));
}

/** JSON integers arrive as floats; only exact non-negative integers count. */
bool integer(const Variant &value, int64_t &out) {
    if (!number(value)) return false;
    const double raw = value;
    if (raw < 0.0 || raw != std::floor(raw) || raw > 9.0e15) return false;
    out = static_cast<int64_t>(raw);
    return true;
}

bool numbers(const Variant &value, int64_t size, double *out) {
    if (value.get_type() != Variant::ARRAY) return false;
    const Array items = value;
    if (items.size() != size) return false;
    for (int64_t i = 0; i < size; ++i) {
        if (!number(items[i])) return false;
        out[i] = items[i];
    }
    return true;
}

bool safe_relative(const String &path) {
    return !path.is_empty() && !path.contains("..") && !path.begins_with("/") && !path.contains("://") && !path.contains("\\");
}

/** The record's box as {transform, size}, or false when malformed. */
bool record_box(const Dictionary &row, Transform3D &transform, Vector3 &size) {
    const Variant raw_body = row.get("body_transform", Variant());
    const Variant raw_shape = row.get("shape", Variant());
    if (raw_body.get_type() != Variant::DICTIONARY || raw_shape.get_type() != Variant::DICTIONARY) return false;
    const Dictionary body = raw_body;
    const Dictionary shape = raw_shape;
    double p[3], q[4], s[3], c[3];
    if (!numbers(body.get("position", Variant()), 3, p) || !numbers(body.get("quaternion", Variant()), 4, q) ||
            !numbers(shape.get("size", Variant()), 3, s) || !numbers(shape.get("center", Variant()), 3, c)) return false;
    if (String(shape.get("type", "")) != "BoxShape3D" || s[0] <= 0.0 || s[1] <= 0.0 || s[2] <= 0.0) return false;
    const double length = std::sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3]);
    if (std::abs(length - 1.0) > 1e-6) return false;
    const Basis basis(Quaternion(q[0] / length, q[1] / length, q[2] / length, q[3] / length));
    transform = Transform3D(basis, Vector3(p[0], p[1], p[2])) * Transform3D(Basis(), Vector3(c[0], c[1], c[2]));
    size = Vector3(s[0], s[1], s[2]);
    return true;
}
} // namespace

void OVSourceBlockers::_bind_methods() {
    ClassDB::bind_static_method("OVSourceBlockers", D_METHOD("collect", "world_doc", "world_root", "verify_hashes"),
        &OVSourceBlockers::collect, DEFVAL(true));
    ClassDB::bind_method(D_METHOD("attach", "space", "collected", "player_layer"), &OVSourceBlockers::attach);
    ClassDB::bind_method(D_METHOD("reset"), &OVSourceBlockers::reset);
    ClassDB::bind_method(D_METHOD("is_attached"), &OVSourceBlockers::is_attached);
}

void OVSourceBlockers::free_rids(std::vector<RID> &rids) {
    PhysicsServer3D *server = PhysicsServer3D::get_singleton();
    if (server != nullptr) {
        for (auto it = rids.rbegin(); it != rids.rend(); ++it) {
            if (it->is_valid()) server->free_rid(*it);
        }
    }
    rids.clear();
}

void OVSourceBlockers::_notification(int what) {
    if (what != NOTIFICATION_PREDELETE || owned_rids.empty()) return;
    if (Thread::is_main_thread()) free_rids(owned_rids);
}

bool OVSourceBlockers::reset() {
    if (!Thread::is_main_thread()) return false;
    free_rids(owned_rids);
    attached = false;
    return true;
}

Dictionary OVSourceBlockers::collect(const Dictionary &world_doc, const String &world_root, bool verify_hashes) {
    const Variant raw_objects = world_doc.get("objects", Dictionary());
    if (raw_objects.get_type() != Variant::DICTIONARY) return failure("catalog_invalid");
    const Dictionary objects = raw_objects;
    Dictionary expected;  // object_id -> catalog object
    const Array object_values = objects.values();
    for (int64_t i = 0; i < object_values.size(); ++i) {
        if (object_values[i].get_type() != Variant::DICTIONARY) continue;
        const Dictionary object = object_values[i];
        if (String(object.get("collision_profile", "")) == "blocker") expected[String(object.get("object_id", ""))] = object;
    }
    const Variant raw_entry = world_doc.get("blockers", Variant());
    Dictionary stats;
    Dictionary result;
    if (raw_entry.get_type() != Variant::DICTIONARY) {
        if (!expected.is_empty()) return failure("blocker_catalog_missing", String(expected.keys()[0]));
        stats["player"] = 0;
        stats["vehicle"] = 0;
        result["ok"] = true;
        result["player"] = Array();
        result["vehicle"] = Array();
        result["stats"] = stats;
        return result;
    }
    const Dictionary entry = raw_entry;
    const String records_rel = entry.get("records_file", "");
    if (String(entry.get("schema", "")) != SCHEMA || !safe_relative(records_rel)) return failure("blocker_catalog_invalid");
    const String records_path = world_root.path_join(records_rel);
    if (!FileAccess::file_exists(records_path)) return failure("blocker_records_missing");
    if (verify_hashes) {
        const String sha = entry.get("records_sha256", "");
        if (sha.length() != 64 || FileAccess::get_sha256(records_path) != sha) return failure("blocker_hash_mismatch");
    }
    const Variant parsed = JSON::parse_string(FileAccess::get_file_as_string(records_path));
    if (parsed.get_type() != Variant::DICTIONARY) return failure("blocker_records_invalid");
    const Dictionary document = parsed;
    if (String(document.get("schema", "")) != SCHEMA || document.get("records", Variant()).get_type() != Variant::ARRAY) {
        return failure("blocker_records_invalid");
    }
    if (world_doc.has("world_id") && String(document.get("world_id", "")) != String(world_doc["world_id"])) return failure("blocker_records_invalid");

    const Array rows = document["records"];
    Dictionary by_id;
    for (int64_t i = 0; i < rows.size(); ++i) {
        if (rows[i].get_type() != Variant::DICTIONARY) return failure("blocker_records_invalid");
        const Dictionary row = rows[i];
        const String object_id = row.get("object_id", "");
        if (!expected.has(object_id)) return failure("blocker_object_unexpected", object_id);
        if (by_id.has(object_id)) return failure("blocker_object_duplicate", object_id);
        by_id[object_id] = row;
    }
    Array ids = expected.keys();
    ids.sort();
    Array player;
    Array vehicle;
    for (int64_t i = 0; i < ids.size(); ++i) {
        const String object_id = ids[i];
        if (!by_id.has(object_id)) return failure("blocker_object_missing", object_id);
        const Dictionary row = by_id[object_id];
        const Dictionary object = expected[object_id];
        const String cls = row.get("class", "");
        int64_t mask = -1;
        if (!integer(row.get("source_type_mask", Variant()), mask) || cls != String(object.get("class", ""))) {
            return failure("blocker_type_invalid", object_id);
        }
        const Variant raw_collider = object.get("blocker_collider", Variant());
        int64_t catalog_mask = -1;
        if (raw_collider.get_type() != Variant::DICTIONARY || !integer(Dictionary(raw_collider).get("source_type_mask", Variant()), catalog_mask) ||
                catalog_mask != mask) return failure("blocker_type_invalid", object_id);
        const bool is_player = cls == "ClientEditPlayerBlocker" && String(row.get("kind", "")) == "player" && mask == PLAYER_MASK;
        const bool is_vehicle = cls == "ClientEditVehicleBlocker" && String(row.get("kind", "")) == "vehicle" && mask == VEHICLE_MASK;
        if (!is_player && !is_vehicle) return failure("blocker_type_invalid", object_id);
        Transform3D transform;
        Vector3 size;
        if (!record_box(row, transform, size)) return failure("blocker_geometry_invalid", object_id);
        Dictionary blocker;
        blocker["object_id"] = object_id;
        blocker["class"] = cls;
        blocker["source_type_mask"] = mask;
        blocker["transform"] = transform;
        blocker["size"] = size;
        ((mask & PLAYER_BLOCKER_TYPE) != 0 ? player : vehicle).push_back(blocker);
    }
    int64_t player_count = -1, vehicle_count = -1;
    if (!integer(entry.get("player_count", Variant()), player_count) || !integer(entry.get("vehicle_count", Variant()), vehicle_count) ||
            player_count != player.size() || vehicle_count != vehicle.size()) return failure("blocker_count_mismatch");
    stats["player"] = player.size();
    stats["vehicle"] = vehicle.size();
    result["ok"] = true;
    result["player"] = player;
    result["vehicle"] = vehicle;
    result["stats"] = stats;
    return result;
}

Dictionary OVSourceBlockers::attach(const RID &space, const Dictionary &collected, int64_t player_layer) {
    if (!Thread::is_main_thread()) return failure("main_thread_required");
    if (attached) return failure("already_attached");
    if (!space.is_valid() || !bool(collected.get("ok", false)) || collected.get("player", Variant()).get_type() != Variant::ARRAY ||
            collected.get("vehicle", Variant()).get_type() != Variant::ARRAY) return failure("blockers_not_collected");
    if (player_layer <= 0 || player_layer > 0xffffffffLL) return failure("player_layer_invalid");
    PhysicsServer3D *server = PhysicsServer3D::get_singleton();
    if (server == nullptr) return failure("physics_server_unavailable");

    std::vector<RID> staged;
    Dictionary body_objects;
    const Array player = collected["player"];
    for (int64_t i = 0; i < player.size(); ++i) {
        const Dictionary blocker = player[i];
        const RID shape = server->box_shape_create();
        const RID body = shape.is_valid() ? server->body_create() : RID();
        if (shape.is_valid()) staged.push_back(shape);
        if (!body.is_valid()) {
            free_rids(staged);
            return failure("physics_allocation_failed");
        }
        staged.push_back(body);
        server->shape_set_data(shape, Vector3(blocker["size"]) * 0.5);
        server->body_set_mode(body, PhysicsServer3D::BODY_MODE_STATIC);
        server->body_add_shape(body, shape);
        server->body_set_collision_layer(body, static_cast<uint32_t>(player_layer));
        server->body_set_collision_mask(body, 0);
        server->body_set_state(body, PhysicsServer3D::BODY_STATE_TRANSFORM, blocker["transform"]);
        server->body_set_space(body, space);
        body_objects[body] = blocker["object_id"];
    }
    owned_rids = std::move(staged);
    attached = true;
    Dictionary result;
    result["ok"] = true;
    result["body_objects"] = body_objects;
    result["player_bodies"] = player.size();
    result["vehicle_blockers"] = Array(collected["vehicle"]).duplicate(true);
    return result;
}

} // namespace godot
