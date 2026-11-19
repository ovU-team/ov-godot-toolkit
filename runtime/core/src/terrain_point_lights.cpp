#include "native_core/terrain_point_lights.hpp"

#include <algorithm>
#include <cmath>

namespace native_core {
namespace {

constexpr int page = 512;

float clamp01(float v) { return v <= 1.0f ? (v <= 0.0f ? 0.0f : v) : 1.0f; }

/// Point3F::normalize through 0x5ad2a0: a zero length leaves (0, 0, 1).
void normalise(float v[3]) {
    const float squared = static_cast<float>((static_cast<double>(v[0]) * v[0] + static_cast<double>(v[1]) * v[1]) + static_cast<double>(v[2]) * v[2]);
    if (squared == 0.0f) { v[0] = 0.0f; v[1] = 0.0f; v[2] = 1.0f; return; }
    const float length = static_cast<float>(std::sqrt(static_cast<double>(squared)));
    const float inverse = static_cast<float>(1.0 / static_cast<double>(length));
    for (int k = 0; k < 3; ++k) v[k] = static_cast<float>(static_cast<double>(v[k]) * inverse);
}

float word_height(const std::uint16_t *h, int x, int y) { return static_cast<float>(h[(x & 255) + ((y & 255) << 8)]) * 0.03125f; }

/// TerrainBlock::getNormalAndHeight 0x603b80 at block-local (x, y) without the final normalisation. Returns false for an empty square.
bool height_and_normal(const std::uint16_t *heights, const std::uint8_t *empty, int square, float x, float y, float normal[3], float &height) {
    const float size = static_cast<float>(square);
    float fx = (1.0f / size) * x, fy = (1.0f / size) * y;
    const int ix = static_cast<int>(std::floor(fx)), iy = static_cast<int>(std::floor(fy));
    fx -= static_cast<float>(ix);
    fy -= static_cast<float>(iy);
    const int mx = ix & 255, my = iy & 255;
    if (empty && empty[mx + (my << 8)]) return false;
    const float h00 = word_height(heights, mx, my), h10 = word_height(heights, mx + 1, my), h01 = word_height(heights, mx, my + 1), h11 = word_height(heights, mx + 1, my + 1);
    const bool diagonal = ((mx ^ ~my) & 1) != 0;  // flag bit 0 of 0x604ed0
    normal[2] = size;
    if (!diagonal) {
        const float u = 1.0f - fx;
        if (fy < u) {
            normal[0] = h00 - h10;
            normal[1] = h00 - h01;
            height = (h01 - h00) * fy + u * (h00 - h10) + h10;
        } else {
            normal[0] = h01 - h11;
            normal[1] = h10 - h11;
            height = (h11 - h10) * fy + (h10 + (h01 - h11) * u);
        }
    } else if (fy < fx) {
        normal[0] = h00 - h10;
        normal[1] = h10 - h11;
        height = (h11 - h10) * fy + (h10 - h00) * fx + h00;
    } else {
        normal[0] = h01 - h11;
        normal[1] = h00 - h01;
        height = (h01 - h00) * fy + (h00 + (h11 - h01) * fx);
    }
    return true;
}

} // namespace

PointLightZoneRule point_light_zone_rule(bool restrict_diffuse, bool restrict_ambient, int light_zone, int other_zone) {
    const bool outside = light_zone == 0 || other_zone == 0;
    return {!restrict_diffuse || outside, !restrict_ambient || outside};
}

bool point_light_diffuse(const TerrainPointLight &light, const ShadowPoint &position, const float normal[3], float out_colour[4], float out_direction[3]) {
    float to_light[3] = {light.position.x - position.x, light.position.y - position.y, light.position.z - position.z};
    const float distance_squared = to_light[2] * to_light[2] + to_light[0] * to_light[0] + to_light[1] * to_light[1];
    const float radius_squared = light.radius * light.radius;
    if (radius_squared < distance_squared) return false;
    normalise(to_light);
    out_direction[0] = to_light[0];
    out_direction[1] = to_light[1];
    out_direction[2] = to_light[2];
    float n[3] = {normal[0], normal[1], normal[2]};
    normalise(n);
    const float along = to_light[2] * n[2] + to_light[0] * n[0] + to_light[1] * n[1];
    float factor = light.use_normals ? clamp01(along) : 1.0f;
    float attenuation = 1.0f - distance_squared / radius_squared;
    if (attenuation <= 0.0f) attenuation = 0.0f;
    factor = attenuation * factor;
    factor = clamp01((1.0f - light.local_ambient_amount) * factor);
    for (int k = 0; k < 4; ++k) out_colour[k] = factor * light.colour[k];
    return true;
}

void accumulate_point_light(const TerrainPointLight &light, const std::uint16_t *heights, const std::uint8_t *empty_squares, int square_size, float origin_x, float origin_y,
                            const ShadowRayTest &ray, TerrainLightMap &map) {
    if (map.size() != static_cast<std::size_t>(page) * page * 4) map.assign(static_cast<std::size_t>(page) * page * 4, 0.0f);
    const float lexel = static_cast<float>(square_size) * 0.5f;
    // 0x648ea0 truncates bounds via _ftol2 (0x6e5b70), clamps to [0, 511], iterates with strict `<`, and updates sample y before ++row (lagging by 1 row after r0).
    const int c0 = std::max(0, static_cast<int>((light.position.x - light.radius - origin_x) / lexel));
    const int c1 = std::min(page - 1, static_cast<int>((light.position.x + light.radius - origin_x) / lexel));
    const int r0 = std::max(0, static_cast<int>((light.position.y - light.radius - origin_y) / lexel));
    const int r1 = std::min(page - 1, static_cast<int>((light.position.y + light.radius - origin_y) / lexel));
    for (int row = r0; row < r1; ++row) {
        const int sample_row = row == r0 ? r0 : row - 1;
        for (int col = c0; col < c1; ++col) {
            const float local_x = static_cast<float>(col) * lexel, local_y = static_cast<float>(sample_row) * lexel;
            float normal[3], height;
            if (!height_and_normal(heights, empty_squares, square_size, local_x, local_y, normal, height)) continue;
            const ShadowPoint point{origin_x + local_x, origin_y + local_y, height};
            float colour[4] = {0.0f, 0.0f, 0.0f, 1.0f}, direction[3] = {0.0f, 0.0f, 1.0f};
            if (!point_light_diffuse(light, point, normal, colour, direction)) continue;
            if (!(0.00392149994f < colour[0] || 0.00392149994f < colour[1] || 0.00392149994f < colour[2])) continue;
            if (light.casts_shadows && ray) {
                const ShadowPoint end{point.x + direction[0] * 0.5f, point.y + direction[1] * 0.5f, point.z + direction[2] * 0.5f};
                if (ray(light.position, end)) continue;
            }
            float *pixel = &map[(static_cast<std::size_t>(row) * page + static_cast<std::size_t>(col)) * 4];
            pixel[0] += colour[0];
            pixel[1] += colour[1];
            pixel[2] += colour[2];
            pixel[3] += colour[3];
        }
    }
}

void filter_point_light_map(TerrainLightMap &map) {
    if (map.size() != static_cast<std::size_t>(page) * page * 4) return;
    static const float weights[3][3] = {{0.1f, 0.125f, 0.1f}, {0.125f, 0.1f, 0.125f}, {0.1f, 0.125f, 0.1f}};
    TerrainLightMap filtered(map);
    for (int y = 1; y < page - 1; ++y)
        for (int x = 1; x < page - 1; ++x) {
            float sum[4] = {0.0f, 0.0f, 0.0f, 1.0f};
            for (int r = 0; r < 3; ++r)
                for (int c = 0; c < 3; ++c) {
                    const float *p = &map[(static_cast<std::size_t>(y - 1 + r) * page + static_cast<std::size_t>(x - 1 + c)) * 4];
                    for (int k = 0; k < 4; ++k) sum[k] += weights[r][c] * p[k];
                }
            float *out = &filtered[(static_cast<std::size_t>(y) * page + static_cast<std::size_t>(x)) * 4];
            for (int k = 0; k < 4; ++k) out[k] = sum[k];
        }
    map.swap(filtered);
}

} // namespace native_core
