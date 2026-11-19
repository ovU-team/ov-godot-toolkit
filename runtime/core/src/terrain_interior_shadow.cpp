#include "native_core/terrain_interior_shadow.hpp"

namespace native_core {

bool interior_shadow_poly(const InteriorShadowSurface &surface, const float transform[3][4], const float scale[3], const float light[3], ShadowPoly &out) {
    const ShadowPlane world = transform_plane_to_world(transform, scale, surface.outward.normal, surface.outward.distance);
    const double facing = static_cast<double>(light[2]) * world.normal[2] + static_cast<double>(light[0]) * world.normal[0] + static_cast<double>(light[1]) * world.normal[1];
    if (!(static_cast<float>(facing) <= -0.01f)) return false;

    const std::size_t n = surface.winding.size();
    std::vector<ShadowPoint> moved(n);
    for (std::size_t k = 0; k < n; ++k) {
        const ShadowPoint &p = surface.winding[k];
        const float x = scale[0] * p.x, y = scale[1] * p.y, z = scale[2] * p.z;
        const auto row = [&](int r) {
            return static_cast<float>(static_cast<double>(x) * transform[r][0] + static_cast<double>(y) * transform[r][1] + static_cast<double>(z) * transform[r][2] + transform[r][3]);
        };
        moved[k] = {row(0), row(1), row(2)};
    }
    std::vector<std::size_t> order(n);
    std::size_t filled = 0;
    if (n > 0) order[filled++] = 0;
    for (std::size_t odd = 1; odd < n; odd += 2) order[filled++] = odd;
    for (std::size_t even = (n - 1) & ~static_cast<std::size_t>(1); even != 0 && n > 0; even -= 2) order[filled++] = even;

    out = ShadowPoly{};
    for (std::size_t k = 0; k < n; ++k)
        if ((surface.fan_mask >> (k & 31)) & 1u) out.vertices.push_back(moved[order[k]]);
    out.plane = {{-world.normal[0], -world.normal[1], -world.normal[2]}, -world.distance};
    return true;
}

} // namespace native_core
