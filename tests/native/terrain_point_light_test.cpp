// The point-light pass of the terrain relight, against hand-derived values.
//
// Protects: sgLightingModelAdvanced::sgLightingLM (Windows 0x6441a0: distance cut-off, 1 - d^2 / r^2 attenuation, N.L with UseNormals,
//           (1 - LocalAmbientAmount) scaling, clamps), the lexel loop of sgTerrainLightMap::sgCalculateLighting (0x648ea0: corner position,
//           truncated bounds, strict `<` loop limits, 1-row sample lag after r0, height/normal of 0x603b80, 1/255 colour threshold at 0x7903f0,
//           shadow ray for lights that cast), the 3 x 3 filter of 0x6481f0 (weights 0.1 / 0.125 from 0x7f5f54..0x7f5f74, border kept, alpha 1 + sum)
//           and the sun-plus-lights combine of 0x657ab0 (sun clamped, light map added, clamped, packed).
// Truth:    values worked out by hand from the formulas in the decompile and the cache's known 5-bit values: HubDay sun (az 30, el 35, colour
//           .505882 .403922 .2, ambient .15 .15 .2) on flat ground gives (B,G,R) = (10,12,14); with a map value of .2 on each channel the
//           clamped sums are R .64018, G .58167, B .51472 -> truncate(v * 31 + .5) = 20, 18, 16. The model values are hand-evaluated: a light
//           10 m above a point of flat ground with radius 20 gives attenuation 1 - 100 / 400 = .75, and (1 - .2) * .75 = .6.
#include "native_core/terrain_point_lights.hpp"
#include "native_core/terrain_relight.hpp"

#include <cmath>
#include <cstdio>
#include <vector>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)
static bool close(float a, float b, float eps = 1e-4f) { return std::fabs(a - b) < eps; }

