#include "static_shape_collision.hpp"

#include <godot_cpp/classes/concave_polygon_shape3d.hpp>
#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/json.hpp>
#include <godot_cpp/classes/resource_loader.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/basis.hpp>
#include <godot_cpp/variant/packed_vector3_array.hpp>
#include <godot_cpp/variant/transform3d.hpp>
#include <godot_cpp/variant/vector3.hpp>

#include <cmath>

namespace godot {
namespace {
constexpr double EPSILON_SCALE = 1e-6;

Dictionary failure(const String &code, const String &object_id) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = code;
    result["object_id"] = object_id;
    return result;
}

bool finite_number(const Variant &value) {
    return (value.get_type() == Variant::INT || value.get_type() == Variant::FLOAT) && std::isfinite(static_cast<double>(value));
}

bool finite_array(const Variant &value, int64_t size) {
    if (value.get_type() != Variant::ARRAY) return false;
    const Array items = value;
    if (items.size() != size) return false;
    for (int64_t i = 0; i < size; ++i) if (!finite_number(items[i])) return false;
    return true;
}

Vector3 to_vec3(const Array &value) {
    return Vector3(static_cast<double>(value[0]), static_cast<double>(value[1]), static_cast<double>(value[2]));
}

bool safe_relative(const String &path) {
    return !path.is_empty() && !path.contains("..") && !path.begins_with("/") && !path.contains("://") && !path.contains("\\");
}

bool is_interior(const Dictionary &object, const Dictionary &assets) {
    const String cls = object.get("class", "");
    if (cls == "ClientEditInteriorInstance" || cls == "InteriorInstance") return true;
    const Variant asset = assets.get(object.get("asset_id", ""), Variant());
    return asset.get_type() == Variant::DICTIONARY && String(Dictionary(asset).get("kind", "")) == "interior";
}

} // namespace

bool OVStaticShapeCollision::catalog_placement(const Variant &raw, Transform3D &out, double &angle, Vector3 &scale) {
    if (raw.get_type() != Variant::DICTIONARY) return false;
    const Dictionary tr = raw;
    if (!finite_array(tr.get("position", Variant()), 3) || !finite_array(tr.get("scale", Variant()), 3) ||
            !finite_array(tr.get("rotation", Variant()), 4)) return false;
    scale = to_vec3(tr["scale"]);
    if (std::abs(scale.x) < EPSILON_SCALE || std::abs(scale.y) < EPSILON_SCALE || std::abs(scale.z) < EPSILON_SCALE) return false;
    const Array rotation = tr["rotation"];
    const Vector3 axis = to_vec3(rotation);
    angle = rotation[3];
    Basis basis;
    if (axis.length() > EPSILON_SCALE) basis = Basis(axis.normalized(), angle);
    else if (std::abs(angle) > EPSILON_SCALE) return false;
    out = Transform3D(basis * Basis::from_scale(scale), to_vec3(tr["position"]));
    return true;
}

void OVStaticShapeCollision::_bind_methods() {
    ClassDB::bind_static_method("OVStaticShapeCollision", D_METHOD("collect", "world_doc", "world_root", "verify_hashes"),
        &OVStaticShapeCollision::collect, DEFVAL(true));
}

