// The replicator's random generator and placement against the published Park-Miller sequence and hand-derived values.
//
// Protects: CreateShapes (Windows 0x4d1c60): the order and count of draws, the refusal rules, the slope limit sin((90 - slope) degrees), the position, rotation and
//           scale it gives a placed shape; TerrainBlock's height and normal for a vertical segment (0x602c40 -> 0x603b80, triangles as 0x601e50 builds them).
//           MRandomLCG (Windows 0x5b0a50 draw, 0x5b0a40 set seed, 0x466500 randF with the 2^-31 of the double at 0x75ce00, 0x405fa0 range):
//           the multiplier 16807, the modulus 2^31 - 1, the split taken from the seed 0x1f31e up, and the scaling.
// Truth:    the draws are the published sequence of the minimal standard generator, reduced here in 64 bits (not by the code under test); the placement is
//           worked by hand from them: x = r1 * R * cos(2 pi r3), y = r2 * R * sin(2 pi r3) for a replicator of outer radius R at the origin, rotation z = 180 r4 degrees
//           (a turn of +angle of a point: rows (cos, -sin), (sin, cos)), scale = 1 + r6; the terrain squares are counted by hand.
//           The generator: the published check of the minimal standard generator (Park and Miller, 1988): from the seed 1 the 10000th value is 1043618065,
//           and the first values are 16807, 282475249, 1622650073, 984943658, 1144108930; the split branch is compared with the plain product
//           reduced in 64 bits at its boundary seeds; randF and the range are worked by hand (16807 / 2^31).
#include "native_core/shape_replicator.hpp"

#include <cmath>
#include <vector>
#include <cstdint>
#include <cstdio>
#include <initializer_list>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

/// The published minimal standard generator in 64 bits: the draw after `seed`.
static std::int64_t park_miller(std::int64_t seed) { return seed * 16807 % 2147483647; }
static double unit(std::int64_t draw) { return static_cast<double>(draw) / 2147483648.0; }

/// A flat ground at height 0 with an up normal, everywhere.
static bool flat_ground(const float start[3], const float end[3], std::uint32_t mask, ReplicatorRayHit &hit) {
    (void)end;
    if (!(mask & replicator_hit_terrain)) return false;
    hit.type_mask = replicator_hit_terrain;
    hit.point[0] = start[0]; hit.point[1] = start[1]; hit.point[2] = 0.0f;
    hit.normal[0] = 0.0f; hit.normal[1] = 0.0f; hit.normal[2] = 1.0f;
    return true;
}

static ReplicatorSettings basic(int seed, unsigned count) {
    ReplicatorSettings s;
    s.seed = seed; s.shape_count = count; s.shape_retries = 1;
    s.outer_radius[0] = s.outer_radius[1] = 100;
    s.allow_terrain = true; s.terrain_slope = 45;
    s.rotate_max[2] = 180.0f; s.scale_min[0] = s.scale_min[1] = s.scale_min[2] = 1.0f; s.scale_max[0] = s.scale_max[1] = s.scale_max[2] = 2.0f;
    s.fix_shape_aspect = true;
    return s;
}

