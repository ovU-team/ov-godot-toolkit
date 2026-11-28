#pragma once

#include "runtime.hpp"
#include "static_geometry.hpp"
#include "static_object_boxes.hpp"
#include "terrain_samples.hpp"

#include <string>

namespace native_core {

/**
 * @brief Outcome of StaticWorldPolicy::floor_at(), the Dictionary of SA
 * OVStaticWorldPolicy::floor_at (runtime/godot/content/static_authority.cpp,
 * SA:575-587).
 *
 * ok: y is the floor height (metres), source is "terrain" or the id of the
 * static object whose top it is, terrain_y is the terrain height at the column
 * (NaN where there is none). Failed: error is terrain_step_exceeded (with
 * has_floor_y and y the terrain height) or the terrain's missing_floor_error()
 * (terrain_frame_unbound, terrain_no_floor, terrain_footprint_exceeded; no floor
 * height); source is empty.
 */
struct FloorAnswer {
    bool ok{};
    std::string error;
    double y{};
    bool has_floor_y{};  ///< true when ok, or a failure that carries a floor height
    std::string source;
    double terrain_y{};
};

/**
 * @brief Outcome of StaticWorldPolicy::validate_motion() and settle_spawn(),
 * the Dictionary of SA validate_motion and settle_spawn (SA:589-650).
 *
 * ok: position is the accepted feet position, grounded whether it rests on the
 * floor, floor_y the floor height under it and floor_source "terrain" or the
 * id of the object; after a slide-off, has_normal, normal and collider name the
 * contact the fall slid along. Failed: error is one of collision_geometry_unavailable,
 * non_finite_motion, unknown_world, world_bounds_exceeded, terrain_step_exceeded,
 * terrain_frame_unbound, terrain_no_floor, terrain_footprint_exceeded or
 * static_object_collision; object_id names the blocker of
 * static_object_collision; has_floor_y and floor_y carry a terrain_step_exceeded
 * floor height; has_normal and normal the contact of a vertical fall that could
 * not slide. Fields an answer does not carry keep their defaults.
 */
struct WorldAnswer {
    bool ok{};
    std::string error;
    std::string object_id;
    Vec3 position;
    bool grounded{};
    bool has_floor_y{};
    double floor_y{};
    std::string floor_source;
    bool has_normal{};
    Vec3 normal;
    std::string collider;
};

/**
 * @brief Static movement policy over terrain heights, the static geometry store
 * and the static object boxes: the core form of SA OVStaticWorldPolicy.
 *
 * World frame, metres, Y up; positions are actor feet. The actor's collision
 * body is SA's body box, ActorBox::from_body(StaticGeometry::body_bottom,
 * body_top, body_radius). Object ids are the store's and the boxes' ids; a
 * store object with an empty id, and a hull blocker the store cannot name, are
 * reported as interior_hull, as SA OVStaticHullQueries::object_id and
 * hull_sweep report them.
 *
 * The policy borrows its three inputs; they must outlive it and must not change
 * while it queries. Queries are const and may run on several threads at once
 * when the inputs allow it (a built StaticGeometry and a filled
 * StaticObjectBoxes do).
 *
 * SA runs on Godot's single-precision vectors (origin, displacement and the
 * candidate position are float there); this port computes in double, so
 * answers agree with SA to float rounding, and a comparison that SA decides
 * inside that rounding can go the other way.
 *
 * Cost terms: those of StaticGeometry (c, k, H_k, T_k, p̄, I) for the query box
 * of each call, b boxes in a grid cell; terrain lookups are O(1).
 */
class StaticWorldPolicy {
public:
    /// SA static_authority.hpp OVStaticWorldPolicy constants (metres, degrees).
    static constexpr double world_horizontal_limit = 2040.0;
    static constexpr double world_min_y = 0.0;
    static constexpr double world_max_y = 2048.0;
    static constexpr double max_step_height = 0.5;
    static constexpr double max_walkable_slope_degrees = 45.0;
    static constexpr double ground_snap_distance = 0.35;
    static constexpr double spawn_settle_headroom = 2.0;
    /// SA validate_motion (metres): terrain under the origin blocks a floor above the probe only when the
    /// origin is no more than this below it.
    static constexpr double terrain_block_margin = 0.05;
    /// SA OVStaticHullQueries::object_id: id reported for a hull blocker without an id.
    static constexpr const char *unnamed_hull_id = "interior_hull";

