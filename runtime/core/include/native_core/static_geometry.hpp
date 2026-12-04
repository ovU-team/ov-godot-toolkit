#pragma once

#include "runtime.hpp"

#include <cstddef>
#include <cstdint>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace native_core {

/**
 * @brief The axis-aligned box StaticGeometry moves through the world: the
 * actor's collision body.
 *
 * World frame, metres, Y up. The box never rotates. Its centre is the actor
 * origin (the feet) plus (0, centre_height, 0), as
 * OVStaticHullQueries::body_origin places the body box
 * (runtime/godot/content/static_authority.cpp), and its half extents are those
 * of the BoxShape3D sized in OVStaticHullQueries::configure.
 */
struct ActorBox {
    Vec3 half_extents;      ///< Half size on x, y and z, metres; each must be positive.
    double centre_height{}; ///< Height of the box centre above the origin, metres.

    /**
     * @brief Box of a body spanning [bottom, top] above the origin with the given
     * horizontal radius: half extents (radius, (top - bottom) / 2, radius),
     * centre height (bottom + top) / 2.
     */
    static ActorBox from_body(double bottom, double top, double radius);
};

/** @brief Work counts of one query, for cost checks: grid cells looked up,
 * objects whose bounds were tested, and hulls plus triangles whose bounds were
 * tested. */
struct GeometryQueryStats {
    std::size_t cells{};
    std::size_t objects{};
    std::size_t primitives{};
};

/**
 * @brief Outcome of StaticGeometry::sweep_to_contact().
 *
 * Clear: blocked is false, object is StaticGeometry::no_object, t is 0 and
 * contact equals the origin (OVStaticHullQueries::sweep_to_contact leaves
 * contact_feet at from_feet when it returns ""). Blocked: object is the
 * blocker's object index, or StaticGeometry::no_object when a hull blocked but
 * neither the probe after contact nor the end pose overlaps a hull (the
 * "interior_hull" fallback of OVStaticHullQueries::hull_sweep); t is the
 * fraction of the displacement at contact and contact = origin + displacement * t.
 */
struct SweepContact {
    bool blocked{};
    std::int32_t object{-1};
    double t{};
    Vec3 contact;
};

/**
 * @brief Outcome of StaticGeometry::top_below().
 *
 * Found: object is the index of the object whose surface the ray hit and y is
 * the hit height, metres. Not found: found is false, object is
 * StaticGeometry::no_object and y is 0 (SA OVStaticHullQueries::top_below
 * returns an empty Dictionary).
 */
struct SurfaceHit {
    bool found{};
    std::int32_t object{-1};
    double y{};
};

/**
 * @brief Outcome of StaticGeometry::find_contact().
 *
 * Found: object is the index of the object whose surface was chosen and
 * normal its unit normal, pointing toward the box. Not found: found is false,
 * object is StaticGeometry::no_object and normal is zero (SA
 * OVStaticHullQueries::find_contact returns false).
 */
struct ContactSurface {
    bool found{};
    std::int32_t object{-1};
    Vec3 normal;
};

/**
 * @brief Immutable store of the world's static collision geometry, queried with
 * an ActorBox the way OVStaticHullQueries queries its Godot physics space
 * (runtime/godot/content/static_authority.cpp, "SA" below).
 *
 * Objects are the placed instances of OVInteriorPhysicsWorld::configure: each
 * has a string id and holds either convex hulls (interiors, blockers) or the
 * triangles of one concave mesh (DTS collision meshes), never both. All
 * geometry is in world space (metres, Y up) once added; placing local data is
 * the caller's work.
 *
 * Hulls are point sets; their convex hull is the solid, and no faces are
 * needed: every hull test is a support-function (GJK) test over the points
 * against the box. Triangles keep their front normal, Plane(a, b, c).normal of
 * godot-cpp (normalised (a - c) x (a - b)), their bounds and the mesh's
 * backface_collision flag. Triangles whose (b - a) x (c - a) has squared length
 * below 1e-18 are dropped, as OVStaticHullQueries::world_triangles drops them.
 *
 * Lookup is a two-level grid: a uniform grid of square cells on the x/z plane
 * holds each object in every cell its bounds cover; a query tests the bounds
 * of the objects in the cells its box covers, then the bounds of each hull or
 * triangle of the objects that pass. Ties between objects always go to the
 * smallest object id (byte-wise std::string order, the order of Godot's
 * String comparison for these ids), then to the earlier added object.
 *
 * Use: add_object, add_hull or add_triangle, then build() once; queries before
 * build() find nothing and adds after it fail. Queries are const and may run
 * on several threads at once.
 *
 * Cost terms: H hulls and T triangles in the store, p̄ points per hull, c grid
 * cells a query box covers, k candidate objects found in them, H_k and T_k the
 * hulls and triangles of those candidates, I GJK iterations per hull test
 * (at most gjk_max_iterations, usually under 10).
 * Memory: O(H p̄ + T + cell entries); hull faces, edges and corners add O(H p̄).
 */
