#include "native_core/terrain_relight.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <vector>

namespace native_core {
namespace {

constexpr int block = 256; // squares per terrain edge; heights wrap
constexpr float no_horizon = -1.0e30f;
constexpr double pi = 3.14159265358979323846;

struct Vec3 {
    float x, y, z;
};

struct Heights {
    const std::uint16_t *words;
    float at(int x, int y) const { return static_cast<float>(words[(x & 255) + ((y & 255) << 8)]) / 32.0f; }
};

/// Normal at a grid vertex from the central height differences of its four neighbours.
Vec3 corner_normal(const Heights &h, int x, int y, float square) {
    const float dx = h.at(x - 1, y) - h.at(x + 1, y);
    const float dy = h.at(x, y - 1) - h.at(x, y + 1);
    const float dz = 2.0f * square;
    const float length = std::sqrt(dx * dx + dy * dy + dz * dz);
    return {dx / length, dy / length, dz / length};
}

float corner_weight(float dx, float dy) { return std::max(0.0f, 1.0f - std::sqrt(dx * dx + dy * dy)); }

} // namespace

bool relight_terrain(const TerrainRelightInput &in, const TerrainLexelSink &sink) {
    if (!in.heights || in.generate_level > 3 || !(in.square_size > 0.0) || !sink) return false;
    const int g = static_cast<int>(in.generate_level);
    const int per_square = 2 << g; // samples per square edge (generate grid edge is 512 << g)
    const int samples = block * per_square;
    const int per_lexel = 1 << g; // samples per lexel edge, N = per_lexel^2
    const float count = static_cast<float>(per_lexel * per_lexel);
    const float square = static_cast<float>(in.square_size);
    const Heights heights{in.heights};

    // Direction towards the sun in source space. The x sign (that is, -azimuth) was chosen against
    // the ovNow Volcano_Island cache; it is not yet read from an address.
    const double azimuth = in.sun.azimuth_degrees * pi / 180.0;
    const double elevation = in.sun.elevation_degrees * pi / 180.0;
    const Vec3 light{static_cast<float>(std::sin(azimuth) * std::cos(elevation)),
                     static_cast<float>(std::cos(azimuth) * std::cos(elevation)),
                     static_cast<float>(std::sin(elevation))};

    // The horizon sweep runs along the light's dominant horizontal axis, away from the sun.
    const bool along_y = std::fabs(light.y) >= std::fabs(light.x);
    const float axis_light = along_y ? light.y : light.x;
    const float cross_light = along_y ? light.x : light.y;
    const bool shadows = std::fabs(axis_light) > 1.0e-6f;
    const bool descending = shadows && axis_light > 0.0f;
    const float shift = shadows ? cross_light / std::fabs(axis_light) : 0.0f;
    const float drop = shadows ? square * light.z / std::fabs(axis_light) / static_cast<float>(per_square) : 0.0f;

    std::vector<float> horizon(samples, no_horizon), next(samples, no_horizon);
    std::vector<float> sum(terrain_page_size * 3, 0.0f);
    std::vector<std::uint8_t> shadowed(terrain_page_size, 0), bgr(terrain_page_size * 3);
    // Corner normals of the two square lines (indexed along the sweep axis) bounding the current samples.
    std::array<std::vector<Vec3>, 2> corners{std::vector<Vec3>(block + 1), std::vector<Vec3>(block + 1)};
    int corner_line = -1;

    for (int step = 0; step < samples; ++step) {
        const int a = descending ? samples - 1 - step : step;
        const int a0 = a / per_square;
        const float fa = static_cast<float>(a % per_square) / static_cast<float>(per_square);
        if (a0 != corner_line) {
            corner_line = a0;
            for (int line = 0; line < 2; ++line)
                for (int q = 0; q <= block; ++q)
                    corners[line][q] = along_y ? corner_normal(heights, q, a0 + line, square)
                                               : corner_normal(heights, a0 + line, q, square);
        }

        for (int p = 0; p < samples; ++p) {
            const int c0 = p / per_square;
            const float fc = static_cast<float>(p % per_square) / static_cast<float>(per_square);
            const int x0 = along_y ? c0 : a0, y0 = along_y ? a0 : c0;
            const float fx = along_y ? fc : fa, fy = along_y ? fa : fc;
            const float z = heights.at(x0, y0) * (1 - fx) * (1 - fy) + heights.at(x0 + 1, y0) * fx * (1 - fy) +
                            heights.at(x0, y0 + 1) * (1 - fx) * fy + heights.at(x0 + 1, y0 + 1) * fx * fy;

            bool lit = true;
            if (shadows) {
                const float q = static_cast<float>(p) + shift;
                const int q0 = static_cast<int>(std::floor(q));
                const float t = q - static_cast<float>(q0);
                const bool has_lo = q0 >= 0 && q0 < samples, has_hi = q0 + 1 >= 0 && q0 + 1 < samples;
                const float lo = has_lo ? horizon[q0] : no_horizon, hi = has_hi ? horizon[q0 + 1] : no_horizon;
                const bool lo_none = lo <= no_horizon / 2, hi_none = hi <= no_horizon / 2;
                const float decayed = (lo_none && hi_none) ? no_horizon
                                      : (lo_none ? hi : (hi_none ? lo : lo * (1 - t) + hi * t)) - drop;
                lit = z >= decayed - 1.0e-4f;
                next[p] = std::max(decayed, z);
            }

            // Sample normal: the four corner normals weighted max(0, 1 - distance), normalised.
            const Vec3 &n00 = corners[0][c0];
            const Vec3 &n10 = along_y ? corners[0][c0 + 1] : corners[1][c0];
            const Vec3 &n01 = along_y ? corners[1][c0] : corners[0][c0 + 1];
            const Vec3 &n11 = corners[1][c0 + 1];
            const float k00 = corner_weight(fx, fy), k10 = corner_weight(1 - fx, fy);
            const float k01 = corner_weight(fx, 1 - fy), k11 = corner_weight(1 - fx, 1 - fy);
            const Vec3 n{n00.x * k00 + n10.x * k10 + n01.x * k01 + n11.x * k11,
                         n00.y * k00 + n10.y * k10 + n01.y * k01 + n11.y * k11,
                         n00.z * k00 + n10.z * k10 + n01.z * k01 + n11.z * k11};
            const float ndl =
                (n.x * light.x + n.y * light.y + n.z * light.z) / std::sqrt(n.x * n.x + n.y * n.y + n.z * n.z);

            const int lexel = p >> g;
            const bool direct = lit && ndl > 0.0f;
            for (int c = 0; c < 3; ++c)
                sum[static_cast<std::size_t>(lexel) * 3 + c] +=
                    in.sun.ambient[c] + (direct ? in.sun.color[c] * ndl : 0.0f);
            if (!lit) ++shadowed[lexel];
        }
        if (shadows) horizon.swap(next);

        if ((a & (per_lexel - 1)) == (descending ? 0 : per_lexel - 1)) {
            for (std::size_t i = 0; i < terrain_page_size; ++i) {
                for (std::size_t c = 0; c < 3; ++c) {
                    const float value = std::clamp(sum[i * 3 + c] / count, 0.0f, 1.0f);
                    bgr[i * 3 + (2 - c)] = static_cast<std::uint8_t>(value * 31.0f + 0.5f); // B, G, R byte order
                }
            }
            sink({along_y, static_cast<std::size_t>(a >> g), bgr.data(), shadowed.data()});
            std::fill(sum.begin(), sum.end(), 0.0f);
            std::fill(shadowed.begin(), shadowed.end(), std::uint8_t{0});
        }
    }
    return true;
}

bool relight_terrain_page(const TerrainRelightInput &in, std::uint8_t *page, std::uint8_t *shadowed_samples) {
    if (!page) return false;
    return relight_terrain(in, [&](const TerrainLexelLine &line) {
        for (std::size_t i = 0; i < terrain_page_size; ++i) {
            const std::size_t row = line.is_row ? line.index : i;
            const std::size_t column = line.is_row ? i : line.index;
            const std::size_t texel = row * terrain_page_size + column;
            for (std::size_t c = 0; c < 3; ++c) page[texel * 3 + c] = line.bgr[i * 3 + c];
            if (shadowed_samples) shadowed_samples[texel] = line.shadowed_samples[i];
        }
    });
}

} // namespace native_core
