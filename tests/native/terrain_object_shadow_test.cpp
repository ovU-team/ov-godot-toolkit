// The shadow volume tree and the lit fraction of the terrain sun pass, against hand-derived geometry.
//
// Protects: ShadowVolumeBSP (Windows 0x5d9fe0 buildPolyVolume, 0x5da7e0 insertPoly, 0x5d9a00 splitPoly, 0x5da150 / 0x5da300
//           lit area, 0x5d92e0 polygon area, thresholds +-0.005 at 0x7532c8 / 0x7532c4) and the object-shadow branch of
//           lightVector (0x657c80): marked-square gate, lit fraction = lit area / quad area, colour * N.L scaled by the
//           fraction before the ambient is added, terrainAllowLexelSplits leaving the fraction at 1.
// Truth:    areas worked out by hand from the geometry below (a square prism of shadow over [0,4] x [0,4], a half-covered lexel),
//           the known 5-bit values of the HubDay sun (az 30, el 35, colour .505882 .403922 .2, ambient .15 .15 .2): flat lit
//           (B,G,R) = (10,12,14), flat shadow (6,5,5) from the ovNow cache; the half-lit value (8,8,9) is truncate(v * 31 + .5)
//           of ambient + colour * sin 35 * .5: R .29509 -> 9, G .26584 -> 8, B .25736 -> 8. The two original behaviours kept
//           (an empty tree lights nothing; a polygon straddling the last plane of a volume loses the part in front of it) are
//           read from 0x5da150, not from geometry.
#include "native_core/shadow_volume_bsp.hpp"
#include "native_core/terrain_relight.hpp"

#include <cmath>
#include <cstdio>
#include <vector>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static ShadowPoly volume_of(ShadowVolumeBsp &bsp, ShadowPoint a, ShadowPoint b, ShadowPoint c, const float light[3]) {
    ShadowPoly p;
    p.vertices = {a, b, c};
    const ShadowPlane facing = plane_from_points(a, b, c);
    p.plane = {{-facing.normal[0], -facing.normal[1], -facing.normal[2]}, -facing.distance};
    bsp.build_poly_volume(p, light);
    return p;
}

static ShadowPoly quad(float x0, float y0, float x1, float y1, float z) {
    ShadowPoly q;
    q.vertices = {{x0, y0, z}, {x1, y0, z}, {x1, y1, z}, {x0, y1, z}};
    q.plane = plane_from_points(q.vertices[0], q.vertices[1], q.vertices[2]);
    return q;
}

static void check_area(const ShadowVolumeBsp &bsp, const ShadowPoly &q, float expected, const char *what) {
    const float got = bsp.lit_area(q);
    CHECK(std::fabs(got - expected) < 1e-3f, "%s: lit area %.5f, expected %.5f", what, got, expected);
}

