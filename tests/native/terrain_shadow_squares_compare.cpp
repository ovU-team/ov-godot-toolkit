// Compares the squares that the static casters mark (sgMarkStaticShadow 0x65ac20 and getShadowedSquares 0x65a7c0) with the
// lexels where an original .lm terrain page is darker than our sun-only relight.
//
// Protects: that the marked squares are a superset of the object shadows in the cache (necessary condition), and prints how
//           much of the page they touch.
// Truth:    the page bytes of the ovNow cache (decoded by tools/lighting/dump_terrain_reference.py), our sun-only page
//           (OV_DUMP of terrain_relight_compare), the mission's casters (tools/lighting/dump_shadow_casters.py through
//           export_caster_matrices.py) and the sun of the mission's ClientEditSun block.
//
// Usage: terrain_shadow_squares_compare TER CASTERS.txt OURS.bgr REF.bgr AZ EL SQUARE [OUT_MAP.bin]
#include "native_core/terrain_relight.hpp"
#include "native_core/terrain_shadow_squares.hpp"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <sstream>
#include <string>
#include <vector>

using namespace native_core;

static std::vector<std::uint8_t> slurp(const char *path) {
    std::ifstream f(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(f), {}};
}

int main(int argc, char **argv) {
    if (argc < 8) { std::fprintf(stderr, "usage: see source\n"); return 2; }
    const auto ter = slurp(argv[1]);
    const auto ours = slurp(argv[3]), ref = slurp(argv[4]);
    if (ter.size() < 1 + 131072 || ours.size() != 512 * 512 * 3 || ref.size() != ours.size()) { std::fprintf(stderr, "bad input sizes\n"); return 2; }
    std::vector<std::uint16_t> heights(65536);
    for (int i = 0; i < 65536; ++i) heights[i] = static_cast<std::uint16_t>(ter[1 + i * 2] | (ter[2 + i * 2] << 8));
    TerrainSun sun{std::atof(argv[5]), std::atof(argv[6]), {}, {}};
    const int square = std::atoi(argv[7]);
    float light[3];
    terrain_light_vector(sun, light);

    TerrainHeightBounds bounds;
    bounds.build(heights.data());
    std::vector<std::uint8_t> marked(shadow_square_bitmap_bytes, 0);
    std::ifstream casters(argv[2]);
    std::string line;
    long total = 0, with_faces = 0, marking = 0;
    const float origin = -128.0f * static_cast<float>(square);
    const auto t0 = std::chrono::steady_clock::now();
    while (std::getline(casters, line)) {
        std::istringstream in(line);
        float v[21];
        int n = 0;
        while (n < 21 && in >> v[n]) ++n;
        if (n != 21) continue;
        ++total;
        StaticShadowCaster c;
        for (int r = 0; r < 3; ++r) for (int k = 0; k < 4; ++k) c.transform[r][k] = v[r * 4 + k];
        for (int k = 0; k < 3; ++k) { c.scale[k] = v[12 + k]; c.box_minimum[k] = v[15 + k]; c.box_maximum[k] = v[18 + k]; }
        std::vector<ShadowPlane> planes;
        if (!static_shadow_planes(c, light, planes)) continue;
        ++with_faces;
        marking += mark_shadowed_squares(bounds, origin, origin, square, planes, marked.data());
    }
    const double seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    long squares = 0;
    for (auto b : marked) for (int k = 0; k < 8; ++k) squares += (b >> k) & 1;
    long darker = 0, darker_marked = 0, equal = 0, equal_marked = 0;
    for (int row = 0; row < 512; ++row) for (int col = 0; col < 512; ++col) {
        const std::uint8_t *a = &ours[(row * 512 + col) * 3], *b = &ref[(row * 512 + col) * 3];
        const int sq = (row >> 1) * 256 + (col >> 1);
        const bool is_marked = (marked[sq >> 3] >> (sq & 7)) & 1;
        const bool same = a[0] == b[0] && a[1] == b[1] && a[2] == b[2];
        if (same) { ++equal; equal_marked += is_marked; }
        else if (a[0] >= b[0] && a[1] >= b[1] && a[2] >= b[2]) { ++darker; darker_marked += is_marked; }
    }
    std::printf("casters %ld, with a sun-facing face %ld, marking at least one square %ld; time %.3f s\n", total, with_faces, marking, seconds);
    std::printf("marked squares %ld of 65536 (%.2f%%)\n", squares, 100.0 * squares / 65536.0);
    std::printf("cache-darker lexels %ld, in a marked square %ld = %.2f%%\n", darker, darker_marked, 100.0 * darker_marked / (darker ? darker : 1));
    std::printf("equal lexels %ld, in a marked square %ld = %.2f%%\n", equal, equal_marked, 100.0 * equal_marked / (equal ? equal : 1));
    if (argc > 8) std::ofstream(argv[8], std::ios::binary).write(reinterpret_cast<const char *>(marked.data()), static_cast<std::streamsize>(marked.size()));
    return 0;
}
