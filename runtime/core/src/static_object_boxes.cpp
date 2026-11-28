#include "native_core/static_object_boxes.hpp"

#include <algorithm>
#include <cmath>
#include <functional>
#include <limits>

namespace native_core {
namespace {

bool finite(Vec3 v) { return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); }

}  // namespace

std::size_t StaticObjectBoxes::CellHash::operator()(const std::pair<std::int64_t, std::int64_t> &key) const {
    const std::hash<std::int64_t> h;
    return h(key.first) * 0x9e3779b97f4a7c15ULL ^ h(key.second);
}

std::int64_t StaticObjectBoxes::cell_of(double value) {
    return static_cast<std::int64_t>(std::floor(value / grid_cell));
}

std::int32_t StaticObjectBoxes::add(std::string id, Vec3 position, Vec3 axis, double angle, Vec3 scale, Vec3 local_a, Vec3 local_b) {
    if (!finite(position) || !finite(local_a) || !finite(local_b)) return no_box;
    if (!finite(scale)) scale = {1.0, 1.0, 1.0};
    if (std::abs(scale.x) < scale_epsilon || std::abs(scale.y) < scale_epsilon || std::abs(scale.z) < scale_epsilon) return no_box;

    // Rotation rows, Godot Basis::set_axis_angle over the normalised axis; identity otherwise.
    double r[3][3] = {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}};
    if (finite(axis) && std::isfinite(angle)) {
        const double axis_length = length(axis);
        if (axis_length > scale_epsilon) {
            const Vec3 n = axis / axis_length;
            const double cosine = std::cos(angle), sine = std::sin(angle), t = 1.0 - cosine;
            r[0][0] = n.x * n.x + cosine * (1.0 - n.x * n.x);
            r[1][1] = n.y * n.y + cosine * (1.0 - n.y * n.y);
            r[2][2] = n.z * n.z + cosine * (1.0 - n.z * n.z);
            r[0][1] = n.x * n.y * t - n.z * sine;
            r[1][0] = n.x * n.y * t + n.z * sine;
            r[0][2] = n.x * n.z * t + n.y * sine;
            r[2][0] = n.x * n.z * t - n.y * sine;
            r[1][2] = n.y * n.z * t - n.x * sine;
            r[2][1] = n.y * n.z * t + n.x * sine;
        }
    }
    // basis = R * diag(scale): column j scaled by scale[j].
    double m[3][3];
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) m[i][j] = r[i][j] * scale[static_cast<std::size_t>(j)];

    Box box;
    box.id = std::move(id);
    box.local_min = {std::min(local_a.x, local_b.x), std::min(local_a.y, local_b.y), std::min(local_a.z, local_b.z)};
    box.local_max = {std::max(local_a.x, local_b.x), std::max(local_a.y, local_b.y), std::max(local_a.z, local_b.z)};
    const double inf = std::numeric_limits<double>::infinity();
    box.world_min = {inf, inf, inf};
    box.world_max = {-inf, -inf, -inf};
    for (int corner = 0; corner < 8; ++corner) {
        const Vec3 c{corner & 1 ? box.local_max.x : box.local_min.x, corner & 2 ? box.local_max.y : box.local_min.y,
                     corner & 4 ? box.local_max.z : box.local_min.z};
        const Vec3 p{m[0][0] * c.x + m[0][1] * c.y + m[0][2] * c.z + position.x,
                     m[1][0] * c.x + m[1][1] * c.y + m[1][2] * c.z + position.y,
                     m[2][0] * c.x + m[2][1] * c.y + m[2][2] * c.z + position.z};
        for (std::size_t a = 0; a < 3; ++a) {
            box.world_min[a] = std::min(box.world_min[a], p[a]);
            box.world_max[a] = std::max(box.world_max[a], p[a]);
        }
    }
    // Affine inverse: Godot Basis::invert (cofactors over the determinant), origin = inverse * -position.
    const auto cofac = [&](int r1, int c1, int r2, int c2) { return m[r1][c1] * m[r2][c2] - m[r1][c2] * m[r2][c1]; };
    const double co0 = cofac(1, 1, 2, 2), co1 = cofac(1, 2, 2, 0), co2 = cofac(1, 0, 2, 1);
    const double det = m[0][0] * co0 + m[0][1] * co1 + m[0][2] * co2;
    if (det == 0.0 || !std::isfinite(det)) return no_box;
    const double s = 1.0 / det;
    const double inv[3][3] = {{co0 * s, cofac(0, 2, 2, 1) * s, cofac(0, 1, 1, 2) * s},
                              {co1 * s, cofac(0, 0, 2, 2) * s, cofac(0, 2, 1, 0) * s},
                              {co2 * s, cofac(0, 1, 2, 0) * s, cofac(0, 0, 1, 1) * s}};
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j) box.inverse[i][j] = inv[i][j];
    box.inverse_origin = {-(inv[0][0] * position.x + inv[0][1] * position.y + inv[0][2] * position.z),
                          -(inv[1][0] * position.x + inv[1][1] * position.y + inv[1][2] * position.z),
                          -(inv[2][0] * position.x + inv[2][1] * position.y + inv[2][2] * position.z)};

    const std::int32_t index = static_cast<std::int32_t>(boxes_.size());
    for (std::int64_t cx = cell_of(box.world_min.x); cx <= cell_of(box.world_max.x); ++cx)
        for (std::int64_t cz = cell_of(box.world_min.z); cz <= cell_of(box.world_max.z); ++cz) cells_[{cx, cz}].push_back(index);
    boxes_.push_back(std::move(box));
    return index;
}