class StaticGeometry {
public:
    /// SA static_authority.hpp: OVStaticHullQueries::BODY_BOTTOM, BODY_TOP, BODY_RADIUS (metres).
    static constexpr double body_bottom = 0.501;
    static constexpr double body_top = 1.8;
    static constexpr double body_radius = 0.21;
    /// SA static_authority.hpp: OVStaticHullQueries::CONTACT_SKIN (metres): the depth a mesh triangle
    /// must overlap the swept box by before it blocks, and the distance the contact backs off from it.
    static constexpr double contact_skin = 0.0001;
    /// SA static_authority.cpp CONTACT_PROBE_DISTANCE (metres): how far past a hull contact the probe pose lies.
    static constexpr double contact_probe_distance = 0.0001;
    /// SA sweep_to_contact reach_margin (metres): growth of the swept box's bounds on each axis.
    static constexpr double reach_margin = 0.01;
    /// SA sweep_to_contact: a displacement with squared length below this (m^2) does not move.
    static constexpr double zero_motion_squared = 1e-12;
    /// SA world_triangles: triangles with squared (b - a) x (c - a) below this (m^4) are dropped.
    static constexpr double degenerate_triangle_squared = 1e-18;
    /// Godot 4.7.2 godot_collision_solver_3d_sat.cpp _BACKFACE_NORMAL_THRESHOLD: a triangle without
    /// backface collision overlaps the box only when the least-depth axis dotted with its normal is not below this.
    static constexpr double backface_normal_threshold = -0.0002;
    /// Godot 4.7.2 GodotPhysicsDirectSpaceState3D::cast_motion: bisection steps per hull.
    static constexpr int hull_cast_steps = 8;
    /// Iteration cap of one GJK test; past it the test answers with what it has (see sweep_to_contact()).
    static constexpr int gjk_max_iterations = 64;
    /// Default grid cell edge (metres), the cell of SA's OVStaticObjectBoxes::STATIC_GRID_CELL.
    static constexpr double default_cell_size = 16.0;
    /// Object index meaning "no object".
    static constexpr std::int32_t no_object = -1;
    /// SA static_authority.cpp FLOOR_RAY_LIFT (metres): the first floor ray starts this far above from_y.
    static constexpr double floor_ray_lift = 0.1;
    /// SA static_authority.cpp FLOOR_RAY_MAX_RECASTS: rays top_below() casts at most.
    static constexpr int floor_ray_max_recasts = 8;
    /// SA top_below (metres): a recast starts this far below the previous hit.
    static constexpr double floor_ray_recast_step = 0.0005;
    /// SA top_below (metres): every floor ray ends at FLOOR_MIN_Y - 1.0.
    static constexpr double floor_ray_end_y = -1.0;
    /// Godot 4.7.2 Geometry3D::segment_intersects_triangle: a hit needs a segment fraction above
    /// CMP_EPSILON, and a triangle whose e1 . (d x e2) has magnitude below it (m^3) counts as parallel.
    static constexpr double ray_epsilon = 0.00001;
    /// SA static_authority.hpp CONTACT_DISTANCE (metres): Player::findContact (0x492540) of the 2015
    /// client extends the player box down by 0.03 m (0x7e8b78) before collecting what it touches.
    static constexpr double contact_distance = 0.03;
    /// Godot 4.7.2 godot_space_3d.cpp TEST_MOTION_MARGIN_MIN_VALUE (metres): the margin get_rest_info
    /// gives the query box when SA's contact query has margin 0.
    static constexpr double rest_margin = 0.0001;

