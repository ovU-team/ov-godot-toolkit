// Time and peak memory of the two consumers of the terrain relight.
//
// Protects: both outputs (the original-format page, the streamed runtime path) cost the figures recorded in the
//           report; the streamed path holds no page. Its checksum is order-independent, so it differs from the
//           page hash; terrain_relight_test checks that the streamed lines equal the page.
// Truth:    wall-clock of this process (steady_clock, median of REPS runs) and peak resident size from
//           `/usr/bin/time -l` (macOS, 16 KiB page granularity) and the exact peak of live heap bytes the
//           relight itself allocates, counted by the replaced operator new below (the heights are excluded).
//
// Usage: terrain_relight_bench TER AZ EL COLOR(3) AMBIENT(3) SQUARE MODE REPS    MODE: idle | page | stream
#include "native_core/terrain_relight.hpp"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <new>
#include <string>
#include <iterator>
#include <vector>

using namespace native_core;

static std::size_t live_bytes = 0, peak_bytes = 0;
void *operator new(std::size_t n) {
    auto *p = static_cast<std::size_t *>(std::malloc(n + 16));
    if (!p) throw std::bad_alloc();
    *p = n;
    live_bytes += n;
    peak_bytes = std::max(peak_bytes, live_bytes);
    return p + 2;
}
void operator delete(void *q) noexcept {
    if (!q) return;
    auto *p = static_cast<std::size_t *>(q) - 2;
    live_bytes -= *p;
    std::free(p);
}
void operator delete(void *q, std::size_t) noexcept { operator delete(q); }

int main(int argc, char **argv) {
    if (argc < 13) { std::fprintf(stderr, "usage: see source\n"); return 2; }
    std::ifstream f(argv[1], std::ios::binary);
    std::vector<std::uint8_t> ter{std::istreambuf_iterator<char>(f), {}};
    std::vector<std::uint16_t> heights(65536);
    for (int i = 0; i < 65536; ++i) heights[i] = static_cast<std::uint16_t>(ter[1 + i * 2] | (ter[2 + i * 2] << 8));
    ter = {}; ter.shrink_to_fit();
    TerrainRelightInput in;
    in.heights = heights.data();
    in.sun.azimuth_degrees = std::atof(argv[2]);
    in.sun.elevation_degrees = std::atof(argv[3]);
    for (int c = 0; c < 3; ++c) { in.sun.color[c] = float(std::atof(argv[4 + c])); in.sun.ambient[c] = float(std::atof(argv[7 + c])); }
    in.square_size = std::atof(argv[10]);
    const std::string mode = argv[11];
    const int reps = std::atoi(argv[12]);
    std::vector<double> times;
    peak_bytes = live_bytes;
    std::uint64_t checksum = 0;
    for (int rep = 0; mode != "idle" && rep < reps; ++rep) {
        const auto t0 = std::chrono::steady_clock::now();
        std::uint64_t sum = 1469598103934665603ull;
        if (mode == "page") {
            std::vector<std::uint8_t> page(512 * 512 * 3);
            relight_terrain_page(in, page.data());
            for (std::uint8_t b : page) sum = (sum ^ b) * 1099511628211ull;
        } else {
            // Runtime path: lines go straight to the consumer (here a hash; in the game a texture strip).
            // The checksum here is order-independent, so it differs from the page hash by design.
            sum = 0;
            relight_terrain(in, [&](const TerrainLexelLine &line) {
                std::uint64_t h = 1469598103934665603ull;
                for (int i = 0; i < 512 * 3; ++i) h = (h ^ line.bgr[i]) * 1099511628211ull;
                sum += h ^ (line.index * 0x9e3779b97f4a7c15ull);
            });
        }
        times.push_back(std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count());
        checksum = sum;
    }
    std::sort(times.begin(), times.end());
    std::printf("mode %s  peak relight heap %zu bytes  median %.4f s  min %.4f s  checksum %016llx\n", mode.c_str(), peak_bytes - live_bytes, times.empty() ? 0.0 : times[times.size() / 2],
                times.empty() ? 0.0 : times.front(), static_cast<unsigned long long>(checksum));
    return 0;
}
