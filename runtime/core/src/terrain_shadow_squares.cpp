#include "native_core/terrain_shadow_squares.hpp"

#include <algorithm>
#include <cmath>

namespace native_core {
namespace {

// Constants read from the 2015 executable's data (checked with tools/lighting/read_pe_constants.py).
constexpr float face_normal[6][3] = {{1, 0, 0}, {-1, 0, 0}, {0, 1, 0}, {0, -1, 0}, {0, 0, 1}, {0, 0, -1}};  // 0x7f6758
constexpr int face_corner[6][4] = {{7, 6, 4, 5}, {0, 2, 3, 1}, {7, 3, 2, 6}, {0, 1, 5, 4}, {7, 5, 1, 3}, {0, 4, 6, 2}};  // 0x7f6638
// 0x7f6698, read as [listed face][other face] (the original indexes other + listed * 6): the bit of the listed face's edge
// list that the other face shares; checked against the corner table above (face 0 = 7 6 4 5 shares edge 7-6 with face 2).
constexpr unsigned edge_shared[6][6] = {{0, 0, 1, 4, 8, 2}, {0, 0, 2, 8, 4, 1}, {8, 2, 0, 0, 1, 4}, {4, 1, 0, 0, 2, 8}, {1, 4, 8, 2, 0, 0}, {2, 8, 4, 1, 0, 0}};
constexpr float facing_threshold = 0.01f;  // 0x7f62d4
constexpr float duplicate_dot = 0.999f;    // 0x7f62d8
constexpr float duplicate_distance = 0.001f;  // 0x7f62dc
constexpr double volume_reach = 10.0;      // 0x755748, buildPolyVolume
constexpr double height_scale = 0.03125;   // 0x7546f0

using V3 = ShadowPoint;

/// testSquare 0x65a650. Returns 0xffff when the box is wholly outside a plane of the mask, otherwise the mask of the
/// planes the box still straddles.
unsigned test_square(const float lo[3], const float hi[3], unsigned mask, const std::vector<ShadowPlane> &planes) {
    unsigned straddling = 0;
    for (std::size_t i = 0; i < planes.size(); ++i) {
        const unsigned bit = 1u << (i & 31);
        if (!(mask & bit)) continue;
        const ShadowPlane &p = planes[i];
        float far_point[3], near_point[3];  // most positive and most negative corner along the normal
        for (int k = 0; k < 3; ++k) {
            far_point[k] = p.normal[k] <= 0.0f ? lo[k] : hi[k];
            near_point[k] = p.normal[k] <= 0.0f ? hi[k] : lo[k];
        }
        const double d = static_cast<double>(p.distance);
        const auto along = [&](const float *q) {
            return static_cast<double>(p.normal[2]) * q[2] + static_cast<double>(p.normal[0]) * q[0] + static_cast<double>(p.normal[1]) * q[1];
        };
        if (along(far_point) <= -(d + 0.0)) return 0xffffu;
        if (along(near_point) <= -d) straddling |= bit;
    }
    return straddling;
}

} // namespace

ShadowPlane plane_from_points(const ShadowPoint &a, const ShadowPoint &b, const ShadowPoint &c) {
    const float nx = (a.y - b.y) * (c.z - b.z) - (a.z - b.z) * (c.y - b.y);
    const float ny = (c.x - b.x) * (a.z - b.z) - (a.x - b.x) * (c.z - b.z);
    const float nz = (c.y - b.y) * (a.x - b.x) - (a.y - b.y) * (c.x - b.x);
    const float squared = static_cast<float>((static_cast<double>(nx) * nx + static_cast<double>(ny) * ny) + static_cast<double>(nz) * nz);
    ShadowPlane p;
    if (squared == 0.0f) {
        p.normal[0] = 0.0f; p.normal[1] = 0.0f; p.normal[2] = 1.0f;  // Point3F::normalize 0x5ad2a0 leaves (0, 0, 1)
    } else {
        const float inverse = static_cast<float>(1.0 / static_cast<double>(static_cast<float>(std::sqrt(static_cast<double>(squared)))));
        p.normal[0] = static_cast<float>(static_cast<double>(nx) * inverse);
        p.normal[1] = static_cast<float>(static_cast<double>(ny) * inverse);
        p.normal[2] = static_cast<float>(static_cast<double>(nz) * inverse);
    }
    p.distance = static_cast<float>(-(static_cast<double>(b.z) * p.normal[2] + static_cast<double>(b.y) * p.normal[1] + static_cast<double>(b.x) * p.normal[0]));
    return p;
}

ShadowPlane transform_plane_to_world(const float transform[3][4], const float scale[3], const float normal[3], float distance) {
    double n[3];
    for (int r = 0; r < 3; ++r) {
        n[r] = 0.0;
        for (int k = 0; k < 3; ++k) n[r] += transform[r][k] * (static_cast<double>(normal[k]) / scale[k]);
    }
    const double length = std::sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
    for (double &v : n) v /= length;
    double p_object[3];
    for (int k = 0; k < 3; ++k) p_object[k] = -static_cast<double>(distance) * normal[k] * scale[k];
    double pw[3];
    for (int r = 0; r < 3; ++r) pw[r] = transform[r][0] * p_object[0] + transform[r][1] * p_object[1] + transform[r][2] * p_object[2] + transform[r][3];
    const double d_world = -(n[0] * pw[0] + n[1] * pw[1] + n[2] * pw[2]);
    return {{static_cast<float>(n[0]), static_cast<float>(n[1]), static_cast<float>(n[2])}, static_cast<float>(d_world)};
}

bool TerrainHeightBounds::build(const std::uint16_t *heights) {
    if (!heights) return false;
    for (int level = 0; level <= 8; ++level) {
        const int nodes = 256 >> level, size = 1 << level;
        minimum[level].assign(static_cast<std::size_t>(nodes) * nodes, 0xffff);
        maximum[level].assign(static_cast<std::size_t>(nodes) * nodes, 0);
        for (int ny = 0; ny < nodes; ++ny)
            for (int nx = 0; nx < nodes; ++nx) {
                std::uint16_t lo = 0xffff, hi = 0;
                for (int dy = 0; dy <= size; ++dy)
                    for (int dx = 0; dx <= size; ++dx) {
                        const std::uint16_t w = heights[((nx * size + dx) & 255) + (((ny * size + dy) & 255) << 8)];
                        lo = std::min(lo, w);
                        hi = std::max(hi, w);
                    }
                minimum[level][static_cast<std::size_t>(ny) * nodes + nx] = lo;
                maximum[level][static_cast<std::size_t>(ny) * nodes + nx] = hi;
            }
    }
    return true;
}

bool static_shadow_planes(const StaticShadowCaster &c, const float light[3], std::vector<ShadowPlane> &out) {
    out.clear();
    // World corners, corner index bits x = 4, y = 2, z = 1 (0x7f67a0), minimum for a clear bit.
    V3 corner[8];
    for (int i = 0; i < 8; ++i) {
        const float lx = ((i & 4) ? c.box_maximum[0] : c.box_minimum[0]) * c.scale[0];
        const float ly = ((i & 2) ? c.box_maximum[1] : c.box_minimum[1]) * c.scale[1];
        const float lz = ((i & 1) ? c.box_maximum[2] : c.box_minimum[2]) * c.scale[2];
        const auto row = [&](int r) {
            return static_cast<float>(static_cast<double>(lz) * c.transform[r][2] + static_cast<double>(lx) * c.transform[r][0] +
                                      static_cast<double>(ly) * c.transform[r][1] + c.transform[r][3]);
        };
        corner[i] = {row(0), row(1), row(2)};
    }
    // The world plane of each face: inverse-transpose of (rotation * scale), pointing out of the box.
    int used[3];
    ShadowPlane inside[3];  // the face planes with the normal turned into the box
    int count = 0;
    for (int f = 0; f < 6 && count < 3; ++f) {
        const int axis = f >> 1;
        const float d_object = (f & 1) == 0 ? -c.box_maximum[axis] : c.box_minimum[axis];
        const ShadowPlane world = transform_plane_to_world(c.transform, c.scale, face_normal[f], d_object);
        const double n[3] = {world.normal[0], world.normal[1], world.normal[2]};
        const double d_world = world.distance;
        const float facing = static_cast<float>(static_cast<double>(light[2]) * static_cast<float>(n[2]) + static_cast<double>(light[0]) * static_cast<float>(n[0]) +
                                                static_cast<double>(light[1]) * static_cast<float>(n[1]));
        if (facing < facing_threshold) {
            used[count] = f;
            inside[count] = {{static_cast<float>(-n[0]), static_cast<float>(-n[1]), static_cast<float>(-n[2])}, static_cast<float>(-d_world)};
            ++count;
        }
    }
    if (count == 0) return false;

    std::vector<ShadowPlane> store;
    for (int a = 0; a < count; ++a) {
        unsigned shared = 0;
        for (int b = 0; b < count; ++b) shared |= edge_shared[used[a]][used[b]];
        V3 quad[4];
        for (int k = 0; k < 4; ++k) quad[k] = corner[face_corner[used[a]][k]];
        for (int k = 0; k < 4; ++k) {  // buildPolyVolume 0x5d9fe0: one plane per edge that has two distinct end points
            const V3 &from = quad[k], &to = quad[(k + 1) % 4];
            if (from.x == to.x && from.y == to.y && from.z == to.z) continue;
            const V3 reach{static_cast<float>(to.x + static_cast<double>(light[0]) * volume_reach), static_cast<float>(to.y + static_cast<double>(light[1]) * volume_reach),
                           static_cast<float>(to.z + static_cast<double>(light[2]) * volume_reach)};
            if ((shared & 1u) == 0) store.push_back(plane_from_points(from, to, reach));
            shared >>= 1;
        }
    }
    std::size_t kept = store.size();
    if (count == 2 && !store.empty()) {
        // The original bounds both loops by the face count (2) while the list holds more planes.
        if (store.size() < 2) store.resize(2);
        for (std::size_t j = 0; j < 2;) {
            bool removed = false;
            for (std::size_t m = 0; m < 2; ++m) {
                if (j == m) continue;
                const double dot = static_cast<double>(store[j].normal[2]) * store[m].normal[2] + static_cast<double>(store[m].normal[0]) * store[j].normal[0] +
                                   static_cast<double>(store[m].normal[1]) * store[j].normal[1];
                if (duplicate_dot < dot && std::fabs(store[j].distance - store[m].distance) < duplicate_distance) {
                    store.erase(store.begin() + static_cast<std::ptrdiff_t>(j));
                    kept = kept < 2 ? 0 : kept - 1;
                    removed = true;
                    break;
                }
            }
            if (!removed) ++j;
        }
        store.resize(kept);
    }
    out = store;
    for (int a = 0; a < count; ++a) out.push_back(inside[a]);
    return true;
}

bool mark_shadowed_squares(const TerrainHeightBounds &bounds, float origin_x, float origin_y, int square_size,
                           const std::vector<ShadowPlane> &planes, std::uint8_t *bitmap) {
    if (!bitmap || bounds.minimum[8].empty() || square_size < 1) return false;
    struct Node {
        int level, x, y;
        unsigned mask;
    };
    std::vector<Node> stack{{8, 0, 0, 0xffu}};
    bool any = false;
    while (!stack.empty()) {
        Node n = stack.back();
        stack.pop_back();
        unsigned mask = n.mask;
        if (mask != 0) {
            const std::size_t at = (static_cast<std::size_t>(n.y >> n.level) << (8 - n.level)) + (static_cast<std::size_t>(n.x) >> n.level);
            const float lo[3] = {static_cast<float>(n.x * square_size) + origin_x, static_cast<float>(n.y * square_size) + origin_y,
                                 static_cast<float>(static_cast<double>(bounds.minimum[n.level][at]) * height_scale)};
            const float extent = static_cast<float>(square_size << n.level);
            const float hi[3] = {extent + lo[0], extent + lo[1], static_cast<float>(static_cast<double>(bounds.maximum[n.level][at]) * height_scale)};
            mask = test_square(lo, hi, mask, planes);
            if (mask == 0xffffu) continue;
        }
        if (n.level == 0) {
            const unsigned index = static_cast<unsigned>(n.y) * 256u + static_cast<unsigned>(n.x);
            bitmap[index >> 3] |= static_cast<std::uint8_t>(1u << (index & 7));
            any = true;
            continue;
        }
        const int half = 1 << (n.level - 1);
        for (int k = 0; k < 4; ++k) stack.push_back({n.level - 1, n.x + (k & 1) * half, n.y + (k >> 1) * half, mask});
    }
    return any;
}

bool mark_interior_proxy_squares(const TerrainHeightBounds &bounds, float origin_x, float origin_y, int square_size,
                                 const std::vector<ShadowPlane> &proxy_planes, const std::vector<ShadowPlane> &proxy_polygon_planes, std::uint8_t *bitmap) {
    std::vector<ShadowPlane> planes(proxy_planes);
    planes.insert(planes.end(), proxy_polygon_planes.begin(), proxy_polygon_planes.end());
    return mark_shadowed_squares(bounds, origin_x, origin_y, square_size, planes, bitmap);
}

} // namespace native_core
