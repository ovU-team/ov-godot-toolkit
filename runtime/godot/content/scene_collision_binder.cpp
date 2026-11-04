#include "scene_collision_binder.hpp"

#include <godot_cpp/classes/node.hpp>
#include <godot_cpp/classes/static_body3d.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/rid.hpp>
#include <godot_cpp/variant/typed_array.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <vector>

namespace godot {
namespace {

Dictionary make_error(const String &code) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = code;
    return result;
}

Dictionary make_error_object(const String &code, const String &object_id) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = code;
    result["object_id"] = object_id;
    return result;
}

} // namespace

void OVSceneCollisionBinder::_bind_methods() {
    ClassDB::bind_static_method(
        "OVSceneCollisionBinder",
        D_METHOD("prepare_world_bodies", "world", "catalog", "interior_group", "interior_mask"),
        &OVSceneCollisionBinder::prepare_world_bodies,
        DEFVAL("sli008_placed_interior"),
        DEFVAL(1 << 19)
    );
}

Dictionary OVSceneCollisionBinder::prepare_world_bodies(
    Node3D *world,
    const Dictionary &catalog,
    const String &interior_group,
    int64_t interior_mask
) {
    // 1. If world == nullptr || !world->is_inside_tree(), return error
    if (world == nullptr || !world->is_inside_tree()) {
        return make_error("collision_world_not_in_tree");
    }

    // 2. Extract assets and objects dictionaries
    const Dictionary assets = catalog.get("assets", Dictionary());
    const Dictionary objects = catalog.get("objects", Dictionary());

    // 3. Build eligible (Dictionary): for each value in objects.values()
    Dictionary eligible;
    const Array object_values = objects.values();
    for (int64_t i = 0; i < object_values.size(); ++i) {
        const Dictionary entry = object_values[i];
        const String asset_id = String(entry.get("asset_id", ""));
        const Dictionary asset = assets.get(asset_id, Dictionary());
        if (String(asset.get("kind", "")) != "interior" ||
            String(entry.get("collision_profile", "source")) == "none") {
            continue;
        }
        const Dictionary resource = asset.get("resource", Dictionary());
        const Dictionary collision = resource.get("collision", Dictionary());
        if (String(collision.get("status", "")) == "source" &&
            int64_t(collision.get("shape_count", 0)) > 0) {
            eligible[String(entry.get("object_id", ""))] = true;
        }
    }

    // 4. Traverse StaticBody3D children
    Dictionary owners;
    Dictionary present;
    std::vector<StaticBody3D *> bodies;

    const TypedArray<Node> found = world->find_children("*", "StaticBody3D", true, false);
    for (int64_t i = 0; i < found.size(); ++i) {
        StaticBody3D *body = Object::cast_to<StaticBody3D>(found[i]);
        if (body == nullptr) {
            continue;
        }
        Node *parent = body->get_parent();
        if (parent != nullptr && parent->is_in_group(interior_group)) {
            const String object_id = String(parent->get_meta("object_id", ""));
            if (object_id.is_empty()) {
                return make_error("interior_object_identity_missing");
            }
            if (!eligible.has(object_id)) {
                return make_error_object("interior_collision_instance_unexpected", object_id);
            }
            if (present.has(object_id)) {
                return make_error_object("interior_collision_instance_duplicate", object_id);
            }
            owners[body->get_rid()] = object_id;
            present[object_id] = true;
            bodies.push_back(body);
        } else if ((body->get_collision_layer() & static_cast<uint32_t>(interior_mask)) != 0) {
            return make_error("interior_query_layer_conflict");
        }
    }

    // 5. Check that every object_id in eligible.keys() is in present
    const Array eligible_keys = eligible.keys();
    for (int64_t i = 0; i < eligible_keys.size(); ++i) {
        const String object_id = eligible_keys[i];
        if (!present.has(object_id)) {
            return make_error_object("interior_collision_instance_missing", object_id);
        }
    }

    // 6. Only after all validations pass, update collision layer for each body
    for (StaticBody3D *body : bodies) {
        body->set_collision_layer(body->get_collision_layer() | static_cast<uint32_t>(interior_mask));
    }

    // 7. Return success result
    Dictionary result;
    result["ok"] = true;
    result["owners"] = owners;
    result["interior_bodies"] = static_cast<int64_t>(bodies.size());
    return result;
}

} // namespace godot
