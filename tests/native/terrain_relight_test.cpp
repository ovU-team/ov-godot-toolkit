// Terrain sun relight, synthetic terrains with hand-derived answers (UNB-207).
//
// Protects: the 5-bit lexel value (ambient + colour * N.L, g=1 averaging, clamp, trunc(x*31+0.5)), the cache
//           byte order B,G,R, the horizon sweep's self-shadow (shadowed lexels hold the ambient only), and that the
//           streamed lines and the page writer carry the same values.
// Truth:    original formula and packing (Windows 0x657ab0 sgProcessLightMap, 0x657a00 pack; Mac 0x2cbfb0), and the
//           ovNow cache fixtures: Volcano_Island flat lit (B,G,R) = (15,15,16), shadow (5,5,5); HubDay flat lit
//           (10,12,14), shadow (6,5,5). Values below are derived by hand from the missions' ClientEditSun blocks:
//           Volcano az 20 el 40, colour (.54902 .505882 .517647), ambient (.168627 .168627 .164706);
//           The 1000 m wall casts 1000/tan40 = 1.19 km (Volcano) and 1000/tan35 = 1.43 km (HubDay) of shadow.
//           HubDay  az 30 el 35, colour (.505882 .403922 .2),      ambient (.15 .15 .2).
//           Flat lit R = .168627 + .54902 * sin40 = .5215 -> 16 (G .4938 -> 15, B .4975 -> 15).
//           HubDay slope z = -0.25 y: N = (0,.25,1)/1.0308, N.L = .7285 -> R .5185 -> 16, G .4443 -> 14, B .3457 -> 11.
#include "native_core/terrain_relight.hpp"

#include <cstdio>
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

static Page run(const std::vector<std::uint16_t> &heights, TerrainSun sun) {
    Page page;
    TerrainRelightInput in;
    in.heights = heights.data();
    in.sun = sun;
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
    expect_region(run(slope, hubday()), 2 * 40, 2 * 200, 2 * 20, 2 * 230, 11, 14, 16, "HubDay slope facing the sun");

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

    TerrainRelightInput bad;
    CHECK(!relight_terrain_page(bad, nullptr), "null input must fail");
    bad.heights = flat.data();
    bad.generate_level = 9;
    std::vector<std::uint8_t> sink(512 * 512 * 3);
    CHECK(!relight_terrain_page(bad, sink.data()), "level above 3 must fail");

    std::printf(failures ? "terrain_relight_test: %d failure(s)\n" : "terrain_relight_test: ok\n", failures);
    return failures ? 1 : 0;
}