int main() {
    TerrainPointLight light;
    light.position = {0, 0, 10};
    light.colour[0] = 1.0f; light.colour[1] = 0.5f; light.colour[2] = 0.25f; light.colour[3] = 1.0f;
    light.radius = 20.0f;
    light.local_ambient_amount = 0.2f;
    const float up[3] = {0, 0, 8};  // raw terrain normal of flat ground at 8 m squares: (0, 0, square)
    float colour[4], direction[3];

    CHECK(point_light_diffuse(light, {0, 0, 0}, up, colour, direction), "lit point rejected");
    CHECK(close(colour[0], 0.6f) && close(colour[1], 0.3f) && close(colour[2], 0.15f) && close(colour[3], 0.6f), "straight below: (%g,%g,%g,%g), expected (.6,.3,.15,.6)", colour[0], colour[1], colour[2], colour[3]);
    CHECK(close(direction[2], 1.0f) && close(direction[0], 0.0f), "direction (%g,%g,%g)", direction[0], direction[1], direction[2]);

    // 6 m to the side: d^2 = 136, attenuation .66, N.L = 10 / sqrt(136) = .857493, factor .8 * .66 * .857493 = .452756.
    CHECK(point_light_diffuse(light, {6, 0, 0}, up, colour, direction) && close(colour[0], 0.452756f, 1e-4f), "6 m aside: %g, expected .452756", colour[0]);
    CHECK(close(direction[0], -0.514496f, 1e-4f) && close(direction[2], 0.857493f, 1e-4f), "direction aside (%g,%g,%g)", direction[0], direction[1], direction[2]);
    // Without UseNormals the angle is ignored: .8 * .66.
    TerrainPointLight flat_lit = light;
    flat_lit.use_normals = false;
    CHECK(point_light_diffuse(flat_lit, {6, 0, 0}, up, colour, direction) && close(colour[0], 0.528f, 1e-4f), "UseNormals off: %g, expected .528", colour[0]);
    // A normal turned away gives zero, still "in range".
    const float down[3] = {0, 0, -8};
    CHECK(point_light_diffuse(light, {0, 0, 0}, down, colour, direction) && colour[0] == 0.0f, "facing away: %g", colour[0]);
    // Beyond the radius nothing is written.
    colour[0] = 7.0f;
    CHECK(!point_light_diffuse(light, {0, 0, -11}, up, colour, direction) && colour[0] == 7.0f, "21 m below is outside the radius 20");
    CHECK(point_light_diffuse(light, {0, 0, -10}, up, colour, direction), "exactly 20 m is inside (0x6441a0 returns only when radius^2 < d^2)");

    // Zone restriction (head of 0x648ea0): outside means the light's zone or its other zone is 0.
    {
        const auto r = [](bool d, bool a, int z, int o) { return point_light_zone_rule(d, a, z, o); };
        CHECK(r(true, true, 0, -1).diffuse && r(true, true, 0, -1).ambient && r(true, true, 0, -1).applies(), "a light in zone 0 is never restricted");
        CHECK(!r(true, true, 3, -1).applies(), "restricted both ways, in zone 3, no other zone: skipped");
        CHECK(r(true, true, 3, 0).diffuse && r(true, true, 3, 0).ambient, "restricted, in zone 3 but its object also reaches zone 0: applies");
        CHECK(!r(true, false, 3, -1).diffuse && r(true, false, 3, -1).ambient && r(true, false, 3, -1).applies(), "diffuse restricted only: ambient still goes through, diffuse does not");
        CHECK(r(false, true, 3, 5).diffuse && !r(false, true, 3, 5).ambient, "ambient restricted only");
        CHECK(r(false, false, 3, 5).diffuse && r(false, false, 3, 5).ambient, "unrestricted lights always apply");
    }

    // The lexel loop on flat ground at height 0, 8 m squares, block corner at -1024: lexel (column 100, sample_row 100) has its corner at (-624, -624).
    // 0x648ea0 truncates bounds [c0, c1) = [97, 102) and [r0, r1) = [97, 102) and samples row == r0 ? r0 : row - 1, so the peak lands on stored row 101.
    const std::vector<std::uint16_t> flat(65536, 0);
    TerrainPointLight over;
    over.position = {-624, -624, 5};
    over.radius = 10.0f;
    over.colour[0] = over.colour[1] = over.colour[2] = over.colour[3] = 1.0f;
    TerrainLightMap map;
    accumulate_point_light(over, flat.data(), nullptr, 8, -1024.0f, -1024.0f, {}, map);
    const auto px = [&](int col, int row, int k) { return map[(static_cast<std::size_t>(row) * 512 + static_cast<std::size_t>(col)) * 4 + static_cast<std::size_t>(k)]; };
    CHECK(close(px(100, 101, 0), 0.75f), "lexel under the light (row 101): %g, expected .75 (1 - 25 / 100)", px(100, 101, 0));
    // Stored (101, 101) samples (101, 100) and stored (100, 100) samples (100, 99): d^2 = 16 + 25 = 41, attenuation .59, N.L = 5 / sqrt(41) = .780869 -> .460723.
    CHECK(close(px(101, 101, 0), 0.460723f, 1e-4f) && close(px(100, 100, 0), 0.460723f, 1e-4f), "neighbours: %g %g", px(101, 101, 0), px(100, 100, 0));
    CHECK(px(100, 101, 3) > 0.74f && px(100, 102, 0) == 0.0f && px(102, 101, 0) == 0.0f && px(110, 100, 0) == 0.0f,
          "range edge or strict < c1/r1 bounds: r102=%g c102=%g", px(100, 102, 0), px(102, 101, 0));
    // When r0 is clamped to 0 near the origin edge, both row 0 and row 1 sample r0 = 0, then row 2 samples row 1.
    {
        TerrainPointLight edge = over;
        edge.position = {-624, -1020, 5};
        TerrainLightMap emap;
        accumulate_point_light(edge, flat.data(), nullptr, 8, -1024.0f, -1024.0f, {}, emap);
        const auto ep = [&](int col, int row) { return emap[(static_cast<std::size_t>(row) * 512 + static_cast<std::size_t>(col)) * 4u]; };
        CHECK(close(ep(100, 0), 0.460723f, 1e-4f) && close(ep(100, 1), 0.460723f, 1e-4f) && close(ep(100, 2), 0.75f, 1e-4f),
              "clamped r0 duplicate: r0=%g r1=%g r2=%g", ep(100, 0), ep(100, 1), ep(100, 2));
    }
    // Shadow ray: a blocked ray removes the lexel only for lights that cast shadows, and the ray ends 0.5 m from the point towards the light.
    TerrainPointLight casting = over;
    casting.casts_shadows = true;
    ShadowPoint seen_start{}, seen_end{};
    TerrainLightMap shadowed;
    accumulate_point_light(casting, flat.data(), nullptr, 8, -1024.0f, -1024.0f, [&](const ShadowPoint &s, const ShadowPoint &e) { seen_start = s; seen_end = e; return true; }, shadowed);
    CHECK(shadowed.size() == map.size() && shadowed[(101u * 512u + 100u) * 4u] == 0.0f, "blocked ray should drop the lexel");
    accumulate_point_light(casting, flat.data(), nullptr, 8, -1024.0f, -1024.0f, [&](const ShadowPoint &s, const ShadowPoint &e) { seen_start = s; seen_end = e; return false; }, shadowed);
    CHECK(close(shadowed[(101u * 512u + 100u) * 4u], 0.75f), "open ray should keep the lexel");
    // Single-lexel box light (r0 = 97, r1 = 102): only (col 100, sample_row 100) has d^2 = 56.25 <= 65.61, stored at row 101.
    casting.position = {-624, -624, 7.5f};
    casting.radius = 8.1f;
    accumulate_point_light(casting, flat.data(), nullptr, 8, -1024.0f, -1024.0f, [&](const ShadowPoint &s, const ShadowPoint &e) { seen_start = s; seen_end = e; return false; }, shadowed);
    CHECK(seen_start.z == 7.5f && close(seen_end.x, -624.0f) && close(seen_end.y, -624.0f) && close(seen_end.z, 0.5f), "ray from (%g,%g,%g) to (%g,%g,%g), expected (.., 7.5) to (-624,-624,.5)", seen_start.x, seen_start.y, seen_start.z, seen_end.x, seen_end.y, seen_end.z);
    // The colour threshold 1/255: .75 * .005 = .00375 is dropped, .75 * .006 = .0045 kept.
    TerrainPointLight faint = over;
    faint.colour[0] = faint.colour[1] = faint.colour[2] = 0.005f;
    TerrainLightMap faint_map;
    accumulate_point_light(faint, flat.data(), nullptr, 8, -1024.0f, -1024.0f, {}, faint_map);
    CHECK(faint_map.empty() || faint_map[(101u * 512u + 100u) * 4u] == 0.0f, "below 1/255 must be dropped");
    faint.colour[0] = faint.colour[1] = faint.colour[2] = 0.006f;
    TerrainLightMap kept_map;
    accumulate_point_light(faint, flat.data(), nullptr, 8, -1024.0f, -1024.0f, {}, kept_map);
    CHECK(close(kept_map[(101u * 512u + 100u) * 4u], 0.0045f, 1e-5f), "above 1/255 must be kept: %g", kept_map[(101u * 512u + 100u) * 4u]);

    // Any one of red, green or blue above 1/255 keeps the lexel: blue alone at .006 is kept, three channels at .005 (.00375 after attenuation) are not.
    TerrainPointLight blue = over;
    blue.colour[0] = blue.colour[1] = 0.0f;
    blue.colour[2] = 0.006f;
    TerrainLightMap blue_map;
    accumulate_point_light(blue, flat.data(), nullptr, 8, -1024.0f, -1024.0f, {}, blue_map);
    CHECK(close(blue_map[(101u * 512u + 100u) * 4u + 2u], 0.0045f, 1e-5f), "blue alone above 1/255 must keep the lexel: %g", blue_map[(101u * 512u + 100u) * 4u + 2u]);
    // A light that does not cast shadows never asks the ray test.
    TerrainPointLight open_light = over;
    TerrainLightMap open_map;
    accumulate_point_light(open_light, flat.data(), nullptr, 8, -1024.0f, -1024.0f, [](const ShadowPoint &, const ShadowPoint &) { return true; }, open_map);
    CHECK(close(open_map[(101u * 512u + 100u) * 4u], 0.75f), "a light without castsShadows must ignore the ray: %g", open_map[(101u * 512u + 100u) * 4u]);
    // Column is x and row is y: a light at x = -624 (column 100), y = -600 (sample_row 106, stored row 107) lights column 100, row 107 and not the transposed lexel.
    TerrainPointLight aside = over;
    aside.position = {-624, -600, 5};
    TerrainLightMap aside_map;
    accumulate_point_light(aside, flat.data(), nullptr, 8, -1024.0f, -1024.0f, {}, aside_map);
    CHECK(close(aside_map[(107u * 512u + 100u) * 4u], 0.75f) && aside_map[(100u * 512u + 107u) * 4u] == 0.0f, "column/row: %g at (100,107), %g at (107,100)", aside_map[(107u * 512u + 100u) * 4u], aside_map[(100u * 512u + 107u) * 4u]);

    // The filter: one pixel of 1.0 spreads as 0.1 to itself and the corners, 0.125 to the edge neighbours; alpha is 1; the border is kept.
    TerrainLightMap spike(512 * 512 * 4, 0.0f);
    spike[(100u * 512u + 100u) * 4u] = 1.0f;
    spike[(0u * 512u + 0u) * 4u] = 2.0f;
    filter_point_light_map(spike);
    const auto at = [&](int col, int row, int k) { return spike[(static_cast<std::size_t>(row) * 512 + static_cast<std::size_t>(col)) * 4 + static_cast<std::size_t>(k)]; };
    CHECK(close(at(100, 100, 0), 0.1f) && close(at(99, 100, 0), 0.125f) && close(at(101, 100, 0), 0.125f) && close(at(100, 99, 0), 0.125f) && close(at(100, 101, 0), 0.125f), "edge weights %g %g %g %g centre %g", at(99, 100, 0), at(101, 100, 0), at(100, 99, 0), at(100, 101, 0), at(100, 100, 0));
    CHECK(close(at(99, 99, 0), 0.1f) && close(at(101, 101, 0), 0.1f) && close(at(101, 99, 0), 0.1f) && close(at(99, 101, 0), 0.1f) && at(98, 100, 0) == 0.0f, "corner weights");
    CHECK(at(0, 0, 0) == 2.0f && at(0, 0, 3) == 0.0f && close(at(50, 50, 3), 1.0f), "border kept (%g), alpha of the border (%g) and of an interior pixel (%g)", at(0, 0, 0), at(0, 0, 3), at(50, 50, 3));

    // Combine: HubDay sun on flat ground, then a map of .2 on every channel at one lexel (row 7, column 9) only.
    TerrainRelightInput in;
    in.heights = flat.data();
    in.sun = {30.0, 35.0, {0.50588202f, 0.40392199f, 0.2f}, {0.15000001f, 0.15000001f, 0.2f}};
    in.generate_level = 1;
    std::vector<std::uint8_t> page(512 * 512 * 3);
    relight_terrain_page(in, page.data());
    const auto at_page = [&](int row, int col) { return &page[(static_cast<std::size_t>(row) * 512 + static_cast<std::size_t>(col)) * 3]; };
    CHECK(at_page(7, 9)[0] == 10 && at_page(7, 9)[1] == 12 && at_page(7, 9)[2] == 14, "sun only (%d,%d,%d)", at_page(7, 9)[0], at_page(7, 9)[1], at_page(7, 9)[2]);
    TerrainLightMap point(512 * 512 * 4, 0.0f);
    for (int k = 0; k < 3; ++k) point[(7u * 512u + 9u) * 4u + static_cast<std::size_t>(k)] = 0.2f;
    in.point_light_map = point.data();
    relight_terrain_page(in, page.data());
    CHECK(at_page(7, 9)[0] == 16 && at_page(7, 9)[1] == 18 && at_page(7, 9)[2] == 20, "row 7, column 9: (%d,%d,%d), expected (16,18,20)", at_page(7, 9)[0], at_page(7, 9)[1], at_page(7, 9)[2]);
    CHECK(at_page(9, 7)[0] == 10 && at_page(6, 9)[2] == 14 && at_page(7, 10)[1] == 12, "neighbours and the transposed lexel must keep the sun value");
    for (int k = 0; k < 3; ++k) point[(7u * 512u + 9u) * 4u + static_cast<std::size_t>(k)] = 2.0f;
    relight_terrain_page(in, page.data());
    CHECK(at_page(7, 9)[0] == 31 && at_page(7, 9)[1] == 31 && at_page(7, 9)[2] == 31, "a large map value clamps to 31: (%d,%d,%d)", at_page(7, 9)[0], at_page(7, 9)[1], at_page(7, 9)[2]);

    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("terrain_point_light_test: all checks passed\n");
    return 0;
}