std::int32_t StaticObjectBoxes::box_at(Vec3 point) const {
    const auto found = cells_.find({cell_of(point.x), cell_of(point.z)});
    if (found == cells_.end()) return no_box;
    const double e = collision_epsilon;
    for (const std::int32_t index : found->second) {
        const Box &b = boxes_[static_cast<std::size_t>(index)];
        if (point.x < b.world_min.x - e || point.y < b.world_min.y - e || point.z < b.world_min.z - e ||
            point.x > b.world_max.x + e || point.y > b.world_max.y + e || point.z > b.world_max.z + e) continue;
        const Vec3 local{b.inverse[0][0] * point.x + b.inverse[0][1] * point.y + b.inverse[0][2] * point.z + b.inverse_origin.x,
                         b.inverse[1][0] * point.x + b.inverse[1][1] * point.y + b.inverse[1][2] * point.z + b.inverse_origin.y,
                         b.inverse[2][0] * point.x + b.inverse[2][1] * point.y + b.inverse[2][2] * point.z + b.inverse_origin.z};
        if (local.x >= b.local_min.x - e && local.x <= b.local_max.x + e && local.y >= b.local_min.y - e &&
            local.y <= b.local_max.y + e && local.z >= b.local_min.z - e && local.z <= b.local_max.z + e) return index;
    }
    return no_box;
}

const std::string &StaticObjectBoxes::collision_at(Vec3 point) const { return id(box_at(point)); }

const std::string &StaticObjectBoxes::id(std::int32_t box) const {
    static const std::string empty;
    return box >= 0 && static_cast<std::size_t>(box) < boxes_.size() ? boxes_[static_cast<std::size_t>(box)].id : empty;
}

Vec3 StaticObjectBoxes::world_min(std::int32_t box) const {
    return box >= 0 && static_cast<std::size_t>(box) < boxes_.size() ? boxes_[static_cast<std::size_t>(box)].world_min : Vec3{};
}

Vec3 StaticObjectBoxes::world_max(std::int32_t box) const {
    return box >= 0 && static_cast<std::size_t>(box) < boxes_.size() ? boxes_[static_cast<std::size_t>(box)].world_max : Vec3{};
}

}  // namespace native_core