    /** @brief Empty store with square grid cells of edge @p cell_size metres
     * (non-finite or non-positive values use default_cell_size). */
    explicit StaticGeometry(double cell_size = default_cell_size);

    /** @brief Adds an object with id @p id and returns its index (0, 1, ... in
     * call order), or no_object after build(). Ids need not be unique; equal
     * ids tie to the earlier object. O(1). */
    std::int32_t add_object(std::string id);

    /**
     * @brief Adds a convex hull, given by world-space points, to a hull object.
     * @return false, adding nothing, after build(), for an unknown object, an
     * object that holds triangles, no points, or a non-finite point. O(p).
     */
    bool add_hull(std::int32_t object, const std::vector<Vec3> &points);

    /**
     * @brief Adds one world-space triangle a, b, c to a mesh object.
     * @param backface_collision the mesh's ConcavePolygonShape3D flag; read by
     *        penetration() and by the reach test of sweep_to_contact().
     * @return false, adding nothing, after build(), for an unknown object, an
     * object that holds hulls, a non-finite vertex, or a degenerate triangle
     * (degenerate_triangle_squared). O(1).
     */
    bool add_triangle(std::int32_t object, Vec3 a, Vec3 b, Vec3 c, bool backface_collision);

    /** @brief Freezes the store: computes object bounds, the id order used for
     * ties, the grid, and each hull's faces, edges and corners (the planes
     * through three of its points with every point on one side, within 1e-7
     * of the hull's extent; a hull with no such plane keeps its two farthest
     * points as one edge). Calls after the first do nothing.
     * Cost: O(H p̄^4 + T + N log N + cell entries) for N objects at worst; the
     * plane test of a non-face triple usually stops after a few points, so
     * O(H p̄^3) is typical. */
    void build();

    /**
     * @brief Object the box at @p origin overlaps, touching counting as
     * overlap, or no_object.
     *
     * SA OVStaticHullQueries::penetration: Godot's intersect_shape of the body
     * box against every static shape. Hulls: GJK overlap of the box and the
     * point set. Triangles: Godot's box-against-face separating-axis test
     * (_collision_box_face, no margin) over the triangle normal, the box axes
     * and the nine edge cross products, where a triangle without backface
     * collision also needs the least-depth axis to agree with its normal
     * (backface_normal_threshold). Where Godot returns the first shape its
     * broadphase lists, this returns the smallest object id.
     *
     * Cost: O(c + k log k + H_k p̄ I + T_k).
     */
    std::int32_t penetration(const ActorBox &shape, Vec3 origin, GeometryQueryStats *stats = nullptr) const;

