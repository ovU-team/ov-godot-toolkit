// Compares terrain_relight against an original .lm terrain page.
//
// Protects: the sun-only terrain relight reproduces the original cache page; prints the measured parity.
// Truth: the page bytes of the ovNow cache (decoded by tools/lighting/dump_terrain_reference.py), the mission's
//        ClientEditSun values and the .ter heights; sun pass per Windows 0x657c80, pack 0x657a00 / 0x657ab0.
//
// Usage: terrain_relight_compare TER REF.bgr AZ EL COLOR(3) AMBIENT(3) SQUARE [ORIENT 0..7] [MASK.bin]
//   ORIENT bit0 flips columns, bit1 flips rows, bit2 transposes the reference to our orientation.
//   MASK.bin: 512*512 bytes, 1 = lexel near a placed object, 2 = near a static light (optional).
// Environment: OV_LEVEL = $pref::sceneLighting::terrainGenerateLevel (default 1), OV_EMPTY = 65536-byte empty-square
//   mask from dump_terrain_reference.py, OV_DUMP = file that receives our page.
#include "native_core/terrain_relight.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <map>
#include <string>
#include <vector>

using namespace native_core;

static std::vector<std::uint8_t> slurp(const char *path) {
    std::ifstream f(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(f), {}};
}

int main(int argc, char **argv) {
    if (argc < 12) { std::fprintf(stderr, "usage: see source\n"); return 2; }
    const auto ter = slurp(argv[1]);
    auto ref = slurp(argv[2]);
    if (ter.size() < 1 + 131072 || ref.size() != 512 * 512 * 3) { std::fprintf(stderr, "bad input sizes\n"); return 2; }
    std::vector<std::uint16_t> heights(65536);
    for (int i = 0; i < 65536; ++i) heights[i] = static_cast<std::uint16_t>(ter[1 + i * 2] | (ter[2 + i * 2] << 8));
    TerrainRelightInput in;
    in.heights = heights.data();
    in.sun.azimuth_degrees = std::atof(argv[3]);
    in.sun.elevation_degrees = std::atof(argv[4]);
    for (int c = 0; c < 3; ++c) { in.sun.color[c] = static_cast<float>(std::atof(argv[5 + c])); in.sun.ambient[c] = static_cast<float>(std::atof(argv[8 + c])); }
    in.square_size = std::atof(argv[11]);
    if (const char *level = std::getenv("OV_LEVEL")) in.generate_level = static_cast<unsigned>(std::atoi(level));
    std::vector<std::uint8_t> empty;
    if (const char *path = std::getenv("OV_EMPTY")) { empty = slurp(path); if (empty.size() == 65536) in.empty_squares = empty.data(); }
    if (const char *level = std::getenv("OV_LEVEL")) in.generate_level = static_cast<unsigned>(std::atoi(level));
    const int orient = argc > 12 ? std::atoi(argv[12]) : 0;
    std::vector<std::uint8_t> mask(512 * 512, 0);
    if (argc > 13) mask = slurp(argv[13]);

    std::vector<std::uint8_t> page(512 * 512 * 3), shadowed(512 * 512);
    const auto t0 = std::chrono::steady_clock::now();
    relight_terrain_page(in, page.data(), shadowed.data());
    const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();

    if (const char *dump = std::getenv("OV_DUMP")) std::ofstream(dump, std::ios::binary).write(reinterpret_cast<const char *>(page.data()), static_cast<std::streamsize>(page.size()));
    long histogram[32] = {}, exact = 0, max_delta = 0;
    long mism[4] = {}, total_lexel_mismatch = 0;  // self-shadow, object, point, other (per lexel)
    for (int row = 0; row < 512; ++row) for (int col = 0; col < 512; ++col) {
        int r = row, c = col;
        if (orient & 4) std::swap(r, c);
        if (orient & 1) c = 511 - c;
        if (orient & 2) r = 511 - r;
        bool bad = false;
        for (int k = 0; k < 3; ++k) {
            const int d = std::abs(int(page[(row * 512 + col) * 3 + k]) - int(ref[(r * 512 + c) * 3 + k]));
            ++histogram[d]; exact += d == 0; if (d > max_delta) max_delta = d; bad |= d != 0;
        }
        if (!bad) continue;
        ++total_lexel_mismatch;
        bool near_shadow = false;
        for (int dr = -2; dr <= 2 && !near_shadow; ++dr) for (int dc = -2; dc <= 2; ++dc) {
            const int rr = row + dr, cc = col + dc;
            if (rr >= 0 && rr < 512 && cc >= 0 && cc < 512 && shadowed[rr * 512 + cc]) { near_shadow = true; break; }
        }
        const std::uint8_t m = mask[row * 512 + col];
        ++mism[m == 2 ? 2 : m == 1 ? 1 : near_shadow ? 0 : 3];
    }
    // The two commonest reference triples are the flat lit and flat shadow fixtures (HubDay 10,12,14 / 6,5,5; Volcano 15,15,16 / 5,5,5).
    std::map<int, long> seen, agree;
    for (int row = 0; row < 512; ++row) for (int col = 0; col < 512; ++col) {
        int r = row, c = col;
        if (orient & 4) std::swap(r, c);
        if (orient & 1) c = 511 - c;
        if (orient & 2) r = 511 - r;
        const std::uint8_t *q = &ref[(r * 512 + c) * 3], *o = &page[(row * 512 + col) * 3];
        const int key = q[0] << 16 | q[1] << 8 | q[2];
        ++seen[key]; agree[key] += (o[0] == q[0] && o[1] == q[1] && o[2] == q[2]);
    }
    std::vector<std::pair<long, int>> top;
    for (auto &[k, n] : seen) top.push_back({n, k});
    std::sort(top.rbegin(), top.rend());
    for (std::size_t i = 0; i < 2 && i < top.size(); ++i) {
        const int k = top[i].second;
        std::printf("reference value (B,G,R) = (%d,%d,%d): %ld lexels, ours equal on %ld\n", k >> 16, (k >> 8) & 255, k & 255, top[i].first, agree[k]);
    }
    const double values = 512.0 * 512.0 * 3.0;
    std::printf("orient %d  time %.3f s  exact %.6f of %.0f values  max|d| %ld\n", orient, seconds, exact / values, values, max_delta);
    std::printf("|d| histogram:");
    for (int d = 0; d < 32; ++d) if (histogram[d]) std::printf(" %d:%ld", d, histogram[d]);
    std::printf("\nmismatching lexels %ld of 262144: point-lit %ld, object-shadow squares %ld, within 2 lexels of self-shadow %ld, other %ld\n",
                total_lexel_mismatch, mism[2], mism[1], mism[0], mism[3]);
    return 0;
}