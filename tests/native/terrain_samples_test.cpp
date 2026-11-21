// Protects: the Godot-free terrain grid sampler: corner heights, bilinear
//   interpolation on the split-45 diagonal, empty squares having no floor, and
//   the canvas-to-grid flags the Godot wrapper relies on.
// Truth: hand-derived from the source triangle rules (TerrainBlock height on a
//   square: bl + fx*(br-bl) + fy*(tr-br) when fx > fy, else
//   bl + fx*(tr-tl) + fy*(tl-bl)) on a 4x4 patch, each value worked in place.
#include "native_core/terrain_samples.hpp"

#include <cmath>
#include <cstdio>
#include <cstring>

using namespace native_core;

namespace {
int failures = 0;
void expect(bool condition, const char *label) {
    if (!condition) { ++failures; std::fprintf(stderr, "FAILED %s\n", label); }
}
bool near(double a, double b) { return std::fabs(a - b) < 1e-9; }
}

int main() {
    // Rows y = 0..3, columns x = 0..3; spacing 1, origin 0, so world z = -y.
    const std::vector<float> heights = {
        0, 0, 0, 0,
        0, 2, 6, 0,
        0, 4, 10, 0,
        0, 0, 0, 0};
    // Square (1,1) is split45 (even parity) with bl=2 br=6 tl=4 tr=10. Square (0,0) is empty.
    std::vector<uint8_t> flags(9);
    for (int y = 0; y < 3; ++y) for (int x = 0; x < 3; ++x) flags[y * 3 + x] = ((x ^ y) & 1) == 0 ? TERRAIN_SPLIT45 : 0;
    flags[0] |= TERRAIN_EMPTY;

    TerrainSamples samples;
    expect(samples.height_at(1, -1) != samples.height_at(1, -1), "unbound has no floor");
    expect(samples.missing_floor_error(1, -1) == "terrain_frame_unbound", "unbound error");
    expect(samples.bind(heights, 4, 4, 0, 0, 1, flags, false), "bind");
    expect(!samples.bind(heights, 4, 4, 0, 0, 1, flags, false), "second bind refused");

    expect(near(samples.height_at(1, -1), 2), "corner (1,1) = 2");
    expect(near(samples.height_at(2, -1), 6), "corner (2,1) = 6");
    expect(near(samples.height_at(1, -2), 4), "corner (1,2) = 4");
    // fx=fy=0.5: not fx>fy, so 2 + 0.5*(10-4) + 0.5*(4-2) = 6.
    expect(near(samples.height_at(1.5, -1.5), 6), "diagonal midpoint = 6");
    // fx=0.5, fy=0.25: fx>fy, so 2 + 0.5*(6-2) + 0.25*(10-6) = 5.
    expect(near(samples.height_at(1.5, -1.25), 5), "upper triangle point = 5");

    expect(std::isnan(samples.height_at(0.5, -0.5)), "empty square has no floor");
    expect(samples.missing_floor_error(0.5, -0.5) == "terrain_no_floor", "empty square error");
    expect(std::isnan(samples.height_at(3.5, -1.5)), "outside has no floor");
    expect(samples.missing_floor_error(3.5, -1.5) == "terrain_footprint_exceeded", "outside error");

    // Canvas 4x4 of float32, source 3x3 taken from (1,1) with row_step 1; heights 2 6 0 / 4 10 0 / 0 0 0.
    unsigned char bytes[64];
    std::memcpy(bytes, heights.data(), 64);
    const TerrainGrid grid = prepare_terrain_grid(bytes, 64, 4, 4, 3, 3, 1, 1, 1, true, {{0.0, 1.0}});
    expect(grid.ok, "prepare ok");
    expect(grid.heights.size() == 9 && grid.heights[0] == 2 && grid.heights[1] == 6 && grid.heights[3] == 4 && grid.heights[4] == 10, "prepare heights");
    expect(near(grid.minimum, 0) && near(grid.maximum, 10), "prepare range");
    // 2x2 squares: parity flags 1 0 / 0 1, plus EMPTY on square (0,1) -> flags[2] = 0|2.
    expect(grid.flags.size() == 4 && grid.flags[0] == 1 && grid.flags[1] == 0 && grid.flags[2] == 2 && grid.flags[3] == 1, "prepare flags");
    expect(prepare_terrain_grid(bytes, 60, 4, 4, 3, 3, 1, 1, 1, true, {}).error == "terrain_heightfield_size_mismatch", "size mismatch");
    expect(prepare_terrain_grid(bytes, 64, 4, 4, 3, 3, 1, 1, 1, true, {{2.0, 0.0}}).error == "terrain_empty_squares_invalid", "empty out of range");

    if (failures == 0) std::puts("terrain_samples_test passed");
    return failures == 0 ? 0 : 1;
}