    /**
     * @brief First static object the box meets moving straight from @p origin
     * by @p displacement, and where, following SA
     * OVStaticHullQueries::sweep_to_contact and hull_sweep.
     *
     * - Zero motion (squared length below zero_motion_squared): only a hull
     *   overlapping the box at origin + displacement blocks, at t = 0; meshes
     *   never do.
     * - Hulls are two-sided. If the box overlaps a hull at the start and also
     *   at the end, the end's hull blocks at t = 0. Otherwise each hull the box
     *   does not overlap at the start is cast (hulls it starts in are ignored,
     *   so it can leave them), and its contact is bracketed by the eight-step
     *   bisection of Godot's cast_motion over the exact first-touch time; the
     *   smallest safe fraction wins with its unsafe fraction. An unsafe
     *   fraction of 1 is clear. Else the blocker is the hull the box overlaps
     *   at the probe fraction min(1, unsafe + contact_probe_distance / |d|),
     *   else at the end, else no_object (still blocked); t is the safe fraction.
     * - A mesh object takes part only when one of its triangles overlaps the
     *   reach box (the swept box's bounds grown by reach_margin on each axis)
     *   by the test penetration() uses, backface rule included, as SA lists
     *   meshes with an intersect_shape of that box. With backface collision on,
     *   a triangle that blocks always passes it; with it off, a mesh whose
     *   triangles all face away from the reach box's centre is passed through.
     * - Mesh triangles whose bounds meet the reach box are one-sided: a triangle whose front normal has a
     *   positive dot product with the displacement is skipped
     *   (ExtrudedPolyList::end 0x40fa50 of the 2015 client, compared against
     *   0.0 at 0x7531a0). Any other blocks at the first time the swept box
     *   overlaps it by more than contact_skin on every separating axis (SA
     *   first_overlap_time: box axes, normal, nine edge cross products), at
     *   once when it already does; ties go to the smallest object id. The mesh
     *   contact backs off to max(0, t - contact_skin / |d|) and replaces the
     *   hull result only when there is none or it is strictly earlier.
     *
     * The hull first-touch time comes from a GJK ray cast of the box against
     * the point set, which never overshoots the true time; a cast that hits
     * gjk_max_iterations keeps the time it reached.
     *
     * Cost: O(c + k log k + H_k p̄ I + T_k).
     */
    SweepContact sweep_to_contact(const ActorBox &shape, Vec3 origin, Vec3 displacement,
                                  GeometryQueryStats *stats = nullptr) const;

    /**
     * @brief Highest static surface at or below @p from_y on the vertical line
     * through (@p x, @p z), found the way SA OVStaticHullQueries::top_below
     * finds it.
     *
     * Casts a ray straight down from from_y + floor_ray_lift to
     * floor_ray_end_y; a hit at or below from_y is the answer, a hit above it
     * starts the next ray floor_ray_recast_step below that hit, and after
     * floor_ray_max_recasts rays without an answer (or a ray that hits
     * nothing) there is none. Each ray follows Godot 4.7.2
     * GodotPhysicsDirectSpaceState3D::intersect_ray with SA's parameters
     * (hit_from_inside false, hit_back_faces true):
     * - A hull is hit at its top y_top on the line, when the ray starts at or
     *   above it with segment fraction (start - y_top) / (start - end) above
     *   ray_epsilon (GodotConvexPolygonShape3D::intersect_segment tests only the
     *   faces that do not face away from the ray, through
     *   segment_intersects_triangle). A ray that starts inside a hull ignores
     *   it, and so does one that starts below it.
     * - A triangle is hit by Geometry3D::segment_intersects_triangle (inclusive
     *   barycentric bounds, parallel below ray_epsilon, fraction above
     *   ray_epsilon); one whose front normal faces down is hit only with
     *   backface collision (GodotFaceShape3D::intersect_segment).
     * - The highest hit wins (smallest distance along the ray, strict <); hits
     *   at the same height go to the smallest object id where Godot keeps the
     *   first shape its broadphase lists.
     *
     * A hull's y_top comes from a GJK ray cast of a point against its point
     * set, which stops within 1 nm of the surface from above.
     *
     * Cost: O(c + k log k + H_k p̄ I + floor_ray_max_recasts (H_k + T_k)) for
     * the c cells and k objects of the line's bounds.
     */
    SurfaceHit top_below(double x, double z, double from_y, GeometryQueryStats *stats = nullptr) const;

