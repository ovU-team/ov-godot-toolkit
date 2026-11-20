// Terrain sun relight against the original's cache page and against hand-derived synthetic terrains.
//
// Protects: the sun pass of SceneLighting::TerrainProxy::lightVector (Windows 0x657c80): the 5-bit lexel value
//           (ambient + colour * N.L, sample averaging, clamp, truncate(v * 31 + 0.5) per 0x657a00), the cache
//           byte order B,G,R, the horizon sweep's self-shadow (shadowed lexels hold the ambient only), the
//           empty-square rule of getNormal (0x603980), the diagonal rule of 0x604ed0, the level range 0..4 of
//           0x657c80, and that the streamed lines and the page writer carry the same values.
// Truth:    the original data and addresses, never this code. The ovNow caches decoded by
//           tools/lighting/dump_terrain_reference.py: Volcano_Island flat lit (B,G,R) = (15,15,16), shadow (5,5,5);
//           HubDay flat lit (10,12,14), shadow (6,5,5). Values below are derived by hand from the missions'
//           ClientEditSun blocks:
//           Volcano az 20 el 40, colour (.54902 .505882 .517647), ambient (.168627 .168627 .164706);
//           HubDay  az 30 el 35, colour (.505882 .403922 .2),      ambient (.15 .15 .2).
//           Flat lit R = .168627 + .54902 * sin40 = .5215 -> 16 (G .4938 -> 15, B .4975 -> 15).
//           HubDay slope z = -0.25 y: N = (0,.25,1)/1.0308, N.L = .7285 -> R .5185 -> 16, G .4443 -> 14, B .3457 -> 11.
//           The 1000 m wall casts 1000/tan40 = 1.19 km (Volcano) and 1000/tan35 = 1.43 km (HubDay) of shadow.
#include "native_core/terrain_relight.hpp"

#include <cmath>
#include <cstdio>
#include <utility>
#include <vector>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static TerrainSun volcano() { return {20.0, 40.0, {0.54901999f, 0.50588202f, 0.51764703f}, {0.16862699f, 0.16862699f, 0.16470601f}}; }
static TerrainSun hubday() { return {30.0, 35.0, {0.50588202f, 0.40392199f, 0.2f}, {0.15000001f, 0.15000001f, 0.2f}}; }

struct Page {
    std::vector<std::uint8_t> bgr = std::vector<std::uint8_t>(512 * 512 * 3);
    std::vector<std::uint8_t> shadowed = std::vector<std::uint8_t>(512 * 512);
    const std::uint8_t *at(int row, int col) const { return &bgr[(row * 512 + col) * 3]; }
};

static Page run(const std::vector<std::uint16_t> &heights, TerrainSun sun, unsigned level = 1,
                const std::uint8_t *empty = nullptr) {
    Page page;
    TerrainRelightInput in;
    in.heights = heights.data();
    in.empty_squares = empty;
    in.sun = sun;
    in.generate_level = level;
    CHECK(relight_terrain_page(in, page.bgr.data(), page.shadowed.data()), "relight failed");
    return page;
}

static void expect_region(const Page &page, int row0, int row1, int col0, int col1, int b, int g, int r, const char *what) {
    int bad = 0;
    for (int row = row0; row < row1; ++row) for (int col = col0; col < col1; ++col) {
        const std::uint8_t *p = page.at(row, col);
        bad += !(p[0] == b && p[1] == g && p[2] == r);
    }
    CHECK(bad == 0, "%s: %d lexels differ from (B,G,R) = (%d,%d,%d); first is (%d,%d,%d)", what, bad, b, g, r,
          page.at(row0, col0)[0], page.at(row0, col0)[1], page.at(row0, col0)[2]);
}

