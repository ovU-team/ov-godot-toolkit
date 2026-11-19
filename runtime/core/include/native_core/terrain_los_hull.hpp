#pragma once

#include "native_core/terrain_shadow_squares.hpp"

#include <vector>

namespace native_core {

/// The planes TSMesh::buildConvexHull (Windows 0x621b20) keeps for one mesh: normal and k with the plane n . p = k, the normal pointing out of a
/// clockwise-wound triangle.
struct LosHull {
    std::vector<ShadowPoint> normals;
    std::vector<float> offsets;
};

/// Builds the hull of one mesh from its triangles (nine floats each, vertices a, b, c in primitive order, strips already expanded as TSMesh does:
/// 0 1 2, 2 1 3, 2 3 4, ...). Per triangle, TSMesh::addHullPlane (0x621750): the normal is (c - a) x (b - a) rejected when its squared length is below
/// 0.001, in which case the edge pairs at b and at c are tried (their cross products have the opposite pairing: (a - b) x (c - b), (b - c) x (a - c));
/// all three degenerate drops the triangle. The normal is normalised (0x5ad2a0) and k is n . a (always the first vertex). A plane is not added
/// when an existing one has n . n' above 0.99 and |k - k'| below 0.01. Concave meshes keep every plane: the original's return value (convex or not)
/// is not used by the ray test.
/// Cost: O(T * H) for T triangles and H planes kept.
LosHull build_los_hull(const std::vector<float> &triangles);

/// Where a segment enters a hull: the fraction along the segment (what TSMesh::castRay stores as the hit's t, local_2c / local_28 at 0x62043d) and the
/// outward normal of the plane it crosses there (object space, as the hull holds it).
struct LosHullHit {
    double t{};
    ShadowPoint normal{};
};

/// TSMesh::castRay (Windows 0x6202b0) on one hull, with the entry fraction and plane: see los_hull_ray for the rule; false leaves `hit` unchanged.
bool los_hull_cast(const LosHull &hull, const ShadowPoint &start, const ShadowPoint &end, LosHullHit &hit);

/// TSMesh::castRay (Windows 0x6202b0) on one hull: true when the segment from `start` to `end` enters the hull from outside. For each plane with
/// distances a = n . start - k and b = n . end - k: both on the outside (a * b > 0, a > 0) miss; a crossing or touching plane (a * b <= 0, not both
/// zero) at t = |a| / |a - b| raises the entry value when a > 0 (start outside) and lowers the exit value otherwise; entry starts at -0.01, exit at
/// 1.01 (0x7534c8, 0x7534c4). The segment hits when some plane raised the entry and the entry does not pass the exit. A start inside the hull never hits.
/// Known difference: the original orders its fraction tests by cross-multiplied products with sign tricks; this port compares the fractions directly.
/// Cost: O(H).
bool los_hull_ray(const LosHull &hull, const ShadowPoint &start, const ShadowPoint &end);

} // namespace native_core
