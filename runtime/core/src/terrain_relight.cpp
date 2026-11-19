#include "native_core/terrain_relight.hpp"

#include <algorithm>
#include <cmath>
#include <vector>

namespace native_core {
namespace {

constexpr int block = 256;

struct Vec3 {
    float x, y, z;
};

/// 0x5ad2a0 (Point3F::normalize through the vtable slot at 0x7ef1d0): the length is squared in the order
/// (x*x + y*y) + z*z, stored as a float, square-rooted and stored, the reciprocal is stored, and each component
/// is multiplied by it and stored. A zero length leaves (0, 0, 1) behind.
Vec3 normalise(Vec3 v) {
    const float squared = static_cast<float>((static_cast<double>(v.x) * v.x + static_cast<double>(v.y) * v.y) +
                                             static_cast<double>(v.z) * v.z);
    if (squared == 0.0f) return {0.0f, 0.0f, 1.0f};
    const float length = static_cast<float>(std::sqrt(static_cast<double>(squared)));
    const float inverse = static_cast<float>(1.0 / static_cast<double>(length));
    return {static_cast<float>(static_cast<double>(v.x) * inverse), static_cast<float>(static_cast<double>(v.y) * inverse),
            static_cast<float>(static_cast<double>(v.z) * inverse)};
}

struct Heights {
    const std::uint16_t *words;
    const std::uint8_t *empty;
    int square;
    float at(int x, int y) const { return static_cast<float>(words[(x & 255) + ((y & 255) << 8)]) * 0.03125f; }

    /// 0x603980 TerrainBlock::getNormal at a grid vertex (the position handed over is square * index), normalised.
    /// Returns false, leaving `out` untouched, for an empty square (flag bit 1 at 0x603980, entry +6).
    bool vertex_normal(int ix, int iy, Vec3 &out) const {
        const float size = static_cast<float>(square);
        const float inverse = 1.0f / size;
        const float px = size * static_cast<float>(ix), py = size * static_cast<float>(iy);
        float xp = inverse * px, yp = inverse * py;
        const int x = static_cast<int>(std::floor(xp)), y = static_cast<int>(std::floor(yp));
        xp -= static_cast<float>(x);
        yp -= static_cast<float>(y);
        const int mx = x & 255, my = y & 255;
        if (empty && empty[mx + (my << 8)]) return false;
        const float bl = at(mx, my), br = at(mx + 1, my), tl = at(mx, my + 1), tr = at(mx + 1, my + 1);
        float nx, ny;
        if (split45(mx, my)) {
            if (xp <= yp) { nx = tl - tr; ny = bl - tl; }
            else { nx = bl - br; ny = br - tr; }
        } else {
            if (1.0f - xp <= yp) { nx = tl - tr; ny = br - tr; }
            else { nx = bl - br; ny = bl - tl; }
        }
        out = normalise({nx, ny, size});
        return true;
    }

    /// Flag bit 0 of a level-0 grid square: (x ^ ~y) & 1 (0x604ed0, buildGridMap).
    static bool split45(int x, int y) { return ((x ^ ~y) & 1) != 0; }
};

/// The 256 heights of the line that starts at (x0, y0) and advances by (dx, dy) per entry (0x657c80, unrolled loads).
void load_line(const Heights &h, int x0, int y0, int dx, int dy, float *out) {
    for (int k = 0; k < block; ++k) out[k] = h.at(x0 + k * dx, y0 + k * dy);
}

/// The sweep's two bracketing height lines with the slopes between them, per sample step (inverse = 1 / P).
struct Rows {
    float cur[block], next[block];
    float slope_cur[block], slope_next[block], slope_cross[block];