int main() {
    const std::vector<std::uint16_t> flat(65536, 1000 * 32);
    expect_region(run(flat, volcano()), 0, 512, 0, 512, 15, 15, 16, "Volcano flat lit");
    expect_region(run(flat, hubday()), 0, 512, 0, 512, 10, 12, 14, "HubDay flat lit");
    for (unsigned level = 0; level <= 4; ++level)
        expect_region(run(flat, hubday(), level), 0, 512, 0, 512, 10, 12, 14, "HubDay flat lit at every generate level");

    // A 1000 m wall across rows 200..204 (y squares) with the sun towards +y: flat ground far behind it
    // (towards -y) is in shadow and holds the ambient alone; the ground in front of it stays lit.
    std::vector<std::uint16_t> wall(65536, 100 * 32);
    for (int y = 200; y < 205; ++y) for (int x = 0; x < 256; ++x) wall[y * 256 + x] = 1100 * 32;
    const Page v = run(wall, volcano()), h = run(wall, hubday());
    expect_region(v, 2 * 70, 2 * 195, 200, 312, 5, 5, 5, "Volcano shadow behind wall");
    expect_region(h, 2 * 70, 2 * 195, 200, 312, 6, 5, 5, "HubDay shadow behind wall");
    expect_region(v, 2 * 215, 2 * 250, 200, 312, 15, 15, 16, "Volcano lit in front of wall");
    expect_region(h, 2 * 215, 2 * 250, 200, 312, 10, 12, 14, "HubDay lit in front of wall");
    CHECK(v.shadowed[2 * 100 * 512 + 256] == 4 && v.shadowed[2 * 230 * 512 + 256] == 0, "shadowed sample counts");

    // Uniform slope facing the sun: z = 20000 - 64 y words (-0.25 m per metre of y), interior rows only.
    std::vector<std::uint16_t> slope(65536);
    for (int y = 0; y < 256; ++y) for (int x = 0; x < 256; ++x) slope[y * 256 + x] = static_cast<std::uint16_t>(20000 - 64 * y);
    const Page sloped = run(slope, hubday());
    expect_region(sloped, 2 * 40, 2 * 170, 2 * 20, 2 * 230, 11, 14, 16, "HubDay slope facing the sun");
    // Heights wrap at 256 squares (0x657c80 masks every coordinate with 0xff): the 530 m step from y = 255 (115 m) back
    // to y = 0 (625 m) lies on the sun side of the lowest ground, so its last squares are shadowed (ambient only).
    expect_region(sloped, 2 * 252, 2 * 255, 2 * 20, 2 * 230, 6, 5, 5, "HubDay slope shadowed by the wrapped step");

    // getNormal (0x603980) writes no normal for a vertex in an empty square (flag bit 1), so the normal slot keeps
    // its previous content (zero here) and the four-corner blend loses that corner. A single raised vertex
    // (100, 100) has a normal tilted away from the others; emptying its square changes the lexels around it and
    // nothing elsewhere.
    std::vector<std::uint16_t> bump(65536, 500 * 32);
    bump[100 + 100 * 256] = 540 * 32;
    {
        std::vector<std::uint8_t> empty(65536, 0);
        empty[100 + 100 * 256] = 1;
        const Page with = run(bump, hubday(), 1, empty.data()), without = run(bump, hubday());
        int near_changed = 0, far_changed = 0;
        for (int row = 0; row < 512; ++row) for (int col = 0; col < 512; ++col) {
            const bool differs = !(with.at(row, col)[0] == without.at(row, col)[0] && with.at(row, col)[1] == without.at(row, col)[1] &&
                                   with.at(row, col)[2] == without.at(row, col)[2]);
            const bool near = row >= 196 && row <= 205 && col >= 196 && col <= 205;
            (near ? near_changed : far_changed) += differs;
        }
        CHECK(near_changed > 0, "an empty square must change the lexels around its vertex");
        CHECK(far_changed == 0, "an empty square must not change lexels elsewhere (%d changed)", far_changed);
    }

    // The diagonal rule of 0x604ed0, flag bit 0 = (x ^ ~y) & 1, read through 0x603980. At generate level 0 a lexel
    // on an even row and column is one sample at a grid vertex, whose normal is that vertex's own (weights 1,0,0,0);
    // the page row of vertex y is 1 + 2 y and the column 2 x for this sun (sweep towards -y, 0x657c80). Raising the
    // vertex (x, y) by 40 m on flat ground (8 m squares) gives, in the square (x, y):
    //   flag set   (x = 100, y = 100): xp <= yp, N = (0, 40, 8) / 40.8,  N.L = .98058 * .70940 + .19612 * .57358 = .8081
    //              R .15 + .50588 * .8081 = .5587 -> 17,  G .4764 -> 15,  B .2 + .2 * .8081 = .3616 -> 11
    //   flag clear (x = 101, y = 100): else branch,   N = (40, 40, 8) / 57.2, N.L = .6992 * 1.1190 + .1398 * .5736 = .8626
    //              R .5864 -> 18,  G .4984 -> 15,  B .3725 -> 12
    // with L = (sin30 cos35, cos30 cos35, sin35) = (.4096, .7094, .5736).
    for (int raised_x : {100, 101}) {
        std::vector<std::uint16_t> peak(65536, 500 * 32);
        peak[raised_x + 100 * 256] = 540 * 32;
        const Page page = run(peak, hubday(), 0);
        const std::uint8_t *p = page.at(1 + 2 * 100, 2 * raised_x);
        const int r = raised_x == 100 ? 17 : 18, g = 15, b = raised_x == 100 ? 11 : 12;
        CHECK(p[2] == r && p[1] == g && p[0] == b, "vertex (%d, 100): got (R,G,B) = (%d,%d,%d), want (%d,%d,%d)", raised_x, p[2], p[1], p[0], r, g, b);
    }

    // The streamed lines and the page writer are the same values, each line delivered once.
    {
        TerrainRelightInput in;
        in.heights = wall.data();
        in.sun = volcano();
        std::vector<int> seen(512, 0);
        std::vector<std::uint8_t> streamed(512 * 512 * 3);
        CHECK(relight_terrain(in, [&](const TerrainLexelLine &line) {
            ++seen[line.index];
            CHECK(line.is_row, "Volcano sweep is along rows");
            for (int i = 0; i < 512 * 3; ++i) streamed[line.index * 512 * 3 + i] = line.bgr[i];
        }), "stream failed");
        bool once = true;
        for (int s : seen) once &= s == 1;
        CHECK(once, "every line delivered exactly once");
        CHECK(streamed == v.bgr, "streamed lines differ from the page");
        CHECK(run(wall, volcano()).bgr == v.bgr, "relight is not deterministic");
    }

    // 0x657c80 clamps the level to 0..4.
    TerrainRelightInput bad;
    CHECK(!relight_terrain_page(bad, nullptr), "null input must fail");
    bad.heights = flat.data();
    bad.generate_level = 5;
    std::vector<std::uint8_t> sink(512 * 512 * 3);
    CHECK(!relight_terrain_page(bad, sink.data()), "level above 4 must fail");
    bad.generate_level = 4;
    CHECK(relight_terrain_page(bad, sink.data()), "level 4 is valid");

    // The packing rule at its boundary (0x657a00: truncate(v * 31 + 0.5)), and the diagnostic raw values. Flat ground and a sun at elevation 30 degrees: N.L = sin 30 = 0.5, so
    // the lit value is ambient + colour * 0.5 in every channel. With ambient 0.1 a colour of 0.4132258 gives 0.3066129 and 0.3066129 * 31 = 9.505, which truncates to 10 after the
    // 0.5 is added; a colour of 0.4125806 gives 0.3062903 and 9.495, which gives 9. A rule of +0.49 or +0.51 would turn one of the two.
    for (const auto &c : {std::pair<float, int>{0.4132258f, 10}, std::pair<float, int>{0.4125806f, 9}}) {
        TerrainRelightInput in;
        in.heights = flat.data();
        in.sun = {0.0, 30.0, {c.first, c.first, c.first}, {0.1f, 0.1f, 0.1f}};
        in.generate_level = 1;
        std::vector<float> raw(512 * 512 * 3, -1.0f);
        if (c.second == 10) in.sun.color[2] = 0.2f;  // blue differs: raw channel 2 must be 0.1 + 0.2 * 0.5 = 0.2 and land in byte 0 of the page as 0.2 * 31 + 0.5 = 6.7 -> 6
        in.raw_values = raw.data();
        Page page;
        CHECK(relight_terrain_page(in, page.bgr.data(), page.shadowed.data()), "relight failed");
        const double expected = 0.1 + static_cast<double>(c.first) * 0.5, blue = c.second == 10 ? 0.2 : expected;
        CHECK(std::fabs(raw[(256 * 512 + 256) * 3] - expected) < 1e-6 && std::fabs(raw[(256 * 512 + 256) * 3 + 2] - blue) < 1e-6, "raw value %.8f / %.8f, expected %.8f / %.8f", raw[(256 * 512 + 256) * 3], raw[(256 * 512 + 256) * 3 + 2], expected, blue);
        const std::uint8_t *p = page.at(256, 256);
        CHECK(p[1] == c.second && p[2] == c.second && p[0] == (c.second == 10 ? 6 : 9), "colour %.7f packs to (%d,%d,%d), expected (%d,%d,%d)", c.first, p[0], p[1], p[2], c.second == 10 ? 6 : 9, c.second, c.second);
    }

    std::printf(failures ? "terrain_relight_test: %d failure(s)\n" : "terrain_relight_test: ok\n", failures);
    return failures ? 1 : 0;
}