    /**
     * @brief Contact surface of the box at @p origin, chosen the way SA
     * OVStaticHullQueries::find_contact chooses it (Player::findContact
     * 0x492540 of the 2015 client).
     *
     * The query box is @p shape extended down by contact_distance (its top
     * stays). Then:
     * - Listing, as SA's intersect_shape of that box (margin 0): a mesh object
     *   is listed when one of its triangles overlaps the box by the test
     *   penetration() uses, backface rule included; a hull object is listed
     *   when one of its hulls overlaps or touches the box (GJK).
     * - Every triangle of a listed mesh that overlaps or touches the box (SA
     *   triangle_overlaps_box: box axes, nine edge cross products, normal; no
     *   backface rule) offers its normal normalise((b - a) x (c - a)), turned
     *   toward the box centre.
     * - When a hull object is listed, Godot 4.7.2 get_rest_info of the box with
     *   rest_margin picks the one shape, hull or triangle, of every object in
     *   reach with the deepest contact (strict >; equal depths go to the
     *   smallest object id where Godot keeps its broadphase order). Depth and
     *   normal are those of Godot's separating-axis test with margin
     *   (_collision_box_convex_polygon<true>, _collision_box_face<true> with
     *   its backface rule): the least-depth axis, pointing from the shape
     *   toward the box. When that shape is a hull, its axis is offered; when
     *   it is a triangle, nothing is.
     * - Of the offers, the one whose normal has the largest y wins; equal y
     *   goes to the smaller object id, then to the earlier offer (SA
     *   better_contact).
     *
     * Hull faces and edges for the separating-axis test come from build().
     * Godot's contact depth is the deepest clipped contact point of the
     * least-depth axis; here it is that axis's depth, which is the same when
     * the touching features are parallel or meet at a point or an edge.
     *
     * Cost: O(c + k log k + H_k p̄ I + H_k p̄ (F̄ + Ē + p̄) + T_k), F̄ and Ē the
     * mean face and edge count of a hull (both O(p̄)).
     */
    ContactSurface find_contact(const ActorBox &shape, Vec3 origin, GeometryQueryStats *stats = nullptr) const;

    /** @brief Id of object @p object; empty for an unknown index. */
    const std::string &object_id(std::int32_t object) const;
    std::size_t object_count() const { return objects_.size(); }
    std::size_t hull_count() const { return hulls_.size(); }
    std::size_t triangle_count() const { return triangles_.size(); }
    bool built() const { return built_; }

private:
    enum class Kind : std::uint8_t { Empty, Hulls, Mesh };
    struct Object {
        std::string id;
        Kind kind = Kind::Empty;
        std::vector<std::int32_t> items;  ///< hull or triangle indices
        Vec3 min, max;
        std::int32_t rank = 0;            ///< position in id order
    };
    struct Hull {
        std::int32_t object{};
        std::size_t first{}, count{};     ///< range in points_
        Vec3 min, max;
        std::size_t first_normal{}, normal_count{};  ///< range in hull_normals_: unit outward face normals
        std::size_t first_edge{}, edge_count{};      ///< range in hull_edges_: point index pairs into points_
        std::size_t first_vertex{}, vertex_count{};  ///< range in hull_vertices_: indices into points_ of the hull's corners
    };
    struct Triangle {
        std::int32_t object{};
        Vec3 a, b, c, normal, min, max;
        bool backface_collision{};
    };

    std::vector<std::int32_t> candidates(Vec3 low, Vec3 high, GeometryQueryStats *stats) const;
    bool hull_overlaps(const Hull &hull, Vec3 centre, Vec3 half) const;
    std::int32_t hull_at(const std::vector<std::int32_t> &objects, Vec3 centre, Vec3 half,
                         GeometryQueryStats *stats) const;
    bool better(std::int32_t object, std::int32_t best) const;
    void build_hull_features(Hull &hull);
    bool hull_rest(const Hull &hull, Vec3 centre, Vec3 half, double margin, double &depth, Vec3 &axis) const;
    std::int64_t cell_key(std::int64_t ix, std::int64_t iz) const;
    std::int64_t cell_of(double value) const;

    double cell_size_;
    bool built_ = false;
    std::vector<Object> objects_;
    std::vector<Hull> hulls_;
    std::vector<Vec3> points_;
    std::vector<Vec3> hull_normals_;
    std::vector<std::pair<std::size_t, std::size_t>> hull_edges_;
    std::vector<std::size_t> hull_vertices_;
    std::vector<Triangle> triangles_;
    std::unordered_map<std::int64_t, std::vector<std::int32_t>> cells_;
};

}  // namespace native_core