Dictionary OVStaticShapeCollision::collect(const Dictionary &world_doc, const String &world_root, bool verify_hashes) {
    const Variant raw_objects = world_doc.get("objects", Dictionary());
    const Variant raw_assets = world_doc.get("assets", Dictionary());
    if (raw_objects.get_type() != Variant::DICTIONARY || raw_assets.get_type() != Variant::DICTIONARY) return failure("catalog_invalid", "");
    const Dictionary objects = raw_objects;
    const Dictionary assets = raw_assets;
    Array ids = objects.keys();
    ids.sort();

    Dictionary loaded;  // asset_id -> {faces, backface_collision, shape_resource, shape_sha256}
    Array instances;
    Array unclear;
    int64_t unknown = 0, none = 0, blocked = 0, other = 0, triangles = 0;
    for (int64_t i = 0; i < ids.size(); ++i) {
        if (objects[ids[i]].get_type() != Variant::DICTIONARY) continue;
        const Dictionary object = objects[ids[i]];
        if (is_interior(object, assets)) continue;
        const String object_id = object.get("object_id", "");
        const String profile = object.get("collision_profile", "unknown");
        if (profile == "unknown") { ++unknown; continue; }
        if (profile == "none") { ++none; continue; }
        if (profile == "blocked") { ++blocked; unclear.push_back(object_id); continue; }
        if (profile != "source") { ++other; continue; }

        const String asset_id = object.get("asset_id", "");
        if (!loaded.has(asset_id)) {
            const Variant raw_asset = assets.get(asset_id, Variant());
            if (raw_asset.get_type() != Variant::DICTIONARY) return failure("static_collision_asset_missing", object_id);
            const Dictionary asset = raw_asset;
            const Variant raw_resource = asset.get("resource", Variant());
            if (raw_resource.get_type() != Variant::DICTIONARY) return failure("static_collision_asset_missing", object_id);
            const String metadata_rel = Dictionary(raw_resource).get("metadata", "");
            if (!safe_relative(metadata_rel)) return failure("static_collision_asset_missing", object_id);
            const String metadata_path = world_root.path_join(metadata_rel);
            if (!FileAccess::file_exists(metadata_path)) return failure("static_collision_missing", object_id);
            const Variant parsed = JSON::parse_string(FileAccess::get_file_as_string(metadata_path));
            if (parsed.get_type() != Variant::DICTIONARY) return failure("static_collision_metadata_invalid", object_id);
            const Variant raw_collision = Dictionary(parsed).get("collision", Variant());
            if (raw_collision.get_type() != Variant::DICTIONARY) return failure("static_collision_metadata_invalid", object_id);
            const Dictionary collision = raw_collision;
            if (String(collision.get("status", "")) != "source") return failure("static_collision_status_mismatch", object_id);
            const String shape_rel = collision.get("shape_resource", "");
            const String shape_sha = collision.get("shape_sha256", "");
            if (!safe_relative(shape_rel)) return failure("static_collision_metadata_invalid", object_id);
            const String shape_path = world_root.path_join(shape_rel);
            if (verify_hashes) {
                const Variant source = collision.get("source", Dictionary());
                const String source_sha = source.get_type() == Variant::DICTIONARY ? String(Dictionary(source).get("sha256", "")) : String();
                if (source_sha.length() != 64 || source_sha != String(asset.get("source_sha256", "")) ||
                        metadata_rel.get_file().get_basename() != source_sha) return failure("static_collision_hash_mismatch", object_id);
                if (!FileAccess::file_exists(shape_path) || shape_sha.length() != 64 || FileAccess::get_sha256(shape_path) != shape_sha)
                    return failure("static_collision_hash_mismatch", object_id);
            }
            const Ref<ConcavePolygonShape3D> shape = ResourceLoader::get_singleton()->load(shape_path, "ConcavePolygonShape3D");
            if (shape.is_null()) return failure("static_collision_missing", object_id);
            const PackedVector3Array faces = shape->get_faces();
            if (faces.is_empty() || faces.size() % 3 != 0) return failure("static_collision_shape_invalid", object_id);
            for (int64_t f = 0; f < faces.size(); ++f) if (!faces[f].is_finite()) return failure("static_collision_shape_invalid", object_id);
            Dictionary entry;
            entry["faces"] = faces;
            entry["backface_collision"] = shape->is_backface_collision_enabled();
            entry["shape_resource"] = shape_rel;
            entry["shape_sha256"] = shape_sha;
            loaded[asset_id] = entry;
        }
        Transform3D transform;
        double angle = 0.0;
        Vector3 scale;
        if (!catalog_placement(object.get("transform", Variant()), transform, angle, scale)) return failure("static_collision_transform_invalid", object_id);
        const Dictionary shape = loaded[asset_id];
        Dictionary instance;
        instance["object_id"] = object_id;
        instance["asset_id"] = asset_id;
        instance["transform"] = transform;
        instance["rotation_angle"] = angle;
        instance["scale"] = scale;
        instance["faces"] = shape["faces"];
        instance["backface_collision"] = shape["backface_collision"];
        instance["shape_resource"] = shape["shape_resource"];
        instance["shape_sha256"] = shape["shape_sha256"];
        instances.push_back(instance);
        triangles += PackedVector3Array(shape["faces"]).size() / 3;
    }
    Dictionary stats;
    stats["source_meshes"] = instances.size();
    stats["assets"] = loaded.size();
    stats["triangles"] = triangles;
    stats["no_collider_unknown"] = unknown;
    stats["no_collider_none"] = none;
    stats["no_collider_blocked"] = blocked;
    stats["other_profiles"] = other;
    Dictionary result;
    result["ok"] = true;
    result["instances"] = instances;
    result["stats"] = stats;
    result["unclear_source"] = unclear;
    return result;
}

} // namespace godot
