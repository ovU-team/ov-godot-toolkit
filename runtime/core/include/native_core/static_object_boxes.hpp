#pragma once

#include "runtime.hpp"

#include <cstddef>
#include <cstdint>
#include <string>
#include <unordered_map>
#include <vector>

namespace native_core {

/**
 * @brief Point-query store of the oriented boxes of placed static objects, the
 * core form of SA OVStaticObjectBoxes (runtime/godot/content/static_authority.cpp,
 * "SA" below, configure and collision_at, SA:438-547).
 *
 * World frame, metres, Y up. Each box is an object's asset-local bounds placed
 * by its transform: basis = R(axis, angle) * diag(scale) with R built as
 * Godot's Basis::set_axis_angle builds it, origin = position. The store keeps
 * the affine inverse of that transform (Godot's Basis::invert, cofactors over
 * the determinant), the local bounds and the world bounds of the eight placed
 * corners.
 *
 * Which world-document objects get a box (collision_profile, the interior
 * exclusion, DTS collision profiles) is the loader's choice, as in SA's
 * configure; add() takes one object that already passed it.
 *
 * Lookup: a uniform grid of grid_cell square cells on the x/z plane lists each
 * box in every cell its world bounds cover, in add order. collision_at() looks
 * only at the cell of the point and answers with the first box, in add order,
 * whose world bounds and local bounds (both grown by collision_epsilon) contain
 * the point.
 *
 * Use: add() boxes, then query; add() is not safe while another thread queries.
 * Queries are const and may run on several threads at once.
 *
 * Cost terms: B boxes, b the boxes listed in one cell, C_i the cells box i
 * covers. add() is O(C_i); collision_at() is O(1 + b). Memory O(B + sum C_i).
 */
class StaticObjectBoxes {
public:
    /// SA static_authority.hpp OVStaticObjectBoxes::STATIC_GRID_CELL (metres): grid cell edge.
    static constexpr double grid_cell = 16.0;
    /// SA static_authority.hpp OVStaticObjectBoxes::COLLISION_EPSILON (metres): growth of both bounds in the point test.
    static constexpr double collision_epsilon = 0.0001;
    /// SA static_authority.cpp EPSILON_SCALE: a scale component, axis length or angle at or below this counts as zero.
    static constexpr double scale_epsilon = 1e-6;
    /// Index meaning "no box".
    static constexpr std::int32_t no_box = -1;

    /**
     * @brief Places one object's box, as SA configure places it (SA:471-503).
     *
     * @param id object id, returned by collision_at(); may be empty (a box with
     *        an empty id still hides the boxes after it in its cell, as in SA).
     * @param position transform origin, metres; must be finite.
     * @param axis, angle rotation about @p axis by @p angle radians. A
     *        non-finite axis or angle, or an axis of length at most
     *        scale_epsilon, means no rotation (SA keeps the identity basis).
     * @param scale per-axis scale; a non-finite component means (1, 1, 1), as
     *        SA reads a missing or invalid scale.
     * @param local_a, local_b opposite corners of the asset-local bounds, in any
     *        order; must be finite.
     * @return the box index (0, 1, ... in add order), or no_box, adding nothing,
     *         when position or bounds are not finite or a scale component has
     *         magnitude below scale_epsilon (SA skipped_degenerate_scale).
     * Cost O(C) for the C cells the world bounds cover.
     */
    std::int32_t add(std::string id, Vec3 position, Vec3 axis, double angle, Vec3 scale, Vec3 local_a, Vec3 local_b);

    /**
     * @brief Id of the first box, in add order, holding @p point, or an empty
     * string when none does (SA collision_at, SA:533-547).
     *
     * Only boxes listed in the grid cell (floor(x / grid_cell), floor(z /
     * grid_cell)) of the point are tested. A box holds the point when the point
     * lies within its world bounds and its inverse-transformed point within its
     * local bounds, both grown by collision_epsilon on every side (inclusive).
     * Cost O(1 + b).
     */
    const std::string &collision_at(Vec3 point) const;

    /** @brief Index form of collision_at(): the first box holding @p point, or no_box. */
    std::int32_t box_at(Vec3 point) const;

    std::size_t size() const { return boxes_.size(); }
    /** @brief Id of box @p box; empty for an unknown index. */
    const std::string &id(std::int32_t box) const;
    /** @brief World bounds of box @p box (zero for an unknown index). */
    Vec3 world_min(std::int32_t box) const;
    Vec3 world_max(std::int32_t box) const;

private:
    struct Box {
        std::string id;
        double inverse[3][3]{};  ///< inverse basis, rows
        Vec3 inverse_origin;
        Vec3 local_min, local_max, world_min, world_max;
    };
    struct CellHash {
        std::size_t operator()(const std::pair<std::int64_t, std::int64_t> &key) const;
    };
    static std::int64_t cell_of(double value);

    std::vector<Box> boxes_;
    std::unordered_map<std::pair<std::int64_t, std::int64_t>, std::vector<std::int32_t>, CellHash> cells_;
};

}  // namespace native_core
