#include "scene_collision_binder.hpp"

#include "static_shape_collision.hpp"

#include <native_core/content_names.hpp>

#include <godot_cpp/classes/node.hpp>
#include <godot_cpp/classes/static_body3d.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/rid.hpp>
#include <godot_cpp/variant/typed_array.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <string_view>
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

bool is_interior_object(const Dictionary &entry, const Dictionary &assets) {
    const String cls = entry.get("class", "");
    if (cls == "ClientEditInteriorInstance" || cls == "InteriorInstance") return true;
    const Variant asset = assets.get(String(entry.get("asset_id", "")), Variant());
    return asset.get_type() == Variant::DICTIONARY && String(Dictionary(asset).get("kind", "")) == "interior";
}

/**
 * True when `node` is in `group` or in the group that spells the same name the other way (current or retired,
 * native_core/content_names.hpp), so scenes converted before the rename keep binding. O(1).
 */
bool in_group_either_spelling(const Node *node, const String &group) {
    if (group.is_empty()) return false;
    if (node->is_in_group(group)) return true;
    const std::string_view other = native_core::content_names::group_counterpart(group.utf8().get_data());
    return !other.empty() && node->is_in_group(String::utf8(other.data(), static_cast<int64_t>(other.size())));
}

/** Object id of a static collision body, or empty when the body is not one. */
String static_body_object_id(StaticBody3D *body, Node3D *world, const String &static_group) {
    const bool grouped = in_group_either_spelling(body, static_group);
    const bool named = body->get_parent() == world && String(body->get_name()).begins_with("Collision_");
    if (!grouped && !named) return String();
    const String meta = body->get_meta("object_id", "");
    if (!meta.is_empty()) return meta;
    return named ? String(body->get_name()).substr(10) : String("?");
}

} // namespace

void OVSceneCollisionBinder::_bind_methods() {
    ClassDB::bind_static_method(
        "OVSceneCollisionBinder",
        D_METHOD("prepare_static_shape_bodies", "world", "catalog", "query_mask", "static_group"),
        &OVSceneCollisionBinder::prepare_static_shape_bodies,
        DEFVAL(1 << 19),
        DEFVAL("placed_static_collision")
    );
    ClassDB::bind_static_method(
        "OVSceneCollisionBinder",
        D_METHOD("prepare_world_bodies", "world", "catalog", "interior_group", "interior_mask"),
        &OVSceneCollisionBinder::prepare_world_bodies,
        DEFVAL("placed_interior"),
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
            Transform3D placement;
            double angle = 0.0;
            Vector3 scale;
            if (!OVStaticShapeCollision::catalog_placement(entry.get("transform", Variant()), placement, angle, scale)) {
                return make_error_object("interior_collision_transform_invalid", String(entry.get("object_id", "")));
            }
            eligible[String(entry.get("object_id", ""))] = placement;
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
        if (parent != nullptr && in_group_either_spelling(parent, interior_group)) {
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
        } else if ((body->get_collision_layer() & static_cast<uint32_t>(interior_mask)) != 0 &&
                   static_body_object_id(body, world, "placed_static_collision").is_empty()) {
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

    // 6. Only after all validations pass, place and layer each body. The
    // catalog placement replaces the scene's quaternion form, whose float
    // basis differs from the authority's in the last bit. A top-level body
    // holds the placement as given; under its rotated parent it would be
    // rounded again through the parent's inverse.
    const Transform3D world_transform = world->get_global_transform();
    for (StaticBody3D *body : bodies) {
        body->set_as_top_level(true);
        body->set_global_transform(world_transform * Transform3D(eligible[String(owners[body->get_rid()])]));
        body->set_collision_layer(body->get_collision_layer() | static_cast<uint32_t>(interior_mask));
    }

    // 7. Return success result
    Dictionary result;
    result["ok"] = true;
    result["owners"] = owners;
    result["interior_bodies"] = static_cast<int64_t>(bodies.size());
    return result;
}

Dictionary OVSceneCollisionBinder::prepare_static_shape_bodies(
    Node3D *world,
    const Dictionary &catalog,
    int64_t query_mask,
    const String &static_group
) {
    if (world == nullptr || !world->is_inside_tree()) {
        return make_error("collision_world_not_in_tree");
    }
    const Dictionary assets = catalog.get("assets", Dictionary());
    const Dictionary objects = catalog.get("objects", Dictionary());
    Dictionary eligible;  // object_id -> catalog placement
    const Array object_values = objects.values();
    for (int64_t i = 0; i < object_values.size(); ++i) {
        if (object_values[i].get_type() != Variant::DICTIONARY) continue;
        const Dictionary entry = object_values[i];
        if (is_interior_object(entry, assets) || String(entry.get("collision_profile", "")) != "source") continue;
        Transform3D placement;
        double angle = 0.0;
        Vector3 scale;
        if (!OVStaticShapeCollision::catalog_placement(entry.get("transform", Variant()), placement, angle, scale)) {
            return make_error_object("static_collision_transform_invalid", String(entry.get("object_id", "")));
        }
        eligible[String(entry.get("object_id", ""))] = placement;
    }

    Dictionary owners;
    Dictionary present;
    std::vector<StaticBody3D *> bodies;
    const TypedArray<Node> found = world->find_children("*", "StaticBody3D", true, false);
    for (int64_t i = 0; i < found.size(); ++i) {
        StaticBody3D *body = Object::cast_to<StaticBody3D>(found[i]);
        if (body == nullptr) continue;
        const String object_id = static_body_object_id(body, world, static_group);
        if (object_id.is_empty()) continue;
        if (!eligible.has(object_id)) {
            return make_error_object("static_collision_instance_unexpected", object_id);
        }
        if (present.has(object_id)) {
            return make_error_object("static_collision_instance_duplicate", object_id);
        }
        owners[body->get_rid()] = object_id;
        present[object_id] = true;
        bodies.push_back(body);
    }
    const Array eligible_keys = eligible.keys();
    for (int64_t i = 0; i < eligible_keys.size(); ++i) {
        const String object_id = eligible_keys[i];
        if (!present.has(object_id)) {
            return make_error_object("static_collision_instance_missing", object_id);
        }
    }
    // The catalog placement replaces the scene's quaternion form so the
    // client's bodies carry the exact transforms the authority builds.
    const Transform3D world_transform = world->get_global_transform();
    for (StaticBody3D *body : bodies) {
        body->set_global_transform(world_transform * Transform3D(eligible[String(owners[body->get_rid()])]));
        body->set_collision_layer(body->get_collision_layer() | static_cast<uint32_t>(query_mask));
    }
    Dictionary result;
    result["ok"] = true;
    result["owners"] = owners;
    result["static_bodies"] = static_cast<int64_t>(bodies.size());
    return result;
}

} // namespace godot
