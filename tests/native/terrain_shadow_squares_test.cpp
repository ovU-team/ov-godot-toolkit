// Shadow-square marking against hand-derived geometry.
//
// Protects: the static-caster shadow region of SceneLighting::TerrainProxy::sgMarkStaticShadow (Windows 0x65ac20:
//           light-facing face choice with threshold 0.01, per-edge volume planes with shared edges dropped, face planes
//           last), the quadtree walk getShadowedSquares 0x65a7c0 with testSquare 0x65a650 (initial mask 0xff, so only
//           the first eight planes prune), and the minimum / maximum nodes of buildGridMap 0x604ed0.
// Truth:    the geometric definition of what the original builds, not this code: a point lies in the shadow region of a
//           box exactly when stepping back towards the sun from it meets the box (a slab test written in this file);
//           the hand-counted squares of a half-space and of a hill (below); the vertex windows of 0x604ed0 (far edge
//           included, indices wrapping at 256) worked out for a ramp.
#include "native_core/terrain_shadow_squares.hpp"

#include <cmath>
#include <cstdio>
#include <random>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static bool bit(const std::vector<std::uint8_t> &map, int x, int y) { const int i = y * 256 + x; return (map[i >> 3] >> (i & 7)) & 1; }
static long count_bits(const std::vector<std::uint8_t> &map) { long n = 0; for (auto b : map) for (int k = 0; k < 8; ++k) n += (b >> k) & 1; return n; }

// Slab test: is there t >= 0 with p - t * light inside the object-space box after undoing scale and transform?
static bool in_shadow_region(const StaticShadowCaster &c, const double light[3], const double p[3]) {
    double q[3], d[3];  // object space, per axis: (R^T (p - t)) / scale
    for (int i = 0; i < 3; ++i) {
        q[i] = d[i] = 0.0;
        for (int r = 0; r < 3; ++r) { q[i] += c.transform[r][i] * (p[r] - c.transform[r][3]); d[i] += c.transform[r][i] * light[r]; }
        q[i] /= c.scale[i];
        d[i] /= c.scale[i];
    }
    double t0 = 0.0, t1 = 1e18;
    for (int i = 0; i < 3; ++i) {  // q - t d in [lo, hi]
        if (std::fabs(d[i]) < 1e-12) { if (q[i] < c.box_minimum[i] || q[i] > c.box_maximum[i]) return false; continue; }
        double a = (q[i] - c.box_maximum[i]) / d[i], b = (q[i] - c.box_minimum[i]) / d[i];
        if (a > b) std::swap(a, b);
        t0 = std::fmax(t0, a);
        t1 = std::fmin(t1, b);
    }
    return t0 <= t1;
}

static bool inside_all(const std::vector<ShadowPlane> &planes, const double p[3], double *margin) {
    double worst = 1e18;
    for (const auto &pl : planes) worst = std::fmin(worst, pl.normal[0] * p[0] + pl.normal[1] * p[1] + pl.normal[2] * p[2] + pl.distance);
    *margin = worst;
    return worst > 0.0;
}

static void check_region(const StaticShadowCaster &c, const float light[3], std::size_t expected_planes, const char *what) {
    std::vector<ShadowPlane> planes;
    CHECK(static_shadow_planes(c, light, planes), "%s: no plane set", what);
    CHECK(planes.size() == expected_planes, "%s: %zu planes, expected %zu", what, planes.size(), expected_planes);
    std::mt19937 rng(7);
    std::uniform_real_distribution<double> spread(-12.0, 12.0);
    const double l[3] = {light[0], light[1], light[2]};
    int agree = 0, tested = 0, inside = 0;
    for (int i = 0; i < 20000; ++i) {
        const double p[3] = {c.transform[0][3] + spread(rng), c.transform[1][3] + spread(rng), c.transform[2][3] + spread(rng)};
        double margin;
        const bool by_planes = inside_all(planes, p, &margin);
        if (std::fabs(margin) < 1e-3) continue;  // on a boundary the two definitions may round either way
        ++tested;
        const bool by_definition = in_shadow_region(c, l, p);
        agree += by_planes == by_definition;
        inside += by_definition;
    }
    CHECK(tested > 15000 && inside > 200, "%s: only %d interior samples of %d", what, inside, tested);
    CHECK(agree == tested, "%s: %d of %d points classified differently from the shadow definition", what, tested - agree, tested);
}