int main() {
    ReplicatorRandom r;
    r.set_seed(1);
    const std::int32_t first[5] = {16807, 282475249, 1622650073, 984943658, 1144108930};
    for (int i = 0; i < 5; ++i) {
        const std::int32_t v = r.rand_int();
        CHECK(v == first[i], "draw %d is %d, expected %d", i + 1, v, first[i]);
    }
    r.set_seed(1);
    std::int32_t v = 0;
    for (int i = 0; i < 10000; ++i) v = r.rand_int();
    CHECK(v == 1043618065, "10000th draw is %d, expected 1043618065", v);

    // The split branch (seeds from 0x1f31e) equals the plain product reduced modulo 2^31 - 1 in 64 bits, at its boundaries.
    for (std::int32_t seed : {0x1f31d, 0x1f31e, 0x1f31f, 0x3e63b, 0x3e63c, 0x7ffffffe, 0x40000000, 686121918}) {
        r.set_seed(seed);
        const std::int64_t want = static_cast<std::int64_t>(seed) * 16807 % 0x7fffffff;
        CHECK(r.rand_int() == want, "seed %d gives a different draw than %lld", seed, static_cast<long long>(want));
    }

    // randF: 16807 * 2^-31 = 7.826369259425611e-6; the second value 282475249 * 2^-31 = 0.13153778814...
    r.set_seed(1);
    CHECK(std::fabs(r.rand_float() - 16807.0 / 2147483648.0) < 1e-18, "randF of the first draw");
    CHECK(std::fabs(r.rand_float() - 282475249.0 / 2147483648.0) < 1e-15, "randF of the second draw");
    // rand_range(2, 3) with the first draw: 2 + 16807 / 2^31 as a float.
    r.set_seed(1);
    const float ranged = r.rand_range(2.0f, 3.0f);
    CHECK(ranged == static_cast<float>(2.0 + 16807.0 / 2147483648.0), "rand_range gave %.9g", ranged);
    // The generator keeps the seed unchanged: a seed of 0 stays 0 (0x5b0a50 does not correct it).
    r.set_seed(0);
    CHECK(r.rand_int() == 0 && r.rand_int() == 0, "a zero seed must stay zero");

    // One shape on flat ground. Draws: r1 = 16807, r2 = 282475249, r3 = 1622650073 (position), r4 = 984943658 (rotation z), r5 = 1144108930 (y), r6 = 470211272
    // (x), r7 = 101027544 (scale, one draw with FixShapeAspect).
    {
        std::int64_t d[8];
        d[0] = 1;
        for (int i = 1; i < 8; ++i) d[i] = park_miller(d[i - 1]);
        ReplicatorSettings s = basic(1, 1);
        const std::vector<ReplicatedShape> made = create_replicated_shapes(s, flat_ground);
        CHECK(made.size() == 1, "one shape expected, got %zu", made.size());
        if (made.size() == 1) {
            const double angle = unit(d[3]) * 2.0 * 3.14159265358979, x = unit(d[1]) * 100.0 * std::cos(angle), y = unit(d[2]) * 100.0 * std::sin(angle);
            const double yaw = unit(d[4]) * 180.0 * 3.14159265358979 / 180.0;
            const ReplicatedShape &m = made[0];
            CHECK(std::fabs(m.transform[0][3] - x) < 2e-4, "x %.6f, expected %.6f", m.transform[0][3], x);
            CHECK(std::fabs(m.transform[1][3] - y) < 2e-4, "y %.6f, expected %.6f", m.transform[1][3], y);
            CHECK(std::fabs(m.transform[2][3]) < 1e-6, "z %.6f, expected 0 (OffsetZ 0)", m.transform[2][3]);
            CHECK(std::fabs(m.transform[0][0] - std::cos(yaw)) < 1e-5 && std::fabs(m.transform[0][1] + std::sin(yaw)) < 1e-5 &&
                  std::fabs(m.transform[1][0] - std::sin(yaw)) < 1e-5 && std::fabs(m.transform[1][1] - std::cos(yaw)) < 1e-5,
                  "yaw rows (%.5f %.5f / %.5f %.5f) for %.5f rad", m.transform[0][0], m.transform[0][1], m.transform[1][0], m.transform[1][1], yaw);
            CHECK(std::fabs(m.transform[2][2] - 1.0f) < 1e-6 && m.transform[0][2] == 0.0f && m.transform[2][0] == 0.0f, "z axis unchanged by a yaw");
            const double scale = 1.0 + unit(d[7]);
            CHECK(std::fabs(m.scale[0] - scale) < 1e-6 && m.scale[1] == m.scale[0] && m.scale[2] == m.scale[0], "scale %.6f, expected %.6f", m.scale[0], scale);
        }
    }
    // The angle of the radius draw: with the second shape the draws continue after the first shape's seven (3 + 3 + 1).
    {
        std::int64_t d[16];
        d[0] = 1;
        for (int i = 1; i < 16; ++i) d[i] = park_miller(d[i - 1]);
        const std::vector<ReplicatedShape> made = create_replicated_shapes(basic(1, 2), flat_ground);
        CHECK(made.size() == 2, "two shapes expected");
        if (made.size() == 2) {
            const double angle = unit(d[10]) * 2.0 * 3.14159265358979, x = unit(d[8]) * 100.0 * std::cos(angle);
            CHECK(std::fabs(made[1].transform[0][3] - x) < 2e-4, "second shape x %.6f, expected %.6f (draws 8..10)", made[1].transform[0][3], x);
        }
    }
    // A refused attempt keeps only its three draws: the ground refuses the first cast; the second attempt of the same shape takes draws 4..6.
    {
        std::int64_t d[16];
        d[0] = 1;
        for (int i = 1; i < 16; ++i) d[i] = park_miller(d[i - 1]);
        int calls = 0;
        ReplicatorSettings s = basic(1, 1);
        s.shape_retries = 2;
        const auto refuse_first = [&](const float start[3], const float end[3], std::uint32_t mask, ReplicatorRayHit &hit) {
            if (++calls == 1) return false;
            return flat_ground(start, end, mask, hit);
        };
        const std::vector<ReplicatedShape> made = create_replicated_shapes(s, refuse_first);
        CHECK(made.size() == 1 && calls == 2, "retry: %zu shapes after %d casts", made.size(), calls);
        if (made.size() == 1) {
            const double angle = unit(d[6]) * 2.0 * 3.14159265358979, x = unit(d[4]) * 100.0 * std::cos(angle);
            CHECK(std::fabs(made[0].transform[0][3] - x) < 2e-4, "retried x %.6f, expected %.6f (draws 4..6)", made[0].transform[0][3], x);
        }
        // With one attempt only the shape is dropped, and its three draws are all it uses: the next shape starts at draw 4.
        s.shape_retries = 1; s.shape_count = 2;
        calls = 0;
        const std::vector<ReplicatedShape> two = create_replicated_shapes(s, refuse_first);
        CHECK(two.size() == 1, "one of two shapes expected, got %zu", two.size());
        if (two.size() == 1) {
            const double angle = unit(d[6]) * 2.0 * 3.14159265358979, x = unit(d[4]) * 100.0 * std::cos(angle);
            CHECK(std::fabs(two[0].transform[0][3] - x) < 2e-4, "after a dropped shape x %.6f, expected %.6f (no rotation or scale draws consumed)", two[0].transform[0][3], x);
        }
    }
    // The slope limit is sin((90 - slope) degrees): slope 45 accepts a normal z of 0.7072 and refuses 0.7070.
    {
        for (const float nz : {0.7072f, 0.7070f, 0.70710677f}) {
            const auto tilted = [&](const float start[3], const float end[3], std::uint32_t mask, ReplicatorRayHit &hit) {
                flat_ground(start, end, mask, hit);
                hit.normal[2] = nz;
                return true;
            };
            const bool placed = !create_replicated_shapes(basic(1, 1), tilted).empty();
            // 0.70710677f is the float limit itself (sin of the float angle 45 pi / 180): equal is accepted, FCOMP then TEST AH,0x41 at 0x4d20f8 leaves the loop on C3.
            CHECK(placed == (nz >= 0.70710677f), "normal z %.8f placed %d", nz, placed ? 1 : 0);
        }
    }
    // Refusals by type: a hit on water with AllowOnWater off, or an interior, or a static, drops the shape; with the flag on it is kept.
    {
        const struct { std::uint32_t type; bool ReplicatorSettings::*flag; } cases[] = {
            {replicator_hit_water, &ReplicatorSettings::allow_water}, {replicator_hit_interior, &ReplicatorSettings::allow_interiors},
            {replicator_hit_static_shape, &ReplicatorSettings::allow_statics}};
        for (const auto &c : cases) {
            const auto typed = [&](const float start[3], const float end[3], std::uint32_t mask, ReplicatorRayHit &hit) {
                flat_ground(start, end, mask, hit);
                hit.type_mask = c.type;
                return true;
            };
            ReplicatorSettings s = basic(1, 1);
            CHECK(create_replicated_shapes(s, typed).empty(), "type %x must be refused", c.type);
            s.*(c.flag) = true;
            s.allow_water_surface = true;
            CHECK(create_replicated_shapes(s, typed).size() == 1, "type %x must be kept with its flag", c.type);
        }
        // Water allowed but not its surface: the cast is repeated without water (mask 0xd) and takes that hit.
        ReplicatorSettings s = basic(1, 1);
        s.allow_water = true;
        std::uint32_t second_mask = 0;
        const auto water_then_ground = [&](const float start[3], const float end[3], std::uint32_t mask, ReplicatorRayHit &hit) {
            flat_ground(start, end, replicator_hit_terrain, hit);
            if (mask & replicator_hit_water) { hit.type_mask = replicator_hit_water; hit.point[2] = 5.0f; return true; }
            second_mask = mask;
            return true;
        };
        const auto made = create_replicated_shapes(s, water_then_ground);
        CHECK(made.size() == 1 && second_mask == replicator_mask_without_water && made[0].transform[2][3] == 0.0f, "water surface off: mask %x, z %.3f", second_mask, made.empty() ? -1.0f : made[0].transform[2][3]);
    }
    // OffsetZ is added to the hit height; "all alloweds off" and HideReplications place nothing.
    {
        ReplicatorSettings s = basic(1, 1);
        s.offset_z = -3;
        const auto made = create_replicated_shapes(s, flat_ground);
        CHECK(made.size() == 1 && made[0].transform[2][3] == -3.0f, "OffsetZ -3 gives z %.3f", made.empty() ? 0.0f : made[0].transform[2][3]);
        s.hide_replications = true;
        CHECK(create_replicated_shapes(s, flat_ground).empty(), "HideReplications");
        s = basic(1, 1);
        s.allow_terrain = false;
        CHECK(create_replicated_shapes(s, flat_ground).empty(), "all alloweds off");
    }
    // The terrain: 256 x 256 heights of 1/32 m, squares of 8 m from -1024. Heights in words: a square (3, 5) whose corners are 0, 32, 64, 96 words
    // (0, 1, 2, 5 m): h00 = 0, h10 = 1, h01 = 2, h11 = 5 (not planar, so the two triangles differ). Square (3, 5): (3 ^ ~5) & 1 = 1 (x and y are both odd), so it splits along (x, y) - (x + 1, y + 1).
    // Hand: for u >= v the triangle h00, h10, h11 gives z = 0 + 1 u + 4 v (dz/du = h10 - h00, dz/dv = h11 - h10); at u = 0.75, v = 0.25 z = 1.75 m.
    // For u < v the triangle h00, h01, h11: dz/du = h11 - h01 = 3, dz/dv = h01 - h00 = 2: at u = 0.25, v = 0.75 z = 0.75 + 1.5 = 2.25 m.
    {
        std::vector<std::uint16_t> heights(65536, 0);
        const auto set = [&](int x, int y, int m) { heights[x + y * 256] = static_cast<std::uint16_t>(m * 32); };
        set(3, 5, 0); set(4, 5, 1); set(3, 6, 2); set(4, 6, 5);
        std::vector<std::uint8_t> empty(65536, 0);
        TerrainSurface surface;
        surface.heights = heights.data();
        surface.empty_squares = empty.data();
        float z = 0, n[3];
        const float ox = -1024.0f + 3 * 8.0f, oy = -1024.0f + 5 * 8.0f;
        CHECK(surface.at(ox + 0.75f * 8.0f, oy + 0.25f * 8.0f, z, n) && std::fabs(z - 1.75f) < 1e-5f, "u > v triangle: z %.5f, expected 1.75", z);
        // normal = (-dz/du / 8, -dz/dv / 8, 1) normalised = (-1/8, -4/8, 1) / sqrt(1 + 1/64 + 16/64)
        const double len = std::sqrt(1.0 + 17.0 / 64.0);
        CHECK(std::fabs(n[0] + 0.125 / len) < 1e-5 && std::fabs(n[1] + 0.5 / len) < 1e-5 && std::fabs(n[2] - 1.0 / len) < 1e-5, "normal (%.5f %.5f %.5f)", n[0], n[1], n[2]);
        CHECK(surface.at(ox + 0.25f * 8.0f, oy + 0.75f * 8.0f, z, n) && std::fabs(z - 2.25f) < 1e-5f, "u < v triangle: z %.5f, expected 2.25", z);
        // Square (4, 5): (4 ^ ~5) & 1 = 0 splits along (x + 1, y) - (x, y + 1). Corners 1 (4,5), 0 (5,5), 5 (4,6), 0 (5,6) m by the set below.
        set(5, 5, 0); set(5, 6, 0);  // (4, 6) is 5 m now: h01 = 5
        const float px = -1024.0f + 4 * 8.0f, py = -1024.0f + 5 * 8.0f;
        // u + v < 1 uses h00 = 1, h10 = 0, h01 = 5: z = 1 - u + 4 v; at (0.25, 0.25) 1.75. u + v >= 1 uses h11 = 0, h01 = 5, h10 = 0:
        // z = 0 + (h11 - h01)(u - 1) + (h11 - h10)(v - 1) = -5 (u - 1); at (0.75, 0.75) z = 1.25.
        CHECK(surface.at(px + 0.25f * 8.0f, py + 0.25f * 8.0f, z, n) && std::fabs(z - 1.75f) < 1e-5f, "anti-diagonal lower triangle z %.5f, expected 1.75", z);
        CHECK(surface.at(px + 0.75f * 8.0f, py + 0.75f * 8.0f, z, n) && std::fabs(z - 1.25f) < 1e-5f, "anti-diagonal upper triangle z %.5f, expected 1.25", z);
        // An empty square gives no hit; the outside of the block gives none either.
        empty[4 + 5 * 256] = 1;
        CHECK(!surface.at(px + 4.0f, py + 4.0f, z, n), "empty square must give no hit");
        CHECK(!surface.at(-1024.5f, 0.0f, z, n) && !surface.at(0.0f, 1024.5f, z, n), "outside the block must give no hit");
    }

    // A water block from (10, 20, 100) of size (30, 40, 5): its surface is z = 100 + 5 = 105 (object-space z = 1, 0x612110). A vertical segment at (15, 30) from z = 2000 to -2000 crosses it
    // at t = (2000 - 105) / 4000 = 0.47375; from 200 to 50 at t = (200 - 105) / 150 = 0.633333; one wholly below the plane (100 to 50) or wholly above (200 to 150) has no hit;
    // one outside the rectangle (x = 41) has none.
    {
        WaterBlockSurface water;
        water.position[0] = 10; water.position[1] = 20; water.position[2] = 100;
        water.scale[0] = 30; water.scale[1] = 40; water.scale[2] = 5;
        double t = 0;
        float z = 0;
        const float a[3] = {15, 30, 2000}, b[3] = {15, 30, -2000};
        CHECK(water.cross(a, b, t, z) && std::fabs(t - 0.47375) < 1e-9 && z == 105.0f, "water crossing t %.6f z %.3f", t, z);
        const float c[3] = {15, 30, 200}, d[3] = {15, 30, 50};
        CHECK(water.cross(c, d, t, z) && std::fabs(t - 95.0 / 150.0) < 1e-9, "second crossing t %.6f", t);
        const float e[3] = {15, 30, 100}, f[3] = {15, 30, 50}, g[3] = {15, 30, 200}, h[3] = {15, 30, 150}, k[3] = {41, 30, 2000}, l[3] = {41, 30, -2000};
        CHECK(!water.cross(e, f, t, z), "a segment wholly below the surface must miss");
        CHECK(!water.cross(g, h, t, z), "a segment wholly above the surface must miss");
        CHECK(!water.cross(k, l, t, z), "a segment outside the block's rectangle must miss");
    }

    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("shape_replicator_test: ok\n");
    return 0;
}
