#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/classes/physics_ray_query_parameters3d.hpp>
#include <godot_cpp/classes/box_shape3d.hpp>
#include <godot_cpp/classes/physics_shape_query_parameters3d.hpp>
#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_int32_array.hpp>
#include <godot_cpp/variant/rid.hpp>
#include <godot_cpp/variant/transform3d.hpp>
#include <godot_cpp/variant/vector2i.hpp>
#include <godot_cpp/variant/vector3.hpp>

#include <cstdint>
#include <unordered_map>
#include <vector>

namespace godot {
class OVSourceTerrainSamples;
class Object;
class PhysicsDirectSpaceState3D;
class PhysicsServer3D;

/** Queries a borrowed interior-only physics space and resolves hit RIDs through
 * the immutable map supplied by the world loader. The loader must keep both
 * space and bodies alive until this object stops querying. */
class OVStaticHullQueries : public RefCounted {
    GDCLASS(OVStaticHullQueries, RefCounted)
    RID space;
    Dictionary body_objects;
    uint32_t collision_mask = 0xffffffffU;
    Ref<PhysicsRayQueryParameters3D> ray_query;
    Ref<PhysicsShapeQueryParameters3D> body_query;
    Ref<BoxShape3D> box_shape;
    Ref<PhysicsShapeQueryParameters3D> contact_query;
    Ref<BoxShape3D> contact_shape;
    Ref<PhysicsShapeQueryParameters3D> reach_query;
    Ref<BoxShape3D> reach_shape;
    std::unordered_map<uint64_t, PackedVector3Array> concave_faces;  // shape RID id -> local faces
    /** One concave mesh triangle in world space: its front normal
     * (Plane(a, b, c), the face the converter keeps as the source front) and
     * its bounds. */
    struct MeshTriangle {
        Vector3 a, b, c, normal, min, max;
    };
    struct MeshTriangles {
        std::vector<MeshTriangle> triangles;
        String object;
    };
    /** Body RID id -> shape index -> world-space triangles. Static bodies do
     * not move while this object queries them, so entries live until
     * configure(). */
    std::unordered_map<uint64_t, std::unordered_map<int32_t, MeshTriangles>> mesh_triangles;
    PhysicsDirectSpaceState3D *direct_state() const;
    String object_id(const RID &body) const;
    static Transform3D body_origin(const Vector3 &feet);
    const MeshTriangles &world_triangles(PhysicsServer3D *server, const RID &body, int32_t index);
    String hull_sweep(PhysicsDirectSpaceState3D *state, const Vector3 &from_feet, const Vector3 &path, double &contact_t);
protected:
    static void _bind_methods();
public:
    static constexpr double BODY_BOTTOM = 0.501;
    static constexpr double BODY_TOP = 1.8;
    static constexpr double BODY_RADIUS = 0.21;
    /** Player::findContact (0x492540) extends the player box down by 0.03 m
     * (0x7e8b78) before collecting the polygons it touches. */
    static constexpr double CONTACT_DISTANCE = 0.03;
    /** Depth a mesh triangle must overlap the swept box by before it blocks,
     * and the distance a blocked sweep's contact backs off from it, so a body
     * resting against a face can still move along or away from it. */
    static constexpr double CONTACT_SKIN = 0.0001;
    static Dictionary constants();
    bool configure(const RID &p_space, const Dictionary &p_body_objects, int64_t p_collision_mask = 0xffffffffU);
    Dictionary top_below(double x, double z, double y_max);
    String penetration(const Vector3 &feet);
    /** Object id of the first static surface the body box meets moving
     * straight from from_feet to to_feet, or "" when the path is clear.
     *
     * Concave meshes (DTS collision meshes) block one-sidedly relative to the
     * motion, as ExtrudedPolyList::end (0x40fa50) does for Player::updatePos
     * (0x496150): a triangle whose front normal has a positive dot product
     * with the motion (compared against 0.0 at 0x7531a0) is skipped, so a body
     * that starts inside or overlapping a mesh can leave through the faces it
     * is behind. Any other triangle blocks at the first time the swept box
     * overlaps it by more than CONTACT_SKIN, at once when it already does.
     * Convex hulls (interiors, blockers) keep the engine's two-sided swept
     * test: a body that starts overlapping one can leave only by a move whose
     * end position is clear of it.
     * A zero-length sweep reports only a hull the body overlaps. */
    String sweep(const Vector3 &from_feet, const Vector3 &to_feet);
    /** sweep() that also reports the feet position where the body box first
     * touches the blocker (from_feet when it starts blocked). */
    String sweep_to_contact(const Vector3 &from_feet, const Vector3 &to_feet, Vector3 &contact_feet);
    /** Contact surface of the body box at `feet`, chosen the way
     * Player::findContact (0x492540) chooses it: the box extended down by
     * CONTACT_DISTANCE collects the triangles of every concave mesh it
     * overlaps, and the triangle whose normal points most upward wins (the
     * normal is oriented toward the box). A convex hull contributes the
     * engine's rest normal instead. Ties keep the lexicographically smallest
     * object id so the client and authority spaces agree.
     * @return {object_id, normal} or an empty Dictionary when nothing is
     *         touched. Mesh face data is cached per shape on first use. */
    Dictionary contact(const Vector3 &feet);
    bool find_contact(const Vector3 &feet, Vector3 &normal, String &object);
};

/** Point-query index for immutable oriented source object bounds. Interiors are
 * excluded because their convex hulls are queried by OVStaticHullQueries.
 *
 * Objects whose collision_profile is a DTS collision status ("source",
 * "unknown", "blocked") get no box: Torque collides a TSStatic only with its
 * Collision-* meshes, which OVStaticShapeCollision and
 * OVSceneCollisionBinder::prepare_static_shape_bodies load into the hull query
 * space. legacy_visual_boxes = true restores the former visual-bounds boxes
 * for those profiles; it exists only to compare before and after. */
class OVStaticObjectBoxes : public RefCounted {
    GDCLASS(OVStaticObjectBoxes, RefCounted)
    bool legacy = false;
    Array colliders;
    Dictionary stats;
    Dictionary grid;
    static bool finite_number(const Variant &value);
    static bool finite_array3(const Variant &value);
    static Vector3 array_to_vec3(const Array &value);
protected:
    static void _bind_methods();
public:
    static constexpr double STATIC_GRID_CELL = 16.0;
    static constexpr double COLLISION_EPSILON = 0.0001;
    bool configure(const Dictionary &world_doc, bool legacy_visual_boxes = false);
    bool is_legacy_visual_boxes() const { return legacy; }
    String collision_at(const Vector3 &point) const;
    Array get_colliders() const { return colliders; }
    Dictionary get_stats() const { return stats; }
    Dictionary get_grid() const { return grid; }
};

/** Static movement policy over terrain samples, interior hulls and source box
 * queries. Terrain coordinates retain double scalar precision; Godot vectors
 * intentionally use the engine's single-precision build representation. */
class OVStaticWorldPolicy : public RefCounted {
    GDCLASS(OVStaticWorldPolicy, RefCounted)
    Ref<OVSourceTerrainSamples> terrain;
    Ref<OVStaticHullQueries> hulls;
    Ref<OVStaticObjectBoxes> boxes;
    static bool finite_vector(const Vector3 &value);
protected:
    static void _bind_methods();
public:
    static constexpr double WORLD_HORIZONTAL_LIMIT = 2040.0;
    static constexpr double WORLD_MIN_Y = 0.0;
    static constexpr double WORLD_MAX_Y = 2048.0;
    static constexpr double MAX_STEP_HEIGHT = 0.5;
    static constexpr double MAX_WALKABLE_SLOPE_DEGREES = 45.0;
    static constexpr double GROUND_SNAP_DISTANCE = 0.35;
    static constexpr double SPAWN_SETTLE_HEADROOM = 2.0;
    static Dictionary constants();
    bool configure(const Ref<OVSourceTerrainSamples> &p_terrain);
    void bind_hulls(const Ref<OVStaticHullQueries> &p_hulls) { hulls = p_hulls; }
    void bind_boxes(const Ref<OVStaticObjectBoxes> &p_boxes) { boxes = p_boxes; }
    bool within_bounds(const Vector3 &value) const;
    Dictionary floor_at(double x, double z, double probe_top, double hull_top, bool terrain_blocks) const;
    Dictionary validate_motion(const Vector3 &origin, const Vector3 &displacement, bool grounded = true) const;
    Dictionary settle_spawn(const Vector3 &position) const;
};
} // namespace godot