int main() {
    // buildGridMap: heights = 7 x + 13 y (words), node windows include the far edge, wrap at 256.
    std::vector<std::uint16_t> ramp(65536);
    for (int y = 0; y < 256; ++y) for (int x = 0; x < 256; ++x) ramp[x + y * 256] = static_cast<std::uint16_t>(7 * x + 13 * y);
    TerrainHeightBounds ramp_bounds;
    CHECK(ramp_bounds.build(ramp.data()), "build");
    CHECK(ramp_bounds.minimum[0][5 + 7 * 256] == 126 && ramp_bounds.maximum[0][5 + 7 * 256] == 146, "level 0 node (5,7): %u..%u, expected 126..146 (vertices 126 133 139 146)", ramp_bounds.minimum[0][5 + 7 * 256], ramp_bounds.maximum[0][5 + 7 * 256]);
    CHECK(ramp_bounds.minimum[0][255] == 0 && ramp_bounds.maximum[0][255] == 1798, "level 0 node (255,0) wraps to vertex column 0: %u..%u, expected 0..1798", ramp_bounds.minimum[0][255], ramp_bounds.maximum[0][255]);
CHECK(ramp_bounds.minimum[0][255 * 256] == 0 && ramp_bounds.maximum[0][255 * 256] == 3322, "level 0 node (0,255) wraps to vertex row 0: %u..%u, expected 0..3322 (vertices 3315 3322 0 7)", ramp_bounds.minimum[0][255 * 256], ramp_bounds.maximum[0][255 * 256]);
    CHECK(ramp_bounds.minimum[3][2 + 1 * 32] == 216 && ramp_bounds.maximum[3][2 + 1 * 32] == 376, "level 3 node (2,1): %u..%u, expected 216..376", ramp_bounds.minimum[3][2 + 32], ramp_bounds.maximum[3][2 + 32]);
    CHECK(ramp_bounds.minimum[8][0] == 0 && ramp_bounds.maximum[8][0] == 7 * 255 + 13 * 255, "level 8: %u..%u, expected 0..%d", ramp_bounds.minimum[8][0], ramp_bounds.maximum[8][0], 7 * 255 + 13 * 255);

    // Quadtree: flat terrain, half-space x > 0 with the block corner at -1024 and 8 m squares: squares 128..255 only.
    const std::vector<std::uint16_t> flat(65536, 0);
    TerrainHeightBounds flat_bounds;
    flat_bounds.build(flat.data());
    std::vector<std::uint8_t> map(shadow_square_bitmap_bytes, 0);
    ShadowPlane half_space{{1, 0, 0}, 0};
    CHECK(mark_shadowed_squares(flat_bounds, -1024.0f, -1024.0f, 8, {half_space}, map.data()), "half-space marked nothing");
    CHECK(count_bits(map) == 128 * 256 && bit(map, 128, 5) && !bit(map, 127, 5) && bit(map, 255, 255) && !bit(map, 0, 0), "half-space: %ld squares marked, expected %d", count_bits(map), 128 * 256);

    // A hill 20 m high on vertices x 100..110, y 50..60: the plane z > 10 reaches squares x 99..110, y 49..60 only.
    std::vector<std::uint16_t> hill(65536, 0);
    for (int y = 50; y <= 60; ++y) for (int x = 100; x <= 110; ++x) hill[x + y * 256] = 20 * 32;
    TerrainHeightBounds hill_bounds;
    hill_bounds.build(hill.data());
    std::fill(map.begin(), map.end(), 0);
    ShadowPlane above_ten{{0, 0, 1}, -10};
    mark_shadowed_squares(hill_bounds, -1024.0f, -1024.0f, 8, {above_ten}, map.data());
    CHECK(count_bits(map) == 12 * 12 && bit(map, 99, 49) && bit(map, 110, 60) && !bit(map, 98, 49) && !bit(map, 111, 60) && !bit(map, 105, 61), "hill: %ld squares, expected 144", count_bits(map));

    // Only the first eight planes prune (initial mask 0xff at 0x65a7c0): a ninth plane that excludes everything changes nothing.
    std::vector<ShadowPlane> nine(8, ShadowPlane{{0, 0, 1}, 1000});
    nine.push_back({{0, 0, -1}, -1000});
    std::fill(map.begin(), map.end(), 0);
    mark_shadowed_squares(flat_bounds, -1024.0f, -1024.0f, 8, nine, map.data());
    CHECK(count_bits(map) == 65536, "ninth plane pruned: %ld squares marked, expected all 65536", count_bits(map));
    std::fill(map.begin(), map.end(), 0);
    std::vector<ShadowPlane> eight(8, ShadowPlane{{0, 0, 1}, 1000});
    eight[7] = {{0, 0, -1}, -1000};
    CHECK(!mark_shadowed_squares(flat_bounds, -1024.0f, -1024.0f, 8, eight, map.data()) && count_bits(map) == 0, "an eighth plane that excludes everything must prune");

    // An interior proxy (0x65a9f0): the proxy's planes, then its polygons' planes. With neither, nothing can prune: all squares are marked
    // (0x65a650 with a count of zero returns 0, so every node is kept down to level 0). With x > 0 from the first list and y > 0 from the second,
    // squares 128..255 in both axes: 128 * 128.
    std::fill(map.begin(), map.end(), 0);
    CHECK(mark_interior_proxy_squares(flat_bounds, -1024.0f, -1024.0f, 8, {}, {}, map.data()) && count_bits(map) == 65536, "empty interior lists: %ld squares, expected 65536", count_bits(map));
    std::fill(map.begin(), map.end(), 0);
    mark_interior_proxy_squares(flat_bounds, -1024.0f, -1024.0f, 8, {ShadowPlane{{1, 0, 0}, 0}}, {ShadowPlane{{0, 1, 0}, 0}}, map.data());
    CHECK(count_bits(map) == 128 * 128 && bit(map, 128, 128) && !bit(map, 127, 200) && !bit(map, 200, 127), "both lists prune: %ld squares, expected %d", count_bits(map), 128 * 128);

    // Box prism: unit-ish box, sun from +x +y above (light travels towards -x -y down). Faces +x, +y, +z face the sun:
    // 3 faces x 2 unshared edges + 3 face planes = 9 planes.
    StaticShadowCaster box;
    for (int k = 0; k < 3; ++k) { box.box_minimum[k] = -1.5f; box.box_maximum[k] = 2.0f; }
    box.transform[0][3] = 30.0f; box.transform[1][3] = -12.0f; box.transform[2][3] = 40.0f;
    const float light3[3] = {-0.48f, -0.36f, -0.8f};
    check_region(box, light3, 9, "axis-aligned box, three lit faces");

    // Scaled, rotated (60 degrees about z, either sense) and offset: the region is that of the transformed box.
    StaticShadowCaster turned = box;
    turned.scale[0] = 2.0f; turned.scale[1] = 0.5f; turned.scale[2] = 3.0f;
    const float c60 = 0.5f, s60 = 0.8660254f;
    turned.transform[0][0] = c60; turned.transform[0][1] = -s60;
    turned.transform[1][0] = s60; turned.transform[1][1] = c60;
    const float light_turned[3] = {-0.36f, 0.48f, -0.8f};
    check_region(turned, light_turned, 9, "scaled and rotated box");

    // Light (0, -0.6, -0.8): +y (-0.6) and +z (-0.8) are lit, but +x and -x are edge-on (dot 0 < 0.01), so by the face order
    // the faces taken are +x, -x, +y and +z is never reached. Edges: +x and -x each share one edge with +y (3 planes each),
    // +y shares two (2 planes): 3 + 3 + 2 = 8 silhouette planes, plus 3 face planes.
    const float light_edge[3] = {0.0f, -0.6f, -0.8f};
    std::vector<ShadowPlane> edge_planes;
    CHECK(static_shadow_planes(box, light_edge, edge_planes), "edge-on set");
    CHECK(edge_planes.size() == 8 + 3, "edge-on faces +x -x +y: %zu planes, expected 11 (8 silhouette planes + 3 face planes)", edge_planes.size());

    // Light travelling straight up: only the bottom face has n . l = -1; the four side faces are edge-on (0 < 0.01) and come
    // first, so the first three of +x -x +y are taken (the bottom face is never reached).
    const float light_up[3] = {0.0f, 0.0f, 1.0f};
    std::vector<ShadowPlane> up_planes;
    CHECK(static_shadow_planes(box, light_up, up_planes) && up_planes.size() == 8 + 3, "upward light: %zu planes, expected 11", up_planes.size());

    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("terrain_shadow_squares_test: all checks passed\n");
    return 0;
}
