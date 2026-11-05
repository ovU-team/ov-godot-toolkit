#include "interior_physics_world.hpp"

#include <godot_cpp/classes/physics_server3d.hpp>
#include <godot_cpp/classes/thread.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/core/math.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/packed_float32_array.hpp>
#include <godot_cpp/variant/packed_int32_array.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>
#include <godot_cpp/variant/packed_vector3_array.hpp>
#include <godot_cpp/variant/transform3d.hpp>
#include <godot_cpp/variant/vector3.hpp>

#include <utility>

namespace godot {
namespace {
Dictionary configure_error(const String &code) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = code;
    return result;
}
} // namespace

void OVInteriorPhysicsWorld::_bind_methods() {
    ClassDB::bind_method(D_METHOD("configure", "validated_instances"), &OVInteriorPhysicsWorld::configure);
    ClassDB::bind_method(D_METHOD("reset"), &OVInteriorPhysicsWorld::reset);
    ClassDB::bind_method(D_METHOD("is_configured"), &OVInteriorPhysicsWorld::is_configured);
}

void OVInteriorPhysicsWorld::free_rids(std::vector<RID> &rids) {
    PhysicsServer3D *server = PhysicsServer3D::get_singleton();
    if (server != nullptr) {
        for (auto it = rids.rbegin(); it != rids.rend(); ++it) {
            if (it->is_valid()) server->free_rid(*it);
        }
    }
    rids.clear();
}

void OVInteriorPhysicsWorld::_notification(int what) {
    if (what != NOTIFICATION_PREDELETE || owned_rids.empty()) return;
    if (Thread::is_main_thread()) free_rids(owned_rids);
}

bool OVInteriorPhysicsWorld::reset() {
    if (!Thread::is_main_thread()) return false;
    free_rids(owned_rids);
    configured = false;
    return true;
}

