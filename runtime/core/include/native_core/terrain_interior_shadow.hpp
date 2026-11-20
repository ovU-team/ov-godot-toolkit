#pragma once

#include "native_core/shadow_volume_bsp.hpp"

#include <cstdint>
#include <vector>

namespace native_core {

/// One surface of an interior detail level, in the terms SceneLighting's interior shadow pass reads (Interior::Surface, Windows
/// 0x657380 / 0x656790).
struct InteriorShadowSurface {
    /// Object-space points of the surface's winding in the order of Interior::indices[windingStart .. +windingCount).
    std::vector<ShadowPoint> winding;
    /// Surface::fanMask (offset +0x14 of the 0x30-byte surface): bit k keeps the k-th vertex of the reordered winding.
    std::uint32_t fan_mask{};
    /// The surface's plane as Interior::getPlane returns it: the 0x8000 flip bit of the stored plane index already applied, so the
    /// normal points out of the surface (the sense 0x657380 tests against the light).
    ShadowPlane outward;
};

/// Windows 0x657380 for one surface and sun: skip it unless its world normal n satisfies n . light <= -0.01 (the constant at
/// 0x7f62d4 negated), then build the polygon as 0x656790 does and set `out` (the caller runs ShadowVolumeBsp::build_poly_volume
/// and insert_poly, as 0x657380 calls buildPolyVolume inside 0x656790 and insertPoly after it).
///
/// The winding points are scaled by `scale`, then taken through the object's `transform` rows. They are reordered from the
/// interior's triangle-strip winding to polygon order, 0, 1, 3, 5, ..., then the even indices from the highest down to 2, and only
/// the positions whose fan-mask bit is set are kept. The polygon's plane is the surface's plane through 0x5ae4d0 with the
/// outward sense negated, so the inside of the shadow is on the positive side.
/// Returns false when the surface does not face the sun. Cost: O(winding size).
bool interior_shadow_poly(const InteriorShadowSurface &surface, const float transform[3][4], const float scale[3], const float light[3], ShadowPoly &out);

} // namespace native_core
