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
    if (!(fx >= 0.0 && fy >= 0.0 && (x - origin_x) < extent && (y - origin_y) < extent)) return false;
    const int sx = static_cast<int>(std::floor(fx)), sy = static_cast<int>(std::floor(fy));
    if (empty_squares && empty_squares[sx + sy * 256]) return false;
    const auto h = [&](int ix, int iy) { return static_cast<double>(heights[(ix & 255) + ((iy & 255) << 8)]) * 0.03125; };
    const double h00 = h(sx, sy), h10 = h(sx + 1, sy), h01 = h(sx, sy + 1), h11 = h(sx + 1, sy + 1);
    const double u = fx - sx, v = fy - sy;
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
    return t >= 0.0 && t <= 1.0;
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