    /** @brief Binds the terrain. False, binding nothing, for a null or unbound
     * TerrainSamples (SA configure). Before a successful configure() the policy
     * reads terrain as absent everywhere, with error terrain_frame_unbound. */
    bool configure(const TerrainSamples *terrain);
    /** @brief Binds the static geometry store (null unbinds; SA bind_hulls). */
    void bind_geometry(const StaticGeometry *geometry) { geometry_ = geometry; }
    /** @brief Binds the static object boxes (null unbinds; SA bind_boxes). */
    void bind_boxes(const StaticObjectBoxes *boxes) { boxes_ = boxes; }

    /** @brief True when @p value is finite with |x|, |z| <= world_horizontal_limit and y in
     * [world_min_y, world_max_y], all inclusive (SA within_bounds). O(1). */
    static bool within_bounds(Vec3 value);

    /**
     * @brief Floor of the column (@p x, @p z), SA floor_at (SA:575-587).
     *
     * Terrain at the column is the floor when it is at or below @p probe_top;
     * above it, with @p terrain_blocks, the answer is terrain_step_exceeded.
     * The store's top_below(x, z, @p hull_top) replaces it when strictly higher
     * (terrain wins a tie). With neither, finite terrain gives
     * terrain_step_exceeded and absent terrain its missing_floor_error(). The
     * store is skipped when none is bound.
     * Cost: O(1) plus StaticGeometry::top_below.
     */
    FloorAnswer floor_at(double x, double z, double probe_top, double hull_top, bool terrain_blocks) const;

    /**
     * @brief Accepts, settles or rejects the move of a body from @p origin by
     * @p displacement, SA validate_motion (SA:589-637).
     *
     * In order: collision_geometry_unavailable without a store or boxes;
     * non_finite_motion; world_bounds_exceeded when origin + displacement is
     * outside within_bounds(). With h the horizontal length of the displacement
     * and slope = h tan(max_walkable_slope_degrees), the floor of the candidate
     * column comes from floor_at() with probe_top = max(origin.y, candidate.y)
     * + max_step_height + slope, hull_top = max(origin.y, candidate.y) +
     * max_step_height, and terrain blocking unless the origin is more than
     * terrain_block_margin below the terrain under it (or that terrain is
     * absent, which blocks). A candidate at or below the floor rises onto it,
     * unless the floor is more than max_step_height + slope above the origin
     * (terrain_step_exceeded); one above it snaps down onto it when @p grounded
     * and no more than ground_snap_distance + slope above it. The body box is
     * then swept from the origin to that position (StaticGeometry::sweep_to_contact);
     * a blocker, or else a box holding the settled feet point
     * (StaticObjectBoxes::collision_at), rejects with static_object_collision.
     * A sweep-blocked body that is not on the ground and was falling straight
     * down (displacement x and z exactly 0, y below 0) takes the contact
     * surface at the contact pose (StaticGeometry::find_contact); its normal n
     * goes in the answer, and when the fall projected onto it, f - n (f . n),
     * has a horizontal part, that projection is validated instead (once; it is
     * not vertical, so it cannot slide again) and its answer, with normal and
     * collider, returned when ok.
     *
     * Cost: two O(1) terrain lookups, top_below, one sweep_to_contact and one
     * O(1 + b) box test; a slide-off adds one find_contact and at most one more
     * of all of these.
     */
    WorldAnswer validate_motion(Vec3 origin, Vec3 displacement, bool grounded = true) const;

    /**
     * @brief Settles a spawn point onto the highest floor at or below
     * @p position.y + spawn_settle_headroom, SA settle_spawn (SA:639-650).
     *
     * collision_geometry_unavailable without a store or boxes; unknown_world for
     * a non-finite position; floor_at() with probe_top = hull_top = that ceiling
     * and terrain not blocking gives the floor or its error. The settled feet
     * must leave the body box clear of every static object
     * (StaticGeometry::penetration) and the feet point outside every box, or the
     * answer is static_object_collision. ok answers are grounded, with floor_y
     * the settled height.
     * Cost: O(1) plus top_below, penetration and an O(1 + b) box test.
     */
    WorldAnswer settle_spawn(Vec3 position) const;

private:
    double terrain_height(double x, double z) const;
    std::string terrain_missing_error(double x, double z) const;
    std::string geometry_id(std::int32_t object) const;

    const TerrainSamples *terrain_ = nullptr;
    const StaticGeometry *geometry_ = nullptr;
    const StaticObjectBoxes *boxes_ = nullptr;
};

}  // namespace native_core