int main() {
    const float down[3] = {0.0f, 0.0f, -1.0f};

    // An empty tree: 0x5da150 discards the polygon at once, so nothing is lit.
    ShadowVolumeBsp empty;
    check_area(empty, quad(0, 0, 1, 1, 0), 0.0f, "empty tree");

    // A square occluder at z = 10 over [0,4] x [0,4], two triangles facing the sun (PlaneF normal +z), light straight down.
    ShadowVolumeBsp bsp;
    bsp.insert_poly(volume_of(bsp, {0, 0, 10}, {4, 4, 10}, {4, 0, 10}, down));
    bsp.insert_poly(volume_of(bsp, {0, 0, 10}, {0, 4, 10}, {4, 4, 10}, down));
    CHECK(bsp.volume_count() == 2, "volumes %zu", bsp.volume_count());
    check_area(bsp, quad(1, 1, 2, 2, 0), 0.0f, "ground inside the shadow");
    check_area(bsp, quad(1, 1, 3, 3, 0), 0.0f, "ground across the shared diagonal");
    check_area(bsp, quad(5, 5, 6, 6, 0), 1.0f, "ground outside the shadow");
    check_area(bsp, quad(3.5f, 1, 4.5f, 2, 0), 0.5f, "ground half under the east edge");
    check_area(bsp, quad(-1, -1, 1, 1, 0), 3.0f, "ground with a corner under the shadow (4 - 1)");
    check_area(bsp, quad(1, 1, 2, 2, 20), 1.0f, "a quad above the occluder is lit");

    // A single triangle volume and a vertical quad that crosses its face plane (z = 10): the original drops the part in front of
    // the last plane (0x5da150 case 3), so nothing is reported lit although z in [10, 15] is above the occluder.
    ShadowVolumeBsp one;
    one.insert_poly(volume_of(one, {0, 0, 10}, {8, 8, 10}, {8, 0, 10}, down));  // x >= y footprint
    ShadowPoly wall;
    wall.vertices = {{3, 1, 5}, {4, 1, 5}, {4, 1, 15}, {3, 1, 15}};
    wall.plane = plane_from_points(wall.vertices[0], wall.vertices[1], wall.vertices[2]);
    check_area(one, wall, 0.0f, "vertical quad across the face plane (original drops the lit part)");

    // splitPoly: a vertical quad cut by z = 0. Vertices within 0.005 of the plane lie on it and go to both parts.
    ShadowPoly cut;
    cut.vertices = {{0, 0, -1}, {1, 0, -1}, {1, 0, 1}, {0, 0, 1}};
    ShadowPoly front, back;
    split_shadow_poly(cut, {{0, 0, 1}, 0.0f}, front, back);
    CHECK(front.vertices.size() == 4 && back.vertices.size() == 4, "split sizes %zu %zu", front.vertices.size(), back.vertices.size());
    if (front.vertices.size() == 4 && back.vertices.size() == 4) {
        CHECK(front.vertices[0].x == 1.0f && std::fabs(front.vertices[0].z) < 1e-6f && front.vertices[3].x == 0.0f && std::fabs(front.vertices[3].z) < 1e-6f, "front corners");
        CHECK(back.vertices[2].x == 1.0f && std::fabs(back.vertices[2].z) < 1e-6f && back.vertices[3].x == 0.0f, "back corners");
    }
    ShadowPoly nearly;
    nearly.vertices = {{0, 0, -1}, {1, 0, 0.004f}, {1, 0, 1}, {0, 0, -0.004f}};  // two vertices within 0.005 of the plane
    split_shadow_poly(nearly, {{0, 0, 1}, 0.0f}, front, back);
    CHECK(front.vertices.size() == 3 && back.vertices.size() == 3, "near-plane split sizes %zu (front) %zu (back), expected 3 and 3 (the two vertices within 0.005 go to both parts)", front.vertices.size(), back.vertices.size());

    // A vertex 0.01 off the plane is a front or back vertex (the limits are +-0.005): the same quad with vertices at +-0.01 gives two
    // new vertices, one per crossing edge, and four vertices on each side.
    ShadowPoly beyond;
    beyond.vertices = {{0, 0, -1}, {1, 0, 0.01f}, {1, 0, 1}, {0, 0, -0.01f}};
    split_shadow_poly(beyond, {{0, 0, 1}, 0.0f}, front, back);
    CHECK(front.vertices.size() == 4 && back.vertices.size() == 4, "beyond-limit split sizes %zu (front) %zu (back), expected 4 and 4", front.vertices.size(), back.vertices.size());

    // Insertion keeps what is not yet shadowed. A copy of an occluder lies on its face plane (coplanar goes to the front, 0x5da7e0
    // case 2): it ends at the empty front child and adds no node. A second occluder above the first, over the same footprint, is
    // in front of every side plane and behind the face plane of the first, so it is added: the ground between the two is
    // lit by neither volume alone but sits inside the upper prism.
    ShadowVolumeBsp stacked;
    stacked.insert_poly(volume_of(stacked, {0, 0, 10}, {8, 8, 10}, {8, 0, 10}, down));
    const std::size_t nodes_one = stacked.node_count();
    stacked.insert_poly(volume_of(stacked, {0, 0, 10}, {8, 8, 10}, {8, 0, 10}, down));
    CHECK(stacked.node_count() == nodes_one, "a copy of the occluder added nodes: %zu -> %zu", nodes_one, stacked.node_count());
    stacked.insert_poly(volume_of(stacked, {0, 0, 20}, {8, 8, 20}, {8, 0, 20}, down));
    CHECK(stacked.node_count() == 2 * nodes_one, "the upper occluder should add a whole chain: %zu -> %zu", nodes_one, stacked.node_count());
    check_area(stacked, quad(4, 1, 5, 2, 15), 0.0f, "between the two occluders, under the upper one");
    check_area(stacked, quad(4, 1, 5, 2, 25), 1.0f, "above both occluders");

    // Terrain: flat at height 0 (words 0), 8 m squares, block corner at -1024. HubDay's sun. The occluder triangle at z = 50 has an
    // edge along y whose shadow falls on x = 178, the middle of lexel column 300 (x in [176,180]); it shades x >= 178.
    const std::vector<std::uint16_t> flat(65536, 0);
    TerrainRelightInput in;
    in.heights = flat.data();
    in.sun = {30.0, 35.0, {0.50588202f, 0.40392199f, 0.2f}, {0.15000001f, 0.15000001f, 0.2f}};
    in.generate_level = 1;
    float light[3];
    CHECK(terrain_light_vector(in.sun, light), "sun vector");
    const double t = 50.0 / -static_cast<double>(light[2]);
    const float xe = static_cast<float>(178.0 - t * light[0]);
    ShadowVolumeBsp shade;
    shade.insert_poly(volume_of(shade, {xe, -2000, 50}, {xe, 2000, 50}, {xe + 4000, 0, 50}, light));
    // Winding check by hand: (a - b) x (c - b) = (0, -4000, 0) x (4000, -2000, 0) = (0, 0, +1.6e7), so the plane faces up into the sun.
    CHECK(plane_from_points({xe, -2000, 50}, {xe, 2000, 50}, {xe + 4000, 0, 50}).normal[2] > 0.99f, "occluder faces the sun");
    CHECK(shade.volume_count() == 1, "one volume");
    std::vector<std::uint8_t> all(shadow_square_bitmap_bytes, 0xff), none(shadow_square_bitmap_bytes, 0x00);
    TerrainObjectShadow object;
    object.volumes = &shade;
    object.marked_squares = all.data();
    in.object_shadow = &object;
    std::vector<std::uint8_t> page(512 * 512 * 3);
    const auto at = [&](int row, int col) { return &page[(row * 512 + col) * 3]; };
    const auto expect = [&](int row, int col, int b, int g, int r, const char *what) {
        const std::uint8_t *p = at(row, col);
        CHECK(p[0] == b && p[1] == g && p[2] == r, "%s (row %d col %d): (B,G,R) = (%d,%d,%d), expected (%d,%d,%d)", what, row, col, p[0], p[1], p[2], b, g, r);
    };
    relight_terrain_page(in, page.data());
    for (int row = 200; row < 300; row += 17) {
        expect(row, 280, 10, 12, 14, "lit side");
        expect(row, 299, 10, 12, 14, "last lit lexel");
        expect(row, 300, 8, 8, 9, "half-covered lexel");
        expect(row, 301, 6, 5, 5, "first shadowed lexel");
        expect(row, 330, 6, 5, 5, "shadowed side");
    }
    // Squares the casters did not mark never ask the tree.
    object.marked_squares = none.data();
    relight_terrain_page(in, page.data());
    expect(250, 300, 10, 12, 14, "unmarked square");
    expect(250, 330, 10, 12, 14, "unmarked square under the shadow");
    // terrainAllowLexelSplits leaves the fraction at 1.
    object.marked_squares = all.data();
    object.allow_lexel_splits = true;
    relight_terrain_page(in, page.data());
    expect(250, 300, 10, 12, 14, "splits allowed");
    expect(250, 330, 10, 12, 14, "splits allowed, shadowed side");

    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("terrain_object_shadow_test: all checks passed\n");
    return 0;
}
