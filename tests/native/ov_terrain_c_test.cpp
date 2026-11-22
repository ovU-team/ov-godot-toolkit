// Protects: the C interface answers terrain height exactly as the C++ sampler does:
//   values at sample points, empty squares and null pointers reported as failure codes.
// Truth: native_core::TerrainSamples::height_at on the same data (the real consumer's
//   maths, tested by terrain_samples_test.cpp); failure codes are the documented
//   OV_ERR_NO_FLOOR / OV_ERR_ARGUMENT contract in ov_core_c.h.
// Fails when ov_terrain_height_at returns a constant (shown in the report).
#include "native_core/ov_core_c.h"
#include "native_core/terrain_samples.hpp"

#include <cmath>
#include <cstdio>

using namespace native_core;

static int failures = 0;
static void expect(bool ok, const char *label) {
    if (!ok) { ++failures; std::fprintf(stderr, "FAILED %s\n", label); }
}

int main() {
    // 3x3 samples, 2x2 squares; square (0,0) empty, others plain. Spacing 2, origin (1, 0).
    const float heights[9] = {0, 1, 2,  3, 5, 4,  6, 9, 7};
    const unsigned char flags[4] = {TERRAIN_EMPTY, 0, TERRAIN_SPLIT45, 0};

    TerrainSamples ref;
    expect(ref.bind({heights, heights + 9}, 3, 3, 1.0, 0.0, 2.0, {flags, flags + 4}, false), "ref bind");
    ov_terrain *t = ov_terrain_new();
    expect(t != nullptr, "new");
    expect(ov_terrain_bind(t, heights, 3, 3, 1.0, 0.0, 2.0, flags, 0) == OV_OK, "bind");
    expect(ov_terrain_bind(t, heights, 3, 3, 1.0, 0.0, 2.0, flags, 0) == OV_ERR_ARGUMENT, "rebind refused");

    // Points in the three non-empty squares (world z = -row * spacing).
    const double pts[][2] = {{4.5, -0.5}, {2.0 + 3.5, -2.5}, {4.0, -4.0}, {2.9, -3.1}, {6.0, -2.0}, {5.0, -5.0}};
    for (const auto &p : pts) {
        double got = -1.0;
        const double want = ref.height_at(p[0], p[1]);
        const bool in_empty = std::isnan(want);
        const int rc = ov_terrain_height_at(t, p[0], p[1], &got);
        if (in_empty) expect(rc == OV_ERR_NO_FLOOR, "no floor where C++ is NaN");
        else expect(rc == OV_OK && got == want, "height equals TerrainSamples");
    }
    double h = 0.0;
    expect(ov_terrain_height_at(t, 2.0, -1.0, &h) == OV_ERR_NO_FLOOR, "empty square fails");
    expect(ov_terrain_height_at(t, 100.0, 0.0, &h) == OV_ERR_NO_FLOOR, "outside fails");
    expect(ov_terrain_height_at(t, 3.0, -2.0, &h) == OV_OK && h == ref.height_at(3.0, -2.0), "non-empty square value");
    expect(ref.height_at(3.0, -2.0) == 5.0, "hand value: sample (1,1) is 5");
    expect(ov_terrain_height_at(nullptr, 0, 0, &h) == OV_ERR_ARGUMENT, "null terrain");
    expect(ov_terrain_height_at(t, 3.0, -2.0, nullptr) == OV_ERR_ARGUMENT, "null out");
    expect(ov_terrain_bind(nullptr, heights, 3, 3, 0, 0, 1, flags, 0) == OV_ERR_ARGUMENT, "bind null terrain");
    ov_terrain *u = ov_terrain_new();
    expect(ov_terrain_height_at(u, 3.0, -2.0, &h) == OV_ERR_NO_FLOOR, "unbound fails");
    ov_terrain_free(u); ov_terrain_free(t); ov_terrain_free(nullptr);
    if (failures) return 1;
    std::puts("ov_terrain_c_test ok");
    return 0;
}
