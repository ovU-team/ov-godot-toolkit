#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/transform3d.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {

/** Loads the converter's DTS collision meshes for a world catalog's placed
 * static objects, following Torque's TSStatic rule: an object collides only
 * with its shape's Collision-* detail meshes, and a shape without them does
 * not collide.
 *
 * Only objects whose catalog collision_profile is "source" yield a collider;
 * "unknown", "none" and "blocked" objects yield none and are counted. Interior
 * objects are skipped (their DIF hulls are loaded by the interior path).
 * Results feed OVInteriorPhysicsWorld::configure so the authority holds the
 * same concave shapes the client binds from its scene with
 * OVSceneCollisionBinder::prepare_static_shape_bodies.
 */
class OVStaticShapeCollision : public RefCounted {
    GDCLASS(OVStaticShapeCollision, RefCounted)

protected:
    static void _bind_methods();

public:
    /** Collects one concave collision instance per "source" static object.
     *
     * For each object the asset record's resource.metadata (a path relative to
     * world_root, the generated sli008/<World> directory) names the converter
     * metadata; its collision record must have status "source" and a
     * shape_resource. With verify_hashes the metadata's source sha256 must
     * equal the catalog asset's source_sha256 and the shape file must match
     * collision.shape_sha256; pass false only when the content was already
     * verified (an imported client package whose resources may be remapped).
     * Objects are processed in object_id order; shapes are loaded once per asset.
     *
     * @param world_doc World catalog with "objects" and "assets".
     * @param world_root Directory the asset metadata paths are relative to
     *        (res:// or absolute).
     * @param verify_hashes Verify metadata identity and shape file hashes.
     * @return {ok, instances, stats, unclear_source} where each instance is
     *         {object_id, asset_id, transform, rotation_angle, scale, faces,
     *         backface_collision, shape_resource, shape_sha256} and
     *         unclear_source lists the object ids whose profile is "blocked";
     *         or {ok=false, error, object_id} on the first object whose source
     *         collision cannot be loaded.
     */
    static Dictionary collect(const Dictionary &world_doc, const String &world_root, bool verify_hashes = true);

    /** Catalog placement {position, rotation [axis xyz, angle rad], scale} as
     * basis = rotation * scale. False when a value is missing, non-finite, a
     * scale axis is near zero, or a zero axis has a non-zero angle. */
    static bool catalog_placement(const Variant &transform, Transform3D &out, double &angle, Vector3 &scale);
};

} // namespace godot
