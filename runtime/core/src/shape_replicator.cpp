#include "native_core/shape_replicator.hpp"

#include <cmath>

namespace native_core {

std::int32_t ReplicatorRandom::rand_int() {
    std::int32_t s = seed_;
    if (s < 0x1f31e) {
        s = static_cast<std::int32_t>(static_cast<std::int32_t>(static_cast<std::uint32_t>(s) * 0x41a7u) % 0x7fffffff);
        // The product stays below 2^31 for every seed below 0x1f31e, so the unsigned multiply above is the signed one.
    } else {
        s = (s % 0x1f31d) * 0x41a7 + (s / 0x1f31d) * -0xb14;
        if (s < 1) s += 0x7fffffff;
    }
    seed_ = s;
    return s;
}

float ReplicatorRandom::rand_range(float minimum, float maximum) {
    const long double r = rand_float();
    return static_cast<float>(r * (static_cast<long double>(maximum) - minimum) + minimum);
}

bool TerrainSurface::at(float x, float y, float &z, float normal[3]) const {
    if (!heights) return false;
    const double extent = 256.0 * square_size;
    const double fx = (static_cast<double>(x) - origin_x) / square_size, fy = (static_cast<double>(y) - origin_y) / square_size;
    if (!std::isfinite(fx) || !std::isfinite(fy)) return false;
    if (!tile && !(fx >= 0.0 && fy >= 0.0 && (x - origin_x) < extent && (y - origin_y) < extent)) return false;
    const int sx_raw = static_cast<int>(std::floor(fx)), sy_raw = static_cast<int>(std::floor(fy));
    const int sx = sx_raw & 255, sy = sy_raw & 255;
    if (empty_squares && empty_squares[sx + sy * 256]) return false;
    const auto h = [&](int ix, int iy) { return static_cast<double>(heights[(ix & 255) + ((iy & 255) << 8)]) * 0.03125; };
    const double h00 = h(sx, sy), h10 = h(sx + 1, sy), h01 = h(sx, sy + 1), h11 = h(sx + 1, sy + 1);
    const double u = fx - sx_raw, v = fy - sy_raw;
    double dzdu, dzdv, height;
    if (((sx ^ ~sy) & 1) != 0) {  // split along (x, y) - (x + 1, y + 1)
        if (u >= v) { dzdu = h10 - h00; dzdv = h11 - h10; } else { dzdu = h11 - h01; dzdv = h01 - h00; }
        height = h00 + dzdu * u + dzdv * v;
    } else if (u + v < 1.0) {  // split along (x + 1, y) - (x, y + 1): the triangle that holds (x, y)
        dzdu = h10 - h00; dzdv = h01 - h00;
        height = h00 + dzdu * u + dzdv * v;
    } else {
        dzdu = h11 - h01; dzdv = h11 - h10;
        height = h11 + dzdu * (u - 1.0) + dzdv * (v - 1.0);
    }
    const double nx = -dzdu / square_size, ny = -dzdv / square_size, length = std::sqrt(nx * nx + ny * ny + 1.0);
    z = static_cast<float>(height);
    normal[0] = static_cast<float>(nx / length);
    normal[1] = static_cast<float>(ny / length);
    normal[2] = static_cast<float>(1.0 / length);
    return true;
}

bool WaterBlockSurface::cross(const float start[3], const float end[3], double &t, float &surface_z) const {
    if (start[0] < position[0] || start[0] > position[0] + scale[0] || start[1] < position[1] || start[1] > position[1] + scale[1]) return false;
    const double surface = static_cast<double>(position[2]) + scale[2];
    const double a = static_cast<double>(start[2]) - surface, b = static_cast<double>(end[2]) - surface;
    if (a < 0.0 && b < 0.0) return false;  // both ends below the plane (0x612110: both < 1)
    if (a > 0.0 && b > 0.0) return false;  // both above: no crossing
    if (a == b) return false;
    t = a / (a - b);
    surface_z = static_cast<float>(surface);
    if (!(t >= 0.0 && t <= 1.0)) return false;
    return !footprint || footprint->at(start[0] + 1024.0f, start[1] + 1024.0f);
}

void WaterFootprint::build(const std::uint16_t *heights, const float position[3], const float scale[3], float shore_depth, float square_size, bool ceil_width) {
    const float offset = 1024.0f;
    origin_x = static_cast<int>((position[0] + offset) / square_size);
    origin_y = static_cast<int>((position[1] + offset) / square_size);
    if (origin_x < 0) origin_x = 0;
    if (origin_y < 0) origin_y = 0;
    const auto squares = [&](float extent) { const float v = extent / square_size; return static_cast<int>(ceil_width ? std::ceil(v) : v); };
    int w = squares(scale[0]), h = squares(scale[1]);
    int side;
    if (w < 0x81 && h < 0x81) {
        small_blocks = true;
        side = 4;
        w = (w + 3) & ~3; h = (h + 3) & ~3;
        if (w < 1) w = 4;
        if (h < 1) h = 4;
    } else {
        small_blocks = false;
        side = 8;
        w = (w + 7) & ~7; h = (h + 7) & ~7;
        if (w > 0x100) w = 0x100;
        if (h > 0x100) h = 0x100;
        if (w < 1) w = 8;
        if (h < 1) h = 8;
    }
    blocks_x = w / side;
    blocks_y = h / side;
    const float surface = position[2] + scale[2];
    const std::uint16_t limit = static_cast<std::uint16_t>(static_cast<int>(std::lround((static_cast<double>(shore_depth) * 0.5 + surface) * 32.0)));
    water.assign(static_cast<std::size_t>(blocks_x) * blocks_y, 0);
    for (int by = 0; by < blocks_y; ++by)
        for (int bx = 0; bx < blocks_x; ++bx) {
            bool any = false;
            for (int iy = 0; iy <= side && !any; ++iy)
                for (int ix = 0; ix <= side; ++ix) {
                    const int vx = (origin_x + bx * side + ix) & 255, vy = (origin_y + by * side + iy) & 255;
                    if (heights[vx + vy * 256] < limit) { any = true; break; }
                }
            water[static_cast<std::size_t>(by) * blocks_x + bx] = any ? 1 : 0;
        }
}

bool WaterFootprint::at(float x, float y, float square_size) const {
    // `x`, `y` here already include the terrain offset 1024 that WaterBlock::castRay adds (0x612110).
    // 0x5fa230: units of square_size / 8 metres, index = trunc(coordinate * (8 / square_size)) minus the origin square times 8.
    const float inverse = 8.0f / square_size;
    const int dx = static_cast<int>(x * inverse) - origin_x * 8, dy = static_cast<int>(y * inverse) - origin_y * 8;
    if (!tile && (static_cast<unsigned>(dx) > 0x7ffu || dy < 0 || dy > 0x7ff)) return false;
    const int shift = small_blocks ? 5 : 6;
    const int bx = (dx & 0x7ff) >> shift, by = (dy & 0x7ff) >> shift;
    if (bx >= 32 || by >= 32 || bx >= blocks_x || by >= blocks_y) return false;
    return water[static_cast<std::size_t>(by) * blocks_x + bx] != 0;
}

bool TerrainSurface::segment_hits(const float start[3], const float end[3]) const {
    if (!heights) return false;
    const double sq = square_size, extent = 256.0 * sq;
    const double ax = (static_cast<double>(start[0]) - origin_x) / sq, ay = (static_cast<double>(start[1]) - origin_y) / sq;
    const double bx = (static_cast<double>(end[0]) - origin_x) / sq, by = (static_cast<double>(end[1]) - origin_y) / sq;
    (void)extent;
    const auto h = [&](int ix, int iy) { return static_cast<double>(heights[(ix & 255) + ((iy & 255) << 8)]) * 0.03125; };
    // The squares whose footprint the segment touches: a walk over t with a step of a quarter square is enough to list them all (each is tested once).
    const double dx = bx - ax, dy = by - ay;
    const int steps = std::max(1, static_cast<int>(std::ceil(std::max(std::fabs(dx), std::fabs(dy)) * 4.0)));
    int last_x = -1000000, last_y = -1000000;
    const auto test_square = [&](int sx, int sy) {
        if (sx < 0 || sy < 0 || sx > 255 || sy > 255) return false;
        if (empty_squares && empty_squares[sx + sy * 256]) return false;
        const double h00 = h(sx, sy), h10 = h(sx + 1, sy), h01 = h(sx, sy + 1), h11 = h(sx + 1, sy + 1);
        // The segment in the square's unit coordinates: p(t) = a + t d, with z in metres divided by nothing (heights are metres).
        const double px0 = ax - sx, py0 = ay - sy, pz0 = start[2], pz1 = end[2];
        const bool split = ((sx ^ ~sy) & 1) != 0;
        // Two triangles as planes z = c + gu * u + gv * v over their half of the square.
        struct Tri { double c, gu, gv; bool (*inside)(double, double); };
        const auto in_lower_right = [](double u, double v) { return u >= v; };
        const auto in_upper_left = [](double u, double v) { return u < v; };
        const auto in_lower_left = [](double u, double v) { return u + v < 1.0; };
        const auto in_upper_right = [](double u, double v) { return u + v >= 1.0; };
        Tri tris[2];
        if (split) {
            tris[0] = {h00, h10 - h00, h11 - h10, +in_lower_right};
            tris[1] = {h00, h11 - h01, h01 - h00, +in_upper_left};
        } else {
            tris[0] = {h00, h10 - h00, h01 - h00, +in_lower_left};
            tris[1] = {h11 - (h11 - h01) - (h11 - h10), h11 - h01, h11 - h10, +in_upper_right};  // h11 + gu (u - 1) + gv (v - 1)
        }
        for (const Tri &t : tris) {
            // Segment above/below the plane: f(t) = z(t) - (c + gu u(t) + gv v(t)); a root with the point inside the triangle's half and t in [0, 1] is a crossing.
            const double f0 = pz0 - (t.c + t.gu * px0 + t.gv * py0);
            const double f1 = pz1 - (t.c + t.gu * (px0 + dx) + t.gv * (py0 + dy));
            if (f0 > 0.0 && f1 > 0.0) continue;
            if (f0 < 0.0 && f1 < 0.0) continue;  // wholly below this plane: no crossing (what the original does for a segment wholly underground is not read)
            const double s = f0 == f1 ? 0.0 : f0 / (f0 - f1);
            const double u = px0 + s * dx, v = py0 + s * dy;
            if (u >= 0.0 && u <= 1.0 && v >= 0.0 && v <= 1.0 && t.inside(u, v)) return true;
        }
        return false;
    };
    for (int k = 0; k <= steps; ++k) {
        const double t = static_cast<double>(k) / steps;
        const int sx = static_cast<int>(std::floor(ax + t * dx)), sy = static_cast<int>(std::floor(ay + t * dy));
        if (sx == last_x && sy == last_y) continue;
        // also test the squares beside the sample so a segment that clips a corner is not missed
        for (int oy = -1; oy <= 1; ++oy)
            for (int ox = -1; ox <= 1; ++ox)
                if (test_square(sx + ox, sy + oy)) return true;
        last_x = sx; last_y = sy;
    }
    return false;
}

namespace {

constexpr double kPi = 3.1415927410125732;       // the double at 0x755ad8 (the float pi)
constexpr double kTwoPi = 6.2831854820251465;    // the double at 0x75c020

float to_float(long double v) { return static_cast<float>(v); }

/// 0x5afda0 and 0x5b0460: Euler angles (radians) to the quaternion the replicator uses, then to three rows of three as QuatF::setMatrix
/// builds them (a turn about +z by t is a turn of a point by -t in the matrix; the Euler path negates the half angles, so a +t angle turns points by +t).
void euler_to_rows(const float e[3], float rows[3][3]) {
    float s[3], c[3];
    for (int i = 0; i < 3; ++i) {
        const float half = to_float(-static_cast<long double>(e[i]) * 0.5L);
        s[i] = static_cast<float>(std::sin(static_cast<double>(half)));
        c[i] = static_cast<float>(std::cos(static_cast<double>(half)));
    }
    const float c2c3 = c[1] * c[2], s2s3 = s[1] * s[2], s2c3 = s[1] * c[2], c2s3 = c[1] * s[2];
    const double w = s[0] * s2s3 + c[0] * c2c3, x = c2c3 * s[0] + c[0] * s2s3, y = s2c3 * c[0] - c2s3 * s[0], z = c2s3 * c[0] - s2c3 * s[0];
    if (x * x + y * y + z * z < 9.999999682655225e-20) {
        for (int r = 0; r < 3; ++r) for (int k = 0; k < 3; ++k) rows[r][k] = r == k ? 1.0f : 0.0f;
        return;
    }
    const double xs = x * 2.0, ys = y * 2.0, zs = z * 2.0, wx = w * xs, wy = w * ys, wz = w * zs, xx = x * xs, xy = x * ys, xz = x * zs,
                 yy = y * ys, yz = y * zs, zz = z * zs;
    const double m[3][3] = {{1.0 - (yy + zz), xy + wz, xz - wy}, {xy - wz, 1.0 - (xx + zz), yz + wx}, {xz + wy, yz - wx, 1.0 - (xx + yy)}};
    for (int r = 0; r < 3; ++r) for (int k = 0; k < 3; ++k) rows[r][k] = static_cast<float>(m[r][k]);
}

}  // namespace

std::vector<ReplicatedShape> create_replicated_shapes(const ReplicatorSettings &s, const ReplicatorRayCast &cast,
                                                      const std::function<void(const ReplicatedShape &)> &placed) {
    std::vector<ReplicatedShape> out;
    if (s.hide_replications || !s.has_shape) return out;
    if (!s.allow_terrain && !s.allow_interiors && !s.allow_statics && !s.allow_water) return out;  // "All alloweds are off!"
    if (s.shape_retries == 0) return out;  // the original would count down from 0 through 2^32 attempts
    ReplicatorRandom rng;
    rng.set_seed(s.seed);
    for (std::uint32_t k = 0; k < s.skip_draws; ++k) rng.rand_int();
    const float limit = static_cast<float>(std::sin(static_cast<double>(
        to_float(static_cast<long double>(to_float(90.0L - s.terrain_slope)) * kPi / 180.0L))));
    for (std::uint32_t n = 0; n < s.shape_count; ++n) {
        std::uint32_t retries = s.shape_retries;
        ReplicatorRayHit hit;
        bool found = false;
        do {
            const float inner_x = static_cast<float>(s.inner_radius[0]), outer_x = static_cast<float>(s.outer_radius[0]);
            const float inner_y = static_cast<float>(s.inner_radius[1]), outer_y = static_cast<float>(s.outer_radius[1]);
            const long double r1 = rng.rand_float();
            const float hyp_x = to_float(r1 * (static_cast<long double>(outer_x) - inner_x) + inner_x);
            const long double r2 = rng.rand_float();
            const float hyp_y = to_float(r2 * (static_cast<long double>(outer_y) - inner_y) + inner_y);
            const long double r3 = rng.rand_float();
            const float angle = to_float(r3 * kTwoPi + 0.0);
            const float ex = to_float(static_cast<long double>(static_cast<float>(std::cos(static_cast<double>(angle)))) * hyp_x);
            const float ey = to_float(static_cast<long double>(static_cast<float>(std::sin(static_cast<double>(angle)))) * hyp_y);
            const float ez = 0.0f;
            float world[3];
            for (int r = 0; r < 3; ++r)
                world[r] = to_float(static_cast<long double>(s.transform[r][3]) + static_cast<long double>(ez) * s.transform[r][2] +
                                    static_cast<long double>(ey) * s.transform[r][1] + static_cast<long double>(ex) * s.transform[r][0]);
            const float start[3] = {world[0], world[1], 2000.0f}, end[3] = {world[0], world[1], -2000.0f};
            found = false;
            if (cast(start, end, replicator_mask_all, hit)) {
                const std::uint32_t t = hit.type_mask;
                const bool refused = ((t & replicator_hit_terrain) && !s.allow_terrain) || ((t & replicator_hit_interior) && !s.allow_interiors) ||
                                     ((t & replicator_hit_static_shape) && !s.allow_statics) || ((t & replicator_hit_water) && !s.allow_water);
                if (!refused) {
                    if ((t & replicator_hit_water) && !s.allow_water_surface) found = cast(start, end, replicator_mask_without_water, hit);
                    else found = true;
                    if (found && !(limit <= hit.normal[2])) found = false;
                }
            }
            if (found) break;
        } while (--retries != 0);
        if (retries == 0) continue;  // "Could not find satisfactory position": the shape is destroyed
        ReplicatedShape shape;
        const float position[3] = {hit.point[0], hit.point[1], to_float(static_cast<long double>(s.offset_z) + hit.point[2])};
        float euler[3];
        if (s.align_to_terrain) {
            for (int k = 0; k < 3; ++k) euler[k] = to_float(static_cast<long double>(s.terrain_alignment[k]) * hit.normal[k]);
        } else {
            const float z = rng.rand_range(s.rotate_min[2], s.rotate_max[2]);
            const float y = rng.rand_range(s.rotate_min[1], s.rotate_max[1]);
            const float x = rng.rand_range(s.rotate_min[0], s.rotate_max[0]);
            const float v[3] = {x, y, z};
            for (int k = 0; k < 3; ++k) euler[k] = to_float(static_cast<long double>(v[k]) * kPi / 180.0L);
        }
        float rows[3][3];
        euler_to_rows(euler, rows);
        for (int r = 0; r < 3; ++r) {
            for (int k = 0; k < 3; ++k) shape.transform[r][k] = rows[r][k];
            shape.transform[r][3] = position[r];
        }
        const float sx = rng.rand_range(s.scale_min[0], s.scale_max[0]);
        if (s.fix_shape_aspect) {
            shape.scale[0] = shape.scale[1] = shape.scale[2] = sx;
        } else {
            shape.scale[0] = sx;
            shape.scale[1] = rng.rand_range(s.scale_min[1], s.scale_max[1]);
            shape.scale[2] = rng.rand_range(s.scale_min[2], s.scale_max[2]);
        }
        out.push_back(shape);
        if (placed) placed(shape);
    }
    return out;
}

}  // namespace native_core