    void slopes(float inverse) {
        for (int k = 0; k < block; ++k) {
            const int k1 = (k + 1) & 255;
            slope_cur[k] = (cur[k1] - cur[k]) * inverse;
            slope_next[k] = (next[k1] - next[k]) * inverse;
            slope_cross[k] = (next[k] - cur[k]) * inverse;
        }
    }
};

/// Sun::unpackUpdate 0x5ffd20, MathUtils::getVectorFromAngles 0x5ac1b0 and Sun::conformLight 0x5ffc30: the direction the
/// light travels (from the sun to the ground), normalised once more by the lightVector entry (0x657c80).
Vec3 sun_light_vector(const TerrainSun &sun) {
    const float pi_f = 3.14159274101257f;
    const float azimuth_in = static_cast<float>(sun.azimuth_degrees), elevation_in = static_cast<float>(sun.elevation_degrees);
    const float azimuth = azimuth_in <= 359.0f ? (0.0f < azimuth_in ? azimuth_in : 0.0f) : 359.0f;
    const float elevation = elevation_in <= 360.0f ? (elevation_in <= -360.0f ? -360.0f : elevation_in) : 360.0f;
    const float yaw = static_cast<float>(static_cast<double>(azimuth) * pi_f / 180.0);
    const float pitch = static_cast<float>(static_cast<double>(elevation) * pi_f / 180.0);
    const float sin_yaw = static_cast<float>(std::sin(static_cast<double>(yaw))), cos_yaw = static_cast<float>(std::cos(static_cast<double>(yaw)));
    const float sin_pitch = static_cast<float>(std::sin(static_cast<double>(pitch))), cos_pitch = static_cast<float>(std::cos(static_cast<double>(pitch)));
    // Pitch matrix (angle -pitch) applied to (0, 1, 0) gives (0, cos p, sin p); the yaw matrix then gives
    // (sin y * cos p, cos y * cos p, sin p). The sun stores the negation.
    const Vec3 stored = normalise({-static_cast<float>(static_cast<double>(sin_yaw) * cos_pitch),
                                   -static_cast<float>(static_cast<double>(cos_yaw) * cos_pitch), -sin_pitch});
    return normalise(stored);
}

} // namespace

bool terrain_light_vector(const TerrainSun &sun, float out[3]) {
    const Vec3 v = sun_light_vector(sun);
    out[0] = v.x;
    out[1] = v.y;
    out[2] = v.z;
    return !(v.x == 0.0f && v.y == 0.0f);
}

bool relight_terrain(const TerrainRelightInput &in, const TerrainLexelSink &sink) {
    if (!in.heights || in.generate_level > 4 || !(in.square_size >= 1.0) || !sink) return false;
    const int g = static_cast<int>(in.generate_level);
    const int per_square = 2 << g;
    const int samples = block * per_square;
    const int per_lexel = 1 << g;
    const int square_int = static_cast<int>(in.square_size);
    const Heights heights{in.heights, in.empty_squares, square_int};

    const Vec3 light = sun_light_vector(in.sun);
    const auto clamp01 = [](float v) { return v <= 1.0f ? (v < 0.0f ? 0.0f : v) : 1.0f; };
    float color[3], ambient[3];
    for (int c = 0; c < 3; ++c) {
        color[c] = clamp01(in.sun.color[c]);
        ambient[c] = clamp01(in.sun.ambient[c]);
    }
    if (light.x == 0.0f && light.y == 0.0f) return true;

    // Sweep axis: the larger of |x| and |y| of the light, y only when strictly larger (0x657c80).
    const bool along_y = std::fabs(light.y) > std::fabs(light.x);
    const float axis_light = along_y ? light.y : light.x;
    const float cross_light = along_y ? light.x : light.y;
    const bool negative = axis_light <= 0.0f;
    const int x_step = along_y ? 1 : 0, y_step = along_y ? 0 : 1;
    const int x_dir = along_y ? 0 : (negative ? -1 : 1), y_dir = along_y ? (negative ? -1 : 1) : 0;
    const int x_start = (!along_y && negative) ? 255 : 0, y_start = (along_y && negative) ? 255 : 0;
    const int x_flip = (!along_y && negative) ? 511 : 0, y_flip = (along_y && negative) ? 511 : 0;
    float drop = negative ? -light.z / axis_light : light.z / axis_light;
    float shift = negative ? -cross_light / axis_light : cross_light / axis_light;
    drop = static_cast<float>(static_cast<double>(drop) * (static_cast<double>(square_int) / static_cast<double>(per_square)));
    int neighbour = -1;
    if (shift < 0.0f) {
        shift = -shift;
        neighbour = 1;
    }
    const float keep = 1.0f - shift;
    const float inverse = 1.0f / static_cast<float>(per_square);
    const int mask = samples - 1;

    const auto next_horizon = [&](const std::vector<float> &prev, int i) {
        return static_cast<float>((static_cast<double>(prev[i]) * keep + static_cast<double>(prev[(i + neighbour) & mask]) * shift) +
                                  static_cast<double>(drop));
    };
    // Terrain height of the sample at cross index cx (inside its square) and sweep index sy.
    // `sweep` and `across` receive the slopes the original keeps in pfStack_35b8 (towards the next row) and fStack_35c0
    // (along the row) for the object-shadow quad of 0x657c80.
    const auto height_at = [&](const Rows &r, bool even, int c, int cx, int sy, bool quirk, float *sweep = nullptr, float *across = nullptr) {
        const int c1 = (c + 1) & 255;
        float z0, slope, toward_next;
        if (even) {
            if (cx < sy) { toward_next = r.slope_cross[c]; z0 = static_cast<float>(static_cast<double>(sy) * toward_next + r.cur[c]); slope = r.slope_next[c]; }
            else { toward_next = r.slope_cross[c1]; z0 = static_cast<float>(static_cast<double>(sy) * toward_next + r.cur[c]); slope = r.slope_cur[c]; }
        } else if (cx < per_square - sy) {
            toward_next = r.slope_cross[c];
            z0 = static_cast<float>(static_cast<double>(sy) * toward_next + r.cur[c]);
            slope = r.slope_cur[c];
        } else {
            toward_next = -r.slope_cross[c1];
            z0 = quirk ? static_cast<float>(r.next[c] - static_cast<double>(r.slope_cross[c1]) * sy)
                       : static_cast<float>(static_cast<double>(per_square - sy) * -static_cast<double>(r.slope_cross[c1]) + r.next[c]);
            slope = r.slope_next[c];
        }
        if (sweep) *sweep = toward_next;
        if (across) *across = slope;
        return static_cast<float>(static_cast<double>(cx) * slope + z0);
    };
    const auto square_even = [&](int row, int c) {
        const int x = x_start + c * x_step + row * x_dir, y = y_start + c * y_step + row * y_dir;
        return ((x ^ y) & 1) == 0;
    };

    std::vector<float> horizon(samples), fresh(samples);
    Rows rows;
    load_line(heights, x_start, y_start, x_step, y_step, rows.cur);
    load_line(heights, x_start + x_dir, y_start + y_dir, x_step, y_step, rows.next);
    rows.slopes(inverse);
    for (int i = 0; i < samples; ++i) {
        const int k = i >> (g + 1);
        horizon[i] = static_cast<float>(static_cast<double>(i & (per_square - 1)) * rows.slope_cur[k] + rows.cur[k]);
    }

    // Warm-up sweep: the original runs one full wrap of horizon-only lines first (s = 1 .. samples - 1), loading
    // its next row one square early (0x657c80, first loop), so shadows wrap around the block.
    for (int s = 1; s < samples; ++s) {
        const int sy = s & (per_square - 1), row = s >> (g + 1);
        if (sy == 0) {
            std::copy(rows.next, rows.next + block, rows.cur);
            load_line(heights, x_start + row * x_dir, y_start + row * y_dir, x_step, y_step, rows.next);
            rows.slopes(inverse);
        }
        for (int i = 0; i < samples; ++i) {
            const int cx = i & (per_square - 1), c = i >> (g + 1);
            const float z = height_at(rows, square_even(row, c), c, cx, sy, true);
            const float h = next_horizon(horizon, i);
            fresh[i] = h < z ? z : h;
        }
        horizon.swap(fresh);
    }

    // Weights of the four corners of a square, indexed [cross][sweep][corner] (0x657c80, table at 0x253).
    std::vector<float> weights(static_cast<std::size_t>(per_square) * per_square * 4);
    {
        const float corner_x[4] = {0.0f, 1.0f, 1.0f, 0.0f}, corner_y[4] = {0.0f, 0.0f, 1.0f, 1.0f};
        std::size_t n = 0;
        for (int a = 0; a < per_square; ++a)
            for (int b = 0; b < per_square; ++b)
                for (int k = 0; k < 4; ++k) {
                    const float dx = static_cast<float>(a) * inverse - corner_x[k], dy = static_cast<float>(b) * inverse - corner_y[k];
                    const float distance = static_cast<float>(std::sqrt(static_cast<double>(static_cast<float>(
                        static_cast<double>(dx) * dx + static_cast<double>(dy) * dy))));
                    weights[n++] = 1.0f - (distance <= 1.0f ? distance : 1.0f);
                }
    }

    load_line(heights, x_start, y_start, x_step, y_step, rows.cur);
    std::vector<Vec3> normals_cur(block), normals_next(block);
    const auto load_normals = [&](int x0, int y0, std::vector<Vec3> &out) {
        for (int k = 0; k < block; ++k) heights.vertex_normal(x0 + k * x_step, y0 + k * y_step, out[k]);
    };
    load_normals(x_start, y_start, normals_cur);

    const TerrainObjectShadow *shadow = in.object_shadow && in.object_shadow->marked_squares && in.object_shadow->volumes ? in.object_shadow : nullptr;
    const float lexel_size = static_cast<float>(static_cast<double>(static_cast<float>(square_int)) * 256.0 * 0.001953125);
    std::vector<float> fraction(terrain_page_size, 1.0f);
    const float scale = 1.0f / (static_cast<float>(per_lexel) * static_cast<float>(per_lexel));
    std::vector<float> sum(terrain_page_size * 3, 0.0f);
    std::vector<std::uint8_t> shadowed(terrain_page_size, 0), bgr(terrain_page_size * 3);

    for (int s = 0; s < samples; ++s) {
        const int sy = s & (per_square - 1), row = s >> (g + 1);
        if (sy == 0) {
            if (row == 0) {
                load_line(heights, x_start + x_dir, y_start + y_dir, x_step, y_step, rows.next);
                load_normals(x_start + x_dir, y_start + y_dir, normals_next);
            } else {
                std::copy(rows.next, rows.next + block, rows.cur);
                normals_cur.swap(normals_next);
                load_line(heights, x_start + (row + 1) * x_dir, y_start + (row + 1) * y_dir, x_step, y_step, rows.next);
                load_normals(x_start + (row + 1) * x_dir, y_start + (row + 1) * y_dir, normals_next);
            }
            rows.slopes(inverse);
        }
        if ((s & (per_lexel - 1)) == 0) std::fill(fraction.begin(), fraction.end(), 1.0f);
        for (int i = 0; i < samples; ++i) {
            const int cx = i & (per_square - 1), c = i >> (g + 1), c1 = (c + 1) & 255;
            float sweep_slope = 0.0f, across_slope = 0.0f;
            const float z = height_at(rows, square_even(row, c), c, cx, sy, false, &sweep_slope, &across_slope);
            const float h = next_horizon(horizon, i);
            const int lexel = i >> g;
            if (shadow && (s & (per_lexel - 1)) == 0 && (i & (per_lexel - 1)) == 0) {
                // 0x657c80: the first sample of a lexel in a square that the casters marked asks the shadow volumes for
                // the lit fraction of the lexel's quad (read only when the sample is lit and faces the sun).
                const int lx = x_step * lexel + x_dir * (s >> g) + x_flip, ly = y_step * lexel + y_dir * (s >> g) + y_flip;
                const unsigned square_index = static_cast<unsigned>((ly >> 1) * 256 + (lx >> 1));
                if ((shadow->marked_squares[square_index >> 3] >> (square_index & 7)) & 1) {
                    const float *w = &weights[((static_cast<std::size_t>(cx + per_lexel / 2) << (g + 1)) + static_cast<std::size_t>(sy + per_lexel / 2)) * 4];
                    const Vec3 &n0 = normals_cur[c], &n1 = normals_cur[c1], &n2 = normals_next[c1], &n3 = normals_next[c];
                    const auto blend = [&](float a, float b, float cc, float d) {
                        return static_cast<float>(((static_cast<double>(w[3]) * d + static_cast<double>(w[2]) * cc) + static_cast<double>(w[1]) * b) + static_cast<double>(w[0]) * a);
                    };
                    const Vec3 n = normalise({blend(n0.x, n1.x, n2.x, n3.x), blend(n0.y, n1.y, n2.y, n3.y), blend(n0.z, n1.z, n2.z, n3.z)});
                    const double centre_facing = -((static_cast<double>(n.z) * light.z + static_cast<double>(n.x) * light.x) + static_cast<double>(n.y) * light.y);
                    if (0.0 < static_cast<float>(centre_facing)) {
                        if (!shadow->allow_lexel_splits) {
                            const float x0 = shadow->origin_x + lexel_size * static_cast<float>(lx), y0 = lexel_size * static_cast<float>(ly) + shadow->origin_y;
                            const float count = static_cast<float>(per_lexel);
                            const float z1 = static_cast<float>(static_cast<double>(count) * sweep_slope + z);
                            const float z2 = static_cast<float>(static_cast<double>(count) * across_slope + z1);
                            const float z3 = static_cast<float>(static_cast<double>(count) * across_slope + z);
                            ShadowPoly quad;
                            quad.vertices = {{x0, y0, z}, {lexel_size + x0, y0, z1}, {lexel_size + x0, y0 + lexel_size, z2}, {x0, y0 + lexel_size, z3}};
                            quad.plane = plane_from_points(quad.vertices[0], quad.vertices[1], quad.vertices[2]);
                            const float area = ShadowVolumeBsp::polygon_area(quad);
                            const float lit_part = shadow->volumes->lit_area(quad);
                            const float ratio = static_cast<float>(static_cast<double>(lit_part) / static_cast<double>(area));
                            fraction[static_cast<std::size_t>(lexel)] = ratio <= 1.0f ? (0.0f < ratio ? ratio : 0.0f) : 1.0f;
                        }
                    } else {
                        fraction[static_cast<std::size_t>(lexel)] = 0.0f;
                    }
                }
            }
            float *accumulator = &sum[static_cast<std::size_t>(lexel) * 3];
            bool lit = !(h > z);
            fresh[i] = lit ? z : h;
            float ndl = 0.0f;
            if (lit) {
                const float *w = &weights[((static_cast<std::size_t>(cx) << (g + 1)) + sy) * 4];
                const Vec3 &n0 = normals_cur[c], &n1 = normals_cur[c1], &n2 = normals_next[c1], &n3 = normals_next[c];
                const auto blend = [&](float a, float b, float cc, float d) {
                    return static_cast<float>(((static_cast<double>(w[3]) * d + static_cast<double>(w[2]) * cc) + static_cast<double>(w[1]) * b) +
                                              static_cast<double>(w[0]) * a);
                };
                const Vec3 n = normalise({blend(n0.x, n1.x, n2.x, n3.x), blend(n0.y, n1.y, n2.y, n3.y), blend(n0.z, n1.z, n2.z, n3.z)});
                ndl = static_cast<float>(-((static_cast<double>(n.z) * light.z + static_cast<double>(n.x) * light.x) +
                                           static_cast<double>(n.y) * light.y));
            }
            if (lit && ndl > 0.0f) {
                for (int k = 0; k < 3; ++k) {
                    const float colour_term = static_cast<float>(static_cast<double>(color[k]) * ndl);
                    const float term = static_cast<float>(static_cast<double>(fraction[static_cast<std::size_t>(lexel)]) * colour_term);
                    const float lit_value = static_cast<float>(static_cast<double>(term) + ambient[k]);
                    accumulator[k] = static_cast<float>(static_cast<double>(lit_value) + accumulator[k]);
                }
            } else {
                for (int k = 0; k < 3; ++k) accumulator[k] = static_cast<float>(static_cast<double>(accumulator[k]) + ambient[k]);
            }
            if (!lit) ++shadowed[lexel];
        }
        horizon.swap(fresh);

        if ((s & (per_lexel - 1)) == per_lexel - 1) {
            for (std::size_t i = 0; i < terrain_page_size; ++i) {
                int q[3];
                for (int k = 0; k < 3; ++k) {
                    float value = clamp01(static_cast<float>(static_cast<double>(sum[i * 3 + k]) * scale));
                    if (in.point_light_map) {
                        // 0x657ab0: the sun value (clamped by 0x47da80 at the end of 0x657c80) plus the point-light map, clamped again, then packed.
                        const int lx = x_step * static_cast<int>(i) + x_dir * (s >> g) + x_flip, ly = y_step * static_cast<int>(i) + y_dir * (s >> g) + y_flip;
                        value = clamp01(static_cast<float>(static_cast<double>(value) + in.point_light_map[(static_cast<std::size_t>(ly) * terrain_page_size + static_cast<std::size_t>(lx)) * 4 + static_cast<std::size_t>(k)]));
                    }
                    if (in.raw_values) {
                        const int lx = x_step * static_cast<int>(i) + x_dir * (s >> g) + x_flip, ly = y_step * static_cast<int>(i) + y_dir * (s >> g) + y_flip;
                        in.raw_values[(static_cast<std::size_t>(ly) * terrain_page_size + static_cast<std::size_t>(lx)) * 3 + static_cast<std::size_t>(k)] = value;
                    }
                    q[k] = static_cast<int>(static_cast<double>(value) * 31.0 + 0.5);
                }
                const unsigned word = ((((static_cast<unsigned>(q[2]) << 5) | static_cast<unsigned>(q[1])) << 5) | static_cast<unsigned>(q[0])) & 0x7fff;
                bgr[i * 3 + 0] = static_cast<std::uint8_t>((word >> 10) & 31);
                bgr[i * 3 + 1] = static_cast<std::uint8_t>((word >> 5) & 31);
                bgr[i * 3 + 2] = static_cast<std::uint8_t>(word & 31);
            }
            const int lexel_line = (s >> g);
            const std::size_t index = along_y ? static_cast<std::size_t>(y_dir * lexel_line + y_flip) : static_cast<std::size_t>(x_dir * lexel_line + x_flip);
            sink({along_y, index, bgr.data(), shadowed.data()});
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