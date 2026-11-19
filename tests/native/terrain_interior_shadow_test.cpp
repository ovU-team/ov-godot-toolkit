// The interior surface polygon of the terrain shadow pass, against hand-derived geometry.
//
// Protects: SceneLighting::TerrainProxy::light's interior path (Windows 0x657380 addInterior: the facing test n . light <= -0.01 on the
//           world plane, 0x656790 buildInteriorPoly: scale then transform, the winding reordering 0, 1, 3, 5, ..., evens descending to 2, the
//           fan-mask selection, the plane negated into the inside-positive sense) and that the resulting volume shades the ground
//           below the surface and nothing else.
// Truth:    the decompile of 0x656790 / 0x657380 worked by hand: a strip-wound quad 0,1,2,3 becomes polygon order 0,1,3,2; six points
//           become 0,1,3,5,4,2; fan mask 0xd keeps reordered positions 0, 2, 3. The facing threshold is the float 0.01 at 0x7f62d4.
//           Areas below are counted from the geometry: a 4 x 4 surface at z = 0, light straight down.
#include "native_core/terrain_interior_shadow.hpp"

#include <cmath>
#include <cstdio>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static const float identity[3][4] = {{1, 0, 0, 0}, {0, 1, 0, 0}, {0, 0, 1, 0}};
static const float unit[3] = {1, 1, 1};

static bool near(const ShadowPoint &p, float x, float y, float z) { return std::fabs(p.x - x) < 1e-5f && std::fabs(p.y - y) < 1e-5f && std::fabs(p.z - z) < 1e-5f; }

int main() {
    const float down[3] = {0.0f, 0.0f, -1.0f};
    InteriorShadowSurface quad;
    // Strip order 0,1,2,3. Torque windings run clockwise seen from outside (the PlaneF normal of the polygon, (a - b) x (c - b), must
    // face the sun for the edge planes to enclose the shadow), so from above: (0,0), (0,4), (4,0), (4,4) -> polygon (0,0), (0,4), (4,4), (4,0).
    quad.winding = {{0, 0, 0}, {0, 4, 0}, {4, 0, 0}, {4, 4, 0}};
    quad.fan_mask = 0xf;
    quad.outward = {{0, 0, 1}, 0.0f};

    ShadowPoly poly;
    CHECK(interior_shadow_poly(quad, identity, unit, down, poly), "a surface facing the sun is rejected");
    CHECK(poly.vertices.size() == 4 && near(poly.vertices[0], 0, 0, 0) && near(poly.vertices[1], 0, 4, 0) && near(poly.vertices[2], 4, 4, 0) && near(poly.vertices[3], 4, 0, 0),
          "strip order 0,1,2,3 should become 0,1,3,2");
    CHECK(poly.plane.normal[2] == -1.0f && poly.plane.distance == 0.0f, "plane (%g,%g,%g,%g), expected (0,0,-1,0)", poly.plane.normal[0], poly.plane.normal[1], poly.plane.normal[2], poly.plane.distance);

    // The volume: ground below the surface is shaded, ground beside and above it is lit.
    ShadowVolumeBsp bsp;
    bsp.build_poly_volume(poly, down);
    bsp.insert_poly(poly);
    const auto lit = [&](float x0, float y0, float x1, float y1, float z) {
        ShadowPoly q;
        q.vertices = {{x0, y0, z}, {x1, y0, z}, {x1, y1, z}, {x0, y1, z}};
        q.plane = plane_from_points(q.vertices[0], q.vertices[1], q.vertices[2]);
        return bsp.lit_area(q);
    };
    CHECK(std::fabs(lit(1, 1, 2, 2, -5) - 0.0f) < 1e-3f, "ground below the surface: lit area %g, expected 0", lit(1, 1, 2, 2, -5));
    CHECK(std::fabs(lit(5, 1, 6, 2, -5) - 1.0f) < 1e-3f, "ground beside the surface: lit area %g, expected 1", lit(5, 1, 6, 2, -5));
    CHECK(std::fabs(lit(3, 1, 5, 2, -5) - 1.0f) < 1e-3f, "ground half under the edge: lit area %g, expected 1 of 2", lit(3, 1, 5, 2, -5));  // x in [3,4] is under the surface
    CHECK(std::fabs(lit(1, 1, 2, 2, 5) - 1.0f) < 1e-3f, "ground above the surface: lit area %g, expected 1", lit(1, 1, 2, 2, 5));

    // Facing: the test is n . light <= -0.01 (the statics' test is < 0.01).
    const float up[3] = {0.0f, 0.0f, 1.0f};
    CHECK(!interior_shadow_poly(quad, identity, unit, up, poly), "a surface facing away from the sun was accepted");
    const float grazing[3] = {0.9999875f, 0.0f, -0.005f};
    CHECK(!interior_shadow_poly(quad, identity, unit, grazing, poly), "n.l = -0.005 must be rejected (limit -0.01)");
    const float steep[3] = {0.9997999f, 0.0f, -0.02f};
    CHECK(interior_shadow_poly(quad, identity, unit, steep, poly), "n.l = -0.02 must be accepted");

    // Fan mask 0xd keeps positions 0, 2, 3 of the reordered winding (0, 1, 3, 2): points 0, 3 and 2 = (0,0), (4,4), (4,0).
    InteriorShadowSurface masked = quad;
    masked.fan_mask = 0xd;
    CHECK(interior_shadow_poly(masked, identity, unit, down, poly) && poly.vertices.size() == 3 && near(poly.vertices[0], 0, 0, 0) && near(poly.vertices[1], 4, 4, 0) && near(poly.vertices[2], 4, 0, 0),
          "fan mask 0xd");

    // Six points on a line x = k: the order is 0, 1, 3, 5, 4, 2; scale 2 and a move of 10 in x and 7 in z.
    InteriorShadowSurface six;
    for (int k = 0; k < 6; ++k) six.winding.push_back({static_cast<float>(k), 0.0f, 0.0f});
    six.fan_mask = 0x3f;
    six.outward = {{0, 0, 1}, 0.0f};
    const float moved[3][4] = {{1, 0, 0, 10}, {0, 1, 0, 0}, {0, 0, 1, 7}};
    const float twice[3] = {2, 1, 1};
    CHECK(interior_shadow_poly(six, moved, twice, down, poly) && poly.vertices.size() == 6, "six points");
    if (poly.vertices.size() == 6) {
        const int order[6] = {0, 1, 3, 5, 4, 2};
        for (int k = 0; k < 6; ++k) CHECK(near(poly.vertices[static_cast<std::size_t>(k)], 10.0f + 2.0f * order[k], 0, 7), "vertex %d: (%g,%g,%g), expected x = %g", k, poly.vertices[static_cast<std::size_t>(k)].x,
                                         poly.vertices[static_cast<std::size_t>(k)].y, poly.vertices[static_cast<std::size_t>(k)].z, 10.0f + 2.0f * order[k]);
    }
    // The plane z = 0 moved up by 7 is z = 7: outward (0,0,1,-7), so the stored inside-positive plane is (0,0,-1,7).
    CHECK(poly.plane.normal[2] == -1.0f && std::fabs(poly.plane.distance - 7.0f) < 1e-5f, "moved plane (%g,%g,%g,%g), expected (0,0,-1,7)", poly.plane.normal[0], poly.plane.normal[1], poly.plane.normal[2], poly.plane.distance);

    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("terrain_interior_shadow_test: all checks passed\n");
    return 0;
}
