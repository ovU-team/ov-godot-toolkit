#pragma once

#include <godot_cpp/classes/node3d.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/** Traverses a Node3D world scene, validates StaticBody3D interior instances
 * against a catalog dictionary, assigns the reserved query collision mask,
 * and returns the owners map and validated bodies.
 */
class OVSceneCollisionBinder : public RefCounted {
    GDCLASS(OVSceneCollisionBinder, RefCounted)

protected:
    static void _bind_methods();

public:
    /** Binds the interior collision bodies of a world scene to the interior
     * query layer.
     *
     * An interior body is a StaticBody3D whose parent is in interior_group
     * (or in the group's other spelling, the retired name or its current one,
     * native_core/content_names.hpp); its identity is the parent's object_id metadata. Every catalog interior
     * with source collision (status "source", shape_count > 0, profile not
     * "none") must have exactly one body and a valid catalog transform, and
     * any other body on interior_mask fails binding; on failure nothing is
     * changed and {ok=false,error,object_id?} is returned. Each bound body is
     * made top-level and moved to world's transform times its catalog
     * placement (OVStaticShapeCollision::catalog_placement), so with world at
     * the origin it holds bit for bit the transform the authority places the
     * same hulls at; the scene's quaternion form is off by float rounding.
     * The scene owns the bodies.
     *
     * @return {ok, owners (body RID -> object_id), interior_bodies}.
     */
    static Dictionary prepare_world_bodies(
        Node3D *world,
        const Dictionary &catalog,
        const String &interior_group = "placed_interior",
        int64_t interior_mask = 1 << 19);

    /** Binds the converter's static-object collision bodies in a world scene
     * to the interior query layer, so OVStaticHullQueries sees them through
     * the same space and mask as interior hulls.
     *
     * A static collision body is a StaticBody3D in static_group (or its other
     * spelling, native_core/content_names.hpp), or a direct
     * child of world named "Collision_<object_id>" (the world asset scene form).
     * Its identity is its object_id metadata, else the name suffix. Every
     * non-interior catalog object whose collision_profile is "source" must
     * have exactly one body, and every body must be such an object; otherwise
     * nothing is changed and {ok=false,error,object_id} is returned. Each
     * bound body is moved to world's transform times its catalog placement
     * (OVStaticShapeCollision::catalog_placement), so with world at the
     * origin it holds the exact transform the authority's
     * OVInteriorPhysicsWorld uses. The scene owns the bodies.
     *
     * @return {ok, owners (body RID -> object_id), static_bodies}.
     */
    static Dictionary prepare_static_shape_bodies(
        Node3D *world,
        const Dictionary &catalog,
        int64_t query_mask = 1 << 19,
        const String &static_group = "placed_static_collision");
};

} // namespace godot
