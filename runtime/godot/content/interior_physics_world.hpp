#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/rid.hpp>

#include <vector>

namespace godot {

/** Owns one private PhysicsServer3D space and its interior collision resources.
 *
 * Call configure on the main thread with instances already admitted by the
 * product's catalog/hash layer. Each body receives the full supplied transform;
 * hull shapes are created once per asset id and shared by that asset's bodies.
 * Space queries borrow the returned space/body map, so callers must keep this
 * object alive until every borrower has stopped querying. reset() releases the
 * owned bodies, shapes, and space in reverse creation order.
 */
class OVInteriorPhysicsWorld : public RefCounted {
    GDCLASS(OVInteriorPhysicsWorld, RefCounted)

    std::vector<RID> owned_rids;
    bool configured = false;
    bool configuration_consumed = false;

    void _notification(int what);
    static void free_rids(std::vector<RID> &rids);

protected:
    static void _bind_methods();

public:
    /** Creates a private physics space from caller-validated ordered instances.
     *
     * Each instance provides object_id, asset_id, Transform3D transform,
     * double rotation_angle (radians), Vector3 scale, and either hulls
     * containing PackedVector3Array points (convex DIF hulls) or faces, a
     * PackedVector3Array of triangle corners with optional bool
     * backface_collision (default true), for one concave static mesh as
     * returned by OVStaticShapeCollision::collect. All instances of one
     * asset_id must use the same form. Empty hull arrays count as
     * empty-collision instances and do not require transform fields. A
     * concave instance adds one aabb/owner entry, counts in stats.instances
     * and stats.mesh_instances, and is excluded from stats.hulls and the
     * non-uniform scale flags (a scaled concave mesh is exact). Failed setup frees every
     * staged RID and leaves this object unconfigured; after one successful
     * setup, configure cannot be called again even after reset.
     *
     * @param validated_instances Ordered prevalidated interior instances.
     * @return {ok,space,body_objects,aabb,owner,object_ids,axis_aligned,stats},
     *         or {ok=false,error} with a generic runtime error code.
     */
    Dictionary configure(const Array &validated_instances);

    /** Releases the owned RIDs on the main thread; false means no release occurred. */
    bool reset();
    bool is_configured() const { return configured; }
};

} // namespace godot