Dictionary OVInteriorPhysicsWorld::configure(const Array &validated_instances) {
    if (!Thread::is_main_thread()) return configure_error("main_thread_required");
    if (configuration_consumed || configured) return configure_error("already_configured");

    PhysicsServer3D *server = PhysicsServer3D::get_singleton();
    if (server == nullptr) return configure_error("physics_server_unavailable");

    std::vector<RID> staged_rids;
    auto fail = [&staged_rids](const String &code) {
        OVInteriorPhysicsWorld::free_rids(staged_rids);
        return configure_error(code);
    };

    const RID space = server->space_create();
    if (!space.is_valid()) return fail("physics_allocation_failed");
    staged_rids.push_back(space);
    server->space_set_active(space, true);

    Dictionary asset_hulls;
    Dictionary asset_meshes;
    Dictionary asset_shapes;
    Dictionary body_objects;
    PackedFloat32Array aabb;
    PackedInt32Array owner;
    PackedStringArray object_ids;
    PackedByteArray axis_aligned;
    Array flagged_object_ids;
    int64_t asset_count = 0;
    int64_t instance_count = 0;
    int64_t hull_count = 0;
    int64_t non_uniform_count = 0;
    int64_t empty_collision_instances = 0;
    int64_t mesh_instances = 0;

    for (int64_t instance_index = 0; instance_index < validated_instances.size(); ++instance_index) {
        const Variant raw_instance = validated_instances[instance_index];
        if (raw_instance.get_type() != Variant::DICTIONARY) return fail("instance_invalid");
        const Dictionary instance = raw_instance;
        const Variant raw_asset_id = instance.get("asset_id", Variant());
        const Variant raw_object_id = instance.get("object_id", Variant());
        if (raw_asset_id.get_type() != Variant::STRING || raw_object_id.get_type() != Variant::STRING) return fail("instance_invalid");
        const String asset_id = raw_asset_id;
        const String object_id = raw_object_id;

        if (!asset_hulls.has(asset_id)) {
            const Variant raw_faces = instance.get("faces", Variant());
            if (raw_faces.get_type() == Variant::PACKED_VECTOR3_ARRAY) {
                const PackedVector3Array faces = raw_faces;
                if (faces.is_empty() || faces.size() % 3 != 0 || instance.has("hulls")) return fail("faces_invalid");
                const Variant backface = instance.get("backface_collision", true);
                if (backface.get_type() != Variant::BOOL) return fail("faces_invalid");
                Dictionary mesh;
                mesh["faces"] = faces;
                mesh["backface_collision"] = backface;
                Array meshes;
                meshes.push_back(mesh);
                asset_hulls[asset_id] = meshes;
                asset_meshes[asset_id] = true;
                ++asset_count;
            }
        }
        if (!asset_hulls.has(asset_id)) {
            const Variant raw_hulls = instance.get("hulls", Variant());
            if (raw_hulls.get_type() != Variant::ARRAY) return fail("instance_invalid");
            const Array hulls = raw_hulls;
            for (int64_t hull_index = 0; hull_index < hulls.size(); ++hull_index) {
                if (hulls[hull_index].get_type() != Variant::DICTIONARY) return fail("hull_invalid");
                const Dictionary hull = hulls[hull_index];
                if (hull.get("points", Variant()).get_type() != Variant::PACKED_VECTOR3_ARRAY) return fail("hull_invalid");
            }
            asset_hulls[asset_id] = hulls;
            ++asset_count;
        }

        const Array local_hulls = asset_hulls[asset_id];
        const bool concave = asset_meshes.has(asset_id);
        if (concave != (instance.get("faces", Variant()).get_type() == Variant::PACKED_VECTOR3_ARRAY)) return fail("instance_invalid");
        if (local_hulls.is_empty()) {
            ++empty_collision_instances;
            continue;
        }

        const Variant raw_transform = instance.get("transform", Variant());
        const Variant raw_angle = instance.get("rotation_angle", Variant());
        const Variant raw_scale = instance.get("scale", Variant());
        if (raw_transform.get_type() != Variant::TRANSFORM3D ||
                (raw_angle.get_type() != Variant::FLOAT && raw_angle.get_type() != Variant::INT) ||
                raw_scale.get_type() != Variant::VECTOR3) return fail("instance_invalid");
        const Transform3D transform = raw_transform;
        const double rotation_angle = static_cast<double>(raw_angle);
        const Vector3 scale = raw_scale;

        if (!asset_shapes.has(asset_id)) {
            Array shapes;
            for (int64_t hull_index = 0; hull_index < local_hulls.size(); ++hull_index) {
                const RID shape = concave ? server->concave_polygon_shape_create() : server->convex_polygon_shape_create();
                if (!shape.is_valid()) return fail("physics_allocation_failed");
                staged_rids.push_back(shape);
                const Dictionary hull = local_hulls[hull_index];
                if (concave) {
                    Dictionary data;
                    data["faces"] = hull["faces"];
                    data["backface_collision"] = hull["backface_collision"];
                    server->shape_set_data(shape, data);
                } else {
                    server->shape_set_data(shape, hull["points"]);
                }
                shapes.push_back(shape);
            }
            asset_shapes[asset_id] = shapes;
        }

        const RID body = server->body_create();
        if (!body.is_valid()) return fail("physics_allocation_failed");
        staged_rids.push_back(body);
        server->body_set_mode(body, PhysicsServer3D::BODY_MODE_STATIC);
        const Array shapes = asset_shapes[asset_id];
        for (int64_t shape_index = 0; shape_index < shapes.size(); ++shape_index) {
            server->body_add_shape(body, shapes[shape_index]);
        }
        server->body_set_state(body, PhysicsServer3D::BODY_STATE_TRANSFORM, transform);
        server->body_set_space(body, space);
        body_objects[body] = object_id;

        const int64_t object_index = object_ids.size();
        object_ids.push_back(object_id);
        axis_aligned.push_back(std::abs(rotation_angle) < 1.0e-9 ? 1 : 0);
        ++instance_count;
        if (concave) ++mesh_instances;
        if (!concave && !(Math::is_equal_approx(static_cast<double>(scale.x), static_cast<double>(scale.y)) &&
                Math::is_equal_approx(static_cast<double>(scale.x), static_cast<double>(scale.z)))) {
            ++non_uniform_count;
            flagged_object_ids.push_back(object_id);
        }

        for (int64_t hull_index = 0; hull_index < local_hulls.size(); ++hull_index) {
            const Dictionary hull = local_hulls[hull_index];
            const PackedVector3Array points = concave ? hull["faces"] : hull["points"];
            Vector3 wmin(Math::INF, Math::INF, Math::INF);
            Vector3 wmax(-Math::INF, -Math::INF, -Math::INF);
            for (int64_t point_index = 0; point_index < points.size(); ++point_index) {
                const Vector3 world_point = transform.xform(points[point_index]);
                wmin = wmin.min(world_point);
                wmax = wmax.max(world_point);
            }
            const float bounds[] = {wmin.x, wmin.y, wmin.z, wmax.x, wmax.y, wmax.z};
            for (float value : bounds) aabb.push_back(value);
            owner.push_back(static_cast<int32_t>(object_index));
            if (!concave) ++hull_count;
        }
    }

    Dictionary stats;
    stats["instances"] = instance_count;
    stats["hulls"] = hull_count;
    stats["non_uniform_scale_flagged"] = non_uniform_count;
    stats["flagged_object_ids"] = flagged_object_ids;
    stats["degenerate_hulls_skipped"] = 0;
    stats["empty_collision_instances"] = empty_collision_instances;
    stats["mesh_instances"] = mesh_instances;
    stats["assets"] = asset_count;

    owned_rids = std::move(staged_rids);
    configured = true;
    configuration_consumed = true;

    Dictionary result;
    result["ok"] = true;
    result["space"] = space;
    result["body_objects"] = body_objects.duplicate();
    result["aabb"] = aabb;
    result["owner"] = owner;
    result["object_ids"] = object_ids;
    result["axis_aligned"] = axis_aligned;
    result["stats"] = stats;
    return result;
}

} // namespace godot
