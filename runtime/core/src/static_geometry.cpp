#include "native_core/static_geometry.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <utility>

namespace native_core {
namespace {

Vec3 cross(const Vec3 &a, const Vec3 &b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
Vec3 vmin(const Vec3 &a, const Vec3 &b) { return {std::min(a.x, b.x), std::min(a.y, b.y), std::min(a.z, b.z)}; }
Vec3 vmax(const Vec3 &a, const Vec3 &b) { return {std::max(a.x, b.x), std::max(a.y, b.y), std::max(a.z, b.z)}; }
Vec3 neg(const Vec3 &a) { return {-a.x, -a.y, -a.z}; }
bool finite(const Vec3 &v) { return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); }
bool bounds_meet(const Vec3 &min_a, const Vec3 &max_a, const Vec3 &min_b, const Vec3 &max_b) {
    return !(max_a.x < min_b.x || max_a.y < min_b.y || max_a.z < min_b.z ||
             min_a.x > max_b.x || min_a.y > max_b.y || min_a.z > max_b.z);
}
Vec3 normalized(const Vec3 &v) {
    const double l = length(v);
    return l > 0.0 ? v / l : Vec3{};
}

/** Support point, in direction v, of the set {hull point - centre + box offset}:
 * the Minkowski sum of the hull moved by -centre and the box (symmetric about
 * the origin, so subtracting it equals adding it). */
Vec3 support(const Vec3 *points, std::size_t count, const Vec3 &centre, const Vec3 &half, const Vec3 &v) {
    std::size_t best = 0;
    double best_dot = -std::numeric_limits<double>::infinity();
    for (std::size_t i = 0; i < count; ++i) {
        const double d = dot(points[i], v);
        if (d > best_dot) { best_dot = d; best = i; }
    }
    const Vec3 box{v.x >= 0.0 ? half.x : -half.x, v.y >= 0.0 ? half.y : -half.y, v.z >= 0.0 ? half.z : -half.z};
    return points[best] - centre + box;
}

/** Closest point to the origin on segment a b; keeps the vertices that span it. */
Vec3 closest_segment(Vec3 *y, int *keep, int &n) {
    const Vec3 a = y[0], ab = y[1] - y[0];
    const double denom = dot(ab, ab);
    const double t = denom > 0.0 ? -dot(a, ab) / denom : 0.0;
    if (t <= 0.0) { n = 1; return a; }
    if (t >= 1.0) { y[0] = y[1]; keep[0] = keep[1]; n = 1; return y[0]; }
    n = 2;
    return a + ab * t;
}

/** Closest point to the origin on triangle y[0], y[1], y[2] (Ericson, Real-Time
 * Collision Detection 5.1.5); keeps the vertices of the feature it lies on. */
Vec3 closest_triangle(Vec3 *y, int *keep, int &n) {
    const Vec3 a = y[0], b = y[1], c = y[2];
    const Vec3 ab = b - a, ac = c - a, ap = neg(a);
    const double d1 = dot(ab, ap), d2 = dot(ac, ap);
    if (d1 <= 0.0 && d2 <= 0.0) { n = 1; return a; }
    const Vec3 bp = neg(b);
    const double d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0.0 && d4 <= d3) { y[0] = b; keep[0] = keep[1]; n = 1; return b; }
    const double vc = d1 * d4 - d3 * d2;
    if (vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0) {
        const double v = d1 / (d1 - d3);
        n = 2;
        return a + ab * v;
    }
    const Vec3 cp = neg(c);
    const double d5 = dot(ab, cp), d6 = dot(ac, cp);
    if (d6 >= 0.0 && d5 <= d6) { y[0] = c; keep[0] = keep[2]; n = 1; return c; }
    const double vb = d5 * d2 - d1 * d6;
    if (vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0) {
        const double w = d2 / (d2 - d6);
        y[1] = c; keep[1] = keep[2]; n = 2;
        return a + ac * w;
    }
    const double va = d3 * d6 - d5 * d4;
    if (va <= 0.0 && (d4 - d3) >= 0.0 && (d5 - d6) >= 0.0) {
        const double w = (d4 - d3) / ((d4 - d3) + (d5 - d6));
        y[0] = b; keep[0] = keep[1]; y[1] = c; keep[1] = keep[2]; n = 2;
        return b + (c - b) * w;
    }
    const double sum = va + vb + vc;
    if (!(std::abs(sum) > 0.0)) {
        // Degenerate (collinear) triangle: the closest of its three edges.
        Vec3 best_point;
        double best = std::numeric_limits<double>::infinity();
        int best_n = 0;
        Vec3 best_y[2];
        int best_keep[2] = {0, 0};
        const int pairs[3][2] = {{0, 1}, {1, 2}, {0, 2}};
        for (const auto &p : pairs) {
            Vec3 ey[2] = {y[p[0]], y[p[1]]};
            int ek[2] = {keep[p[0]], keep[p[1]]};
            int en = 2;
            const Vec3 q = closest_segment(ey, ek, en);
            if (dot(q, q) < best) { best = dot(q, q); best_point = q; best_n = en; best_y[0] = ey[0]; best_y[1] = ey[1]; best_keep[0] = ek[0]; best_keep[1] = ek[1]; }
        }
        n = best_n;
        for (int i = 0; i < n; ++i) { y[i] = best_y[i]; keep[i] = best_keep[i]; }
        return best_point;
    }
    const double denom = 1.0 / sum;
    n = 3;
    return a + ab * (vb * denom) + ac * (vc * denom);
}

/** Closest point to the origin on the simplex y[0 .. n); reduces y (and keep,
 * the caller's index of each vertex) to the vertices spanning that point.
 * Returns the zero vector with n = 4 when the origin lies in a tetrahedron. */
Vec3 closest_simplex(Vec3 *y, int *keep, int &n) {
    if (n == 1) return y[0];
    if (n == 2) return closest_segment(y, keep, n);
    if (n == 3) return closest_triangle(y, keep, n);
    const int faces[4][4] = {{0, 1, 2, 3}, {0, 2, 3, 1}, {0, 3, 1, 2}, {1, 3, 2, 0}};
    bool any_outside = false;
    double best = std::numeric_limits<double>::infinity();
    Vec3 best_point;
    Vec3 best_y[3];
    int best_keep[3] = {0, 0, 0};
    int best_n = 0;
    const double scale = std::max({dot(y[0], y[0]), dot(y[1], y[1]), dot(y[2], y[2]), dot(y[3], y[3]), 1e-300});
    for (const auto &f : faces) {
        const Vec3 a = y[f[0]], b = y[f[1]], c = y[f[2]], d = y[f[3]];
        const Vec3 normal = cross(b - a, c - a);
        const double side_origin = dot(neg(a), normal), side_other = dot(d - a, normal);
        const bool flat = side_other * side_other <= 1e-24 * scale * scale * scale;
        if (!flat && side_origin * side_other >= 0.0) continue;  // origin on the inner side of this face
        any_outside = true;
        Vec3 fy[3] = {a, b, c};
        int fk[3] = {keep[f[0]], keep[f[1]], keep[f[2]]};
        int fn = 3;
        const Vec3 q = closest_triangle(fy, fk, fn);
        if (dot(q, q) < best) {
            best = dot(q, q); best_point = q; best_n = fn;
            for (int i = 0; i < fn; ++i) { best_y[i] = fy[i]; best_keep[i] = fk[i]; }
        }
    }
    if (!any_outside) return {};
    n = best_n;
    for (int i = 0; i < n; ++i) { y[i] = best_y[i]; keep[i] = best_keep[i]; }
    return best_point;
}

/** GJK ray cast (van den Bergen, "Ray Casting against General Convex
 * Objects", 2004) of the box centred at @p centre with half extents @p half,
 * moving by @p motion, against the convex hull of @p points: the first
 * fraction lambda in [0, 1] at which they touch, approached from below.
 * With a zero motion it is an overlap test. Returns false when they never meet. */
bool box_cast(const Vec3 *points, std::size_t count, const Vec3 &centre, const Vec3 &half, const Vec3 &motion, double &lambda) {
    lambda = 0.0;
    Vec3 x;                                  // lambda * motion
    Vec3 simplex[4];                         // support points of the Minkowski set
    int n = 0;
    Vec3 v = x - (points[0] - centre);
    constexpr double tolerance_squared = 1e-18;  // (1 nm)^2
    for (int iteration = 0; iteration < StaticGeometry::gjk_max_iterations; ++iteration) {
        if (dot(v, v) <= tolerance_squared) return true;
        const Vec3 p = support(points, count, centre, half, v);
        const Vec3 w = x - p;
        const double vw = dot(v, w);
        if (vw > 0.0) {
            const double vr = dot(v, motion);
            if (vr >= 0.0) return false;
            lambda -= vw / vr;
            if (lambda > 1.0) return false;
            x = motion * lambda;
        } else {
            bool repeat = false;
            for (int i = 0; i < n; ++i) repeat = repeat || simplex[i] == p;
            if (repeat) return true;         // no progress: x lies on the set within rounding
        }
        bool repeat = false;
        for (int i = 0; i < n; ++i) repeat = repeat || simplex[i] == p;
        if (!repeat) simplex[n++] = p;
        Vec3 y[4];
        int keep[4];
        for (int i = 0; i < n; ++i) { y[i] = x - simplex[i]; keep[i] = i; }
        v = closest_simplex(y, keep, n);
        if (n == 4) return true;
        Vec3 kept[3];
        for (int i = 0; i < n; ++i) kept[i] = simplex[keep[i]];
        for (int i = 0; i < n; ++i) simplex[i] = kept[i];
    }
    return true;
}

/** Godot 4.7.2 SeparatorAxisTest::test_axis for the axis-aligned box (centre,
 * half) against triangle v[3], no margin; tracks the least-depth axis. */
struct BoxFaceSeparator {
    Vec3 centre, half;
    const Vec3 *vertex;
    double best_depth = 1e15;
    Vec3 best_axis;
    double margin = 0.0;  ///< margin_A of the withMargin variant: widens the box's range on every axis
    bool test(Vec3 axis) {
        if (std::abs(axis.x) < 1e-5 && std::abs(axis.y) < 1e-5 && std::abs(axis.z) < 1e-5) axis = {0.0, 1.0, 0.0};
        const double box_centre = dot(centre, axis);
        const double box_reach = std::abs(axis.x) * half.x + std::abs(axis.y) * half.y + std::abs(axis.z) * half.z;
        const double min_a = box_centre - box_reach - margin, max_a = box_centre + box_reach + margin;
        double min_b = std::min({dot(vertex[0], axis), dot(vertex[1], axis), dot(vertex[2], axis)});
        double max_b = std::max({dot(vertex[0], axis), dot(vertex[1], axis), dot(vertex[2], axis)});
        min_b -= (max_a - min_a) * 0.5;
        max_b += (max_a - min_a) * 0.5;
        min_b -= (min_a + max_a) * 0.5;
        max_b -= (min_a + max_a) * 0.5;
        if (min_b > 0.0 || max_b < 0.0) return false;
        if (min_b < 0.0) min_b = -min_b;
        if (max_b < min_b) {
            if (max_b < best_depth) { best_depth = max_b; best_axis = axis; }
        } else if (min_b < best_depth) {
            best_depth = min_b; best_axis = neg(axis);
        }
        return true;
    }
};

/** Godot 4.7.2 _collision_box_face<false> as intersect_shape runs it (no
 * contacts wanted, face not inverted): true when the box overlaps the triangle. */
bool box_overlaps_face(const Vec3 &centre, const Vec3 &half, const Vec3 &a, const Vec3 &b, const Vec3 &c, bool backface_collision) {
    const Vec3 vertex[3] = {a, b, c};
    BoxFaceSeparator separator{centre, half, vertex, 1e15, Vec3{}};
    const Vec3 normal = normalized(cross(vertex[0] - vertex[2], vertex[0] - vertex[1]));
    if (!separator.test(normal)) return false;
    const Vec3 units[3] = {{1.0, 0.0, 0.0}, {0.0, 1.0, 0.0}, {0.0, 0.0, 1.0}};
    for (const Vec3 &unit : units) {
        const Vec3 axis = dot(unit, normal) < 0.0 ? neg(unit) : unit;
        if (!separator.test(axis)) return false;
    }
    for (int i = 0; i < 3; ++i) {
        const Vec3 e = vertex[i] - vertex[(i + 1) % 3];
        for (const Vec3 &unit : units) {
            Vec3 axis = normalized(cross(e, unit));
            if (dot(axis, normal) < 0.0) axis = neg(axis);
            if (!separator.test(axis)) return false;
        }
    }
    if (!backface_collision && dot(separator.best_axis, normal) < StaticGeometry::backface_normal_threshold) return false;
    return !(separator.best_axis == Vec3{});
}

/** Godot 4.7.2 _collision_box_face<true> as get_rest_info runs it (margin
 * @p margin on the box, none on the face, face not inverted): false when they
 * do not collide; else the least depth and its axis, which points from the
 * face toward the box. */
bool box_face_rest(const Vec3 &centre, const Vec3 &half, const Vec3 &a, const Vec3 &b, const Vec3 &c, bool backface_collision, double margin,
                   double &depth, Vec3 &axis_out) {
    const Vec3 vertex[3] = {a, b, c};
    BoxFaceSeparator separator{centre, half, vertex, 1e15, Vec3{}, margin};
    const Vec3 normal = normalized(cross(vertex[0] - vertex[2], vertex[0] - vertex[1]));
    const auto toward = [&](Vec3 axis) { return dot(axis, normal) < 0.0 ? neg(axis) : axis; };
    if (!separator.test(normal)) return false;
    const Vec3 units[3] = {{1.0, 0.0, 0.0}, {0.0, 1.0, 0.0}, {0.0, 0.0, 1.0}};
    for (const Vec3 &unit : units)
        if (!separator.test(toward(unit))) return false;
    for (int i = 0; i < 3; ++i) {
        const Vec3 e = vertex[i] - vertex[(i + 1) % 3];
        for (const Vec3 &unit : units)
            if (!separator.test(toward(normalized(cross(e, unit))))) return false;
    }
    for (int v = 0; v < 3; ++v) {  // vertices against the box's closest corner, and the box edges as cylinders
        const Vec3 ab = vertex[v] - centre;
        const Vec3 support_a = centre + Vec3{ab.x < 0.0 ? -half.x : half.x, ab.y < 0.0 ? -half.y : half.y, ab.z < 0.0 ? -half.z : half.z};
        const Vec3 axis_ab = toward(support_a - vertex[v]);
        if (!separator.test(normalized(axis_ab))) return false;
        for (const Vec3 &unit : units)
            if (!separator.test(toward(normalized(cross(cross(axis_ab, unit), unit))))) return false;
    }
    for (int i = 0; i < 2; ++i)  // box corners against the face edges
        for (int j = 0; j < 2; ++j)
            for (int k = 0; k < 2; ++k) {
                const Vec3 point = centre + Vec3{half.x * (i * 2 - 1), half.y * (j * 2 - 1), half.z * (k * 2 - 1)};
                for (int e = 0; e < 3; ++e) {
                    const Vec3 p2 = vertex[(e + 1) % 3];
                    const Vec3 n = p2 - vertex[e];
                    if (!separator.test(toward(normalized(cross(cross(point - p2, n), n))))) return false;
                }
            }
    if (!backface_collision && dot(separator.best_axis, normal) < StaticGeometry::backface_normal_threshold) return false;
    if (separator.best_axis == Vec3{}) return false;
    depth = separator.best_depth;
    axis_out = separator.best_axis;
    return true;
}

/** SA triangle_overlaps_box (static_authority.cpp): separating-axis test of
 * triangle a, b, c against the box at @p centre with half extents @p half over
 * the box axes, the nine edge cross products and the normal; touching counts
 * as overlap and there is no backface rule. */
bool sa_triangle_overlaps_box(Vec3 a, Vec3 b, Vec3 c, const Vec3 &centre, const Vec3 &half) {
    a = a - centre; b = b - centre; c = c - centre;
    const double av[3] = {a.x, a.y, a.z}, bv[3] = {b.x, b.y, b.z}, cv[3] = {c.x, c.y, c.z}, hv[3] = {half.x, half.y, half.z};
    for (int axis = 0; axis < 3; ++axis)
        if (std::min({av[axis], bv[axis], cv[axis]}) > hv[axis] || std::max({av[axis], bv[axis], cv[axis]}) < -hv[axis]) return false;
    const Vec3 edges[3] = {b - a, c - b, a - c};
    const Vec3 units[3] = {{1.0, 0.0, 0.0}, {0.0, 1.0, 0.0}, {0.0, 0.0, 1.0}};
    for (const Vec3 &edge : edges) {
        for (const Vec3 &unit : units) {
            const Vec3 test = cross(unit, edge);
            if (dot(test, test) < 1e-18) continue;
            const double pa = dot(a, test), pb = dot(b, test), pc = dot(c, test);
            const double radius = half.x * std::abs(test.x) + half.y * std::abs(test.y) + half.z * std::abs(test.z);
            if (std::min({pa, pb, pc}) > radius || std::max({pa, pb, pc}) < -radius) return false;
        }
    }
    const Vec3 normal = cross(b - a, c - a);
    const double radius = half.x * std::abs(normal.x) + half.y * std::abs(normal.y) + half.z * std::abs(normal.z);
    return std::abs(dot(normal, a)) <= radius;
}

/** Godot 4.7.2 SeparatorAxisTest::test_axis for the axis-aligned box (centre,
 * half, margin) against a hull's corners, no margin on the hull. */
struct BoxHullSeparator {
    Vec3 centre, half;
    const Vec3 *points;
    const std::size_t *corners;
    std::size_t corner_count;
    double margin;
    double best_depth = 1e15;
    Vec3 best_axis;
    bool test(Vec3 axis) {
        if (std::abs(axis.x) < 1e-5 && std::abs(axis.y) < 1e-5 && std::abs(axis.z) < 1e-5) axis = {0.0, 1.0, 0.0};
        const double box_centre = dot(centre, axis);
        const double box_reach = std::abs(axis.x) * half.x + std::abs(axis.y) * half.y + std::abs(axis.z) * half.z;
        const double min_a = box_centre - box_reach - margin, max_a = box_centre + box_reach + margin;
        double min_b = std::numeric_limits<double>::infinity(), max_b = -std::numeric_limits<double>::infinity();
        for (std::size_t i = 0; i < corner_count; ++i) {
            const double d = dot(points[corners[i]], axis);
            min_b = std::min(min_b, d);
            max_b = std::max(max_b, d);
        }
        min_b -= (max_a - min_a) * 0.5;
        max_b += (max_a - min_a) * 0.5;
        min_b -= (min_a + max_a) * 0.5;
        max_b -= (min_a + max_a) * 0.5;
        if (min_b > 0.0 || max_b < 0.0) return false;
        if (min_b < 0.0) min_b = -min_b;
        if (max_b < min_b) {
            if (max_b < best_depth) { best_depth = max_b; best_axis = axis; }
        } else if (min_b < best_depth) {
            best_depth = min_b; best_axis = neg(axis);
        }
        return true;
    }
};

/** SA first_overlap_time: first time t in [0, 1] at which the box (half
 * extents @p half, centred on the origin at t = 0) moving by @p path overlaps
 * triangle a, b, c by more than @p skin on every separating axis; 0 when it
 * already does, negative when it never does. */
double first_overlap_time(const Vec3 &a, const Vec3 &b, const Vec3 &c, const Vec3 &half, const Vec3 &path, double skin) {
    const Vec3 edges[3] = {b - a, c - b, a - c};
    Vec3 axes[13];
    int count = 0;
    axes[count++] = {1.0, 0.0, 0.0};
    axes[count++] = {0.0, 1.0, 0.0};
    axes[count++] = {0.0, 0.0, 1.0};
    axes[count++] = cross(edges[0], edges[1]);
    for (const Vec3 &edge : edges) {
        axes[count++] = cross(Vec3{1.0, 0.0, 0.0}, edge);
        axes[count++] = cross(Vec3{0.0, 1.0, 0.0}, edge);
        axes[count++] = cross(Vec3{0.0, 0.0, 1.0}, edge);
    }
    double enter = -INFINITY, leave = INFINITY;
    for (int i = 0; i < count; ++i) {
        const Vec3 &axis = axes[i];
        const double axis_length = length(axis);
        if (axis_length < 1e-12) continue;
        const double pa = dot(a, axis), pb = dot(b, axis), pc = dot(c, axis);
        const double margin = skin * axis_length;
        const double reach = half.x * std::abs(axis.x) + half.y * std::abs(axis.y) + half.z * std::abs(axis.z) - margin;
        const double low = std::min({pa, pb, pc}) - reach, high = std::max({pa, pb, pc}) + reach;
        const double speed = dot(path, axis);
        if (std::abs(speed) < 1e-12 * axis_length) {
            if (low >= 0.0 || high <= 0.0) return -1.0;
            continue;
        }
        double t0 = low / speed, t1 = high / speed;
        if (t0 > t1) std::swap(t0, t1);
        enter = std::max(enter, t0);
        leave = std::min(leave, t1);
        if (enter >= leave) return -1.0;
    }
    if (leave <= 0.0 || enter > 1.0) return -1.0;
    return std::max(enter, 0.0);
}

/** Godot 4.7.2 cast_motion's eight bisection steps for one shape, with the
 * collision test "the box swept to this fraction touches the hull", which holds
 * exactly from @p touch on. Single precision, as real_t is in the build SA runs. */
void bisect_contact(double touch, float &safe, float &unsafe) {
    float low = 0.0f, hi = 1.0f, coeff = 0.5f;
    for (int j = 0; j < StaticGeometry::hull_cast_steps; ++j) {
        const float fraction = low + (hi - low) * coeff;
        if (static_cast<double>(fraction) >= touch) {
            hi = fraction;
            coeff = (j == 0 || low > 0.0f) ? 0.5f : 0.25f;
        } else {
            low = fraction;
            coeff = (j == 0 || hi < 1.0f) ? 0.5f : 0.75f;
        }
    }
    safe = low;
    unsafe = hi;
}

}  // namespace

ActorBox ActorBox::from_body(double bottom, double top, double radius) {
    return ActorBox{{radius, (top - bottom) * 0.5, radius}, (bottom + top) * 0.5};
}

StaticGeometry::StaticGeometry(double cell_size)
    : cell_size_(std::isfinite(cell_size) && cell_size > 0.0 ? cell_size : default_cell_size) {}

std::int32_t StaticGeometry::add_object(std::string id) {
    if (built_ || objects_.size() >= static_cast<std::size_t>(std::numeric_limits<std::int32_t>::max())) return no_object;
    Object object;
    object.id = std::move(id);
    objects_.push_back(std::move(object));
    return static_cast<std::int32_t>(objects_.size() - 1);
}

bool StaticGeometry::add_hull(std::int32_t object, const std::vector<Vec3> &points) {
    if (built_ || object < 0 || static_cast<std::size_t>(object) >= objects_.size() || points.empty()) return false;
    Object &owner = objects_[object];
    if (owner.kind == Kind::Mesh) return false;
    for (const Vec3 &p : points) if (!finite(p)) return false;
    Hull hull;
    hull.object = object;
    hull.first = points_.size();
    hull.count = points.size();
    hull.min = hull.max = points.front();
    for (const Vec3 &p : points) { hull.min = vmin(hull.min, p); hull.max = vmax(hull.max, p); }
    points_.insert(points_.end(), points.begin(), points.end());
    owner.kind = Kind::Hulls;
    owner.items.push_back(static_cast<std::int32_t>(hulls_.size()));
    hulls_.push_back(hull);
    return true;
}

bool StaticGeometry::add_triangle(std::int32_t object, Vec3 a, Vec3 b, Vec3 c, bool backface_collision) {
    if (built_ || object < 0 || static_cast<std::size_t>(object) >= objects_.size()) return false;
    Object &owner = objects_[object];
    if (owner.kind == Kind::Hulls || !finite(a) || !finite(b) || !finite(c)) return false;
    const Vec3 area = cross(b - a, c - a);
    if (dot(area, area) < degenerate_triangle_squared) return false;
    Triangle triangle;
    triangle.object = object;
    triangle.a = a; triangle.b = b; triangle.c = c;
    triangle.normal = normalized(cross(a - c, a - b));
    triangle.min = vmin(vmin(a, b), c);
    triangle.max = vmax(vmax(a, b), c);
    triangle.backface_collision = backface_collision;
    owner.kind = Kind::Mesh;
    owner.items.push_back(static_cast<std::int32_t>(triangles_.size()));
    triangles_.push_back(triangle);
    return true;
}

void StaticGeometry::build_hull_features(Hull &hull) {
    const Vec3 *p = points_.data() + hull.first;
    const std::size_t n = hull.count;
    const Vec3 extent = hull.max - hull.min;
    const double scale = std::max({1.0, extent.x, extent.y, extent.z});
    const double tol = 1e-7 * scale;
    struct Plane { Vec3 normal; double offset; };
    std::vector<Plane> planes;
    for (std::size_t i = 0; i < n; ++i)
        for (std::size_t j = i + 1; j < n; ++j)
            for (std::size_t k = j + 1; k < n; ++k) {
                Vec3 normal = cross(p[j] - p[i], p[k] - p[i]);
                const double len = length(normal);
                if (!(len > 1e-12 * scale * scale)) continue;
                normal = normal / len;
                const double offset = dot(normal, p[i]);
                bool above = false, below = false;
                for (std::size_t m = 0; m < n && !(above && below); ++m) {
                    const double s = dot(normal, p[m]) - offset;
                    if (s > tol) above = true;
                    else if (s < -tol) below = true;
                }
                if (above && below) continue;
                const auto keep = [&](Vec3 outward, double d) {
                    for (const Plane &plane : planes)
                        if (dot(plane.normal, outward) > 1.0 - 1e-12 && std::abs(plane.offset - d) <= tol) return;
                    planes.push_back({outward, d});
                };
                if (!above) keep(normal, offset);
                if (!below) keep(neg(normal), -offset);
            }
    hull.first_normal = hull_normals_.size();
    hull.first_edge = hull_edges_.size();
    hull.first_vertex = hull_vertices_.size();
    std::vector<std::pair<std::size_t, std::size_t>> edges;
    std::vector<std::size_t> corners;
    for (const Plane &plane : planes) {
        hull_normals_.push_back(plane.normal);
        // The face polygon: the 2D convex hull (monotone chain) of the points on the plane.
        const Vec3 helper = std::abs(plane.normal.x) < 0.9 ? Vec3{1.0, 0.0, 0.0} : Vec3{0.0, 1.0, 0.0};
        const Vec3 u = normalized(cross(plane.normal, helper)), w = cross(plane.normal, u);
        std::vector<std::size_t> on;
        for (std::size_t m = 0; m < n; ++m)
            if (std::abs(dot(plane.normal, p[m]) - plane.offset) <= tol) on.push_back(m);
        std::sort(on.begin(), on.end(), [&](std::size_t l, std::size_t r) {
            const double lu = dot(p[l], u), ru = dot(p[r], u);
            return lu < ru || (lu == ru && dot(p[l], w) < dot(p[r], w));
        });
        const auto turn = [&](std::size_t o, std::size_t a, std::size_t b) {
            const double au = dot(p[a] - p[o], u), aw = dot(p[a] - p[o], w), bu = dot(p[b] - p[o], u), bw = dot(p[b] - p[o], w);
            return au * bw - aw * bu;
        };
        std::vector<std::size_t> ring(2 * on.size());
        std::size_t count = 0;
        for (std::size_t m = 0; m < on.size(); ++m) {
            while (count >= 2 && turn(ring[count - 2], ring[count - 1], on[m]) <= tol * tol) --count;
            ring[count++] = on[m];
        }
        for (std::size_t m = on.size() - 1, lower = count + 1; m-- > 0;) {
            while (count >= lower && turn(ring[count - 2], ring[count - 1], on[m]) <= tol * tol) --count;
            ring[count++] = on[m];
        }
        if (count > 1) --count;  // the last point repeats the first
        for (std::size_t m = 0; m < count; ++m) {
            const std::size_t a = ring[m], b = ring[(m + 1) % count];
            if (a == b || p[a] == p[b]) continue;
            edges.emplace_back(std::min(a, b), std::max(a, b));
            corners.push_back(a);
        }
    }
    if (planes.empty() && n > 0) {
        // No face: a segment or a point. Keep the two points farthest apart.
        std::size_t a = 0, b = 0;
        double best = -1.0;
        for (std::size_t i = 0; i < n; ++i)
            for (std::size_t j = i + 1; j < n; ++j) {
                const Vec3 d = p[j] - p[i];
                if (dot(d, d) > best) { best = dot(d, d); a = i; b = j; }
            }
        corners.push_back(a);
        if (best > 0.0) { corners.push_back(b); edges.emplace_back(a, b); }
    }
    std::sort(edges.begin(), edges.end());
    edges.erase(std::unique(edges.begin(), edges.end()), edges.end());
    std::sort(corners.begin(), corners.end());
    corners.erase(std::unique(corners.begin(), corners.end()), corners.end());
    for (const auto &edge : edges) hull_edges_.emplace_back(hull.first + edge.first, hull.first + edge.second);
    for (const std::size_t corner : corners) hull_vertices_.push_back(hull.first + corner);
    hull.normal_count = hull_normals_.size() - hull.first_normal;
    hull.edge_count = hull_edges_.size() - hull.first_edge;
    hull.vertex_count = hull_vertices_.size() - hull.first_vertex;
}

bool StaticGeometry::hull_rest(const Hull &hull, Vec3 centre, Vec3 half, double margin, double &depth, Vec3 &axis) const {
    // Godot 4.7.2 _collision_box_convex_polygon<true>: box faces, hull faces, box edges x hull edges, then the margin axes.
    BoxHullSeparator separator{centre, half, points_.data(), hull_vertices_.data() + hull.first_vertex, hull.vertex_count, margin, 1e15, Vec3{}};
    const Vec3 units[3] = {{1.0, 0.0, 0.0}, {0.0, 1.0, 0.0}, {0.0, 0.0, 1.0}};
    for (const Vec3 &unit : units)
        if (!separator.test(unit)) return false;
    for (std::size_t i = 0; i < hull.normal_count; ++i)
        if (!separator.test(hull_normals_[hull.first_normal + i])) return false;
    for (const Vec3 &unit : units)
        for (std::size_t e = 0; e < hull.edge_count; ++e) {
            const auto &edge = hull_edges_[hull.first_edge + e];
            if (!separator.test(normalized(cross(unit, points_[edge.first] - points_[edge.second])))) return false;
        }
    for (std::size_t v = 0; v < hull.vertex_count; ++v) {
        const Vec3 vertex = points_[hull_vertices_[hull.first_vertex + v]];
        const Vec3 ab = vertex - centre;
        const Vec3 support_a = centre + Vec3{ab.x < 0.0 ? -half.x : half.x, ab.y < 0.0 ? -half.y : half.y, ab.z < 0.0 ? -half.z : half.z};
        const Vec3 axis_ab = support_a - vertex;
        if (!separator.test(normalized(axis_ab))) return false;
        for (const Vec3 &unit : units)
            if (!separator.test(normalized(cross(cross(axis_ab, unit), unit)))) return false;
    }
    for (int i = 0; i < 2; ++i)
        for (int j = 0; j < 2; ++j)
            for (int k = 0; k < 2; ++k) {
                const Vec3 point = centre + Vec3{half.x * (i * 2 - 1), half.y * (j * 2 - 1), half.z * (k * 2 - 1)};
                for (std::size_t e = 0; e < hull.edge_count; ++e) {
                    const auto &edge = hull_edges_[hull.first_edge + e];
                    const Vec3 p2 = points_[edge.second];
                    const Vec3 n = p2 - points_[edge.first];
                    if (!separator.test(normalized(cross(cross(point - p2, n), n)))) return false;
                }
            }
    if (separator.best_axis == Vec3{}) return false;
    depth = separator.best_depth;
    axis = separator.best_axis;
    return true;
}

std::int64_t StaticGeometry::cell_of(double value) const {
    return static_cast<std::int64_t>(std::floor(value / cell_size_));
}

std::int64_t StaticGeometry::cell_key(std::int64_t ix, std::int64_t iz) const {
    return static_cast<std::int64_t>((static_cast<std::uint64_t>(ix) << 32) ^ (static_cast<std::uint64_t>(iz) & 0xffffffffULL));
}

void StaticGeometry::build() {
    if (built_) return;
    built_ = true;
    std::vector<std::int32_t> order(objects_.size());
    for (std::size_t i = 0; i < order.size(); ++i) order[i] = static_cast<std::int32_t>(i);
    std::stable_sort(order.begin(), order.end(), [this](std::int32_t l, std::int32_t r) { return objects_[l].id < objects_[r].id; });
    for (std::size_t i = 0; i < order.size(); ++i) objects_[order[i]].rank = static_cast<std::int32_t>(i);
    for (Hull &hull : hulls_) build_hull_features(hull);
    for (std::size_t index = 0; index < objects_.size(); ++index) {
        Object &object = objects_[index];
        if (object.items.empty()) continue;
        bool first = true;
        for (const std::int32_t item : object.items) {
            const Vec3 lo = object.kind == Kind::Hulls ? hulls_[item].min : triangles_[item].min;
            const Vec3 hi = object.kind == Kind::Hulls ? hulls_[item].max : triangles_[item].max;
            object.min = first ? lo : vmin(object.min, lo);
            object.max = first ? hi : vmax(object.max, hi);
            first = false;
        }
        for (std::int64_t ix = cell_of(object.min.x); ix <= cell_of(object.max.x); ++ix)
            for (std::int64_t iz = cell_of(object.min.z); iz <= cell_of(object.max.z); ++iz)
                cells_[cell_key(ix, iz)].push_back(static_cast<std::int32_t>(index));
    }
}

const std::string &StaticGeometry::object_id(std::int32_t object) const {
    static const std::string empty;
    return object >= 0 && static_cast<std::size_t>(object) < objects_.size() ? objects_[object].id : empty;
}

bool StaticGeometry::better(std::int32_t object, std::int32_t best) const {
    return best == no_object || objects_[object].rank < objects_[best].rank;
}

std::vector<std::int32_t> StaticGeometry::candidates(Vec3 low, Vec3 high, GeometryQueryStats *stats) const {
    std::vector<std::int32_t> found;
    if (!built_) return found;
    for (std::int64_t ix = cell_of(low.x); ix <= cell_of(high.x); ++ix) {
        for (std::int64_t iz = cell_of(low.z); iz <= cell_of(high.z); ++iz) {
            if (stats) ++stats->cells;
            const auto cell = cells_.find(cell_key(ix, iz));
            if (cell != cells_.end()) found.insert(found.end(), cell->second.begin(), cell->second.end());
        }
    }
    std::sort(found.begin(), found.end(), [this](std::int32_t l, std::int32_t r) { return objects_[l].rank < objects_[r].rank; });
    found.erase(std::unique(found.begin(), found.end()), found.end());
    std::vector<std::int32_t> kept;
    kept.reserve(found.size());
    for (const std::int32_t object : found) {
        if (stats) ++stats->objects;
        if (bounds_meet(objects_[object].min, objects_[object].max, low, high)) kept.push_back(object);
    }
    return kept;
}

bool StaticGeometry::hull_overlaps(const Hull &hull, Vec3 centre, Vec3 half) const {
    double lambda = 0.0;
    return box_cast(points_.data() + hull.first, hull.count, centre, half, Vec3{}, lambda);
}

std::int32_t StaticGeometry::hull_at(const std::vector<std::int32_t> &objects, Vec3 centre, Vec3 half, GeometryQueryStats *stats) const {
    const Vec3 low = centre - half, high = centre + half;
    for (const std::int32_t index : objects) {  // in id order: the first hit is the smallest id
        const Object &object = objects_[index];
        if (object.kind != Kind::Hulls || !bounds_meet(object.min, object.max, low, high)) continue;
        for (const std::int32_t item : object.items) {
            if (stats) ++stats->primitives;
            const Hull &hull = hulls_[item];
            if (bounds_meet(hull.min, hull.max, low, high) && hull_overlaps(hull, centre, half)) return index;
        }
    }
    return no_object;
}

std::int32_t StaticGeometry::penetration(const ActorBox &shape, Vec3 origin, GeometryQueryStats *stats) const {
    const Vec3 half = shape.half_extents;
    const Vec3 centre = origin + Vec3{0.0, shape.centre_height, 0.0};
    const Vec3 low = centre - half, high = centre + half;
    for (const std::int32_t index : candidates(low, high, stats)) {  // id order
        const Object &object = objects_[index];
        for (const std::int32_t item : object.items) {
            if (stats) ++stats->primitives;
            if (object.kind == Kind::Hulls) {
                const Hull &hull = hulls_[item];
                if (bounds_meet(hull.min, hull.max, low, high) && hull_overlaps(hull, centre, half)) return index;
            } else {
                const Triangle &tri = triangles_[item];
                if (bounds_meet(tri.min, tri.max, low, high) && box_overlaps_face(centre, half, tri.a, tri.b, tri.c, tri.backface_collision)) return index;
            }
        }
    }
    return no_object;
}

SurfaceHit StaticGeometry::top_below(double x, double z, double from_y, GeometryQueryStats *stats) const {
    SurfaceHit result;
    if (!std::isfinite(x) || !std::isfinite(z) || !std::isfinite(from_y)) return result;
    double start = from_y + floor_ray_lift;
    const Vec3 low{x, floor_ray_end_y, z}, high{x, std::max(start, floor_ray_end_y), z};
    const std::vector<std::int32_t> objects = candidates(low, high, stats);  // id order

    // Hull tops on the line: they do not depend on where a ray starts.
    struct Top { std::int32_t object; double y; };
    std::vector<Top> tops;
    std::vector<std::int32_t> triangles;
    for (const std::int32_t index : objects) {
        const Object &object = objects_[index];
        for (const std::int32_t item : object.items) {
            if (stats) ++stats->primitives;
            if (object.kind == Kind::Hulls) {
                const Hull &hull = hulls_[item];
                if (x < hull.min.x || x > hull.max.x || z < hull.min.z || z > hull.max.z) continue;
                const Vec3 from{x, hull.max.y + 1.0, z};
                const Vec3 motion{0.0, hull.min.y - 1.0 - from.y, 0.0};
                double lambda = 0.0;
                if (box_cast(points_.data() + hull.first, hull.count, from, Vec3{}, motion, lambda))
                    tops.push_back({index, from.y + motion.y * lambda});
            } else {
                const Triangle &tri = triangles_[item];
                if (x < tri.min.x || x > tri.max.x || z < tri.min.z || z > tri.max.z) continue;
                triangles.push_back(item);
            }
        }
    }

    for (int cast = 0; cast < floor_ray_max_recasts; ++cast) {
        const double span = start - floor_ray_end_y;
        if (!(span > 0.0)) return result;
        bool hit = false;
        double best_y = 0.0;
        std::int32_t best_object = no_object;
        const auto offer = [&](double y, std::int32_t object) {
            // Godot keeps the smallest distance along the ray with a strict <; ties go to the smallest id here.
            if (!hit || y > best_y || (y == best_y && better(object, best_object))) { hit = true; best_y = y; best_object = object; }
        };
        for (const Top &top : tops) {
            // At or above the top, with the hit past ray_epsilon of the segment; inside or below the hull, ignored.
            if (top.y > start) continue;
            const double t = (start - top.y) / span;
            if (t > ray_epsilon && t <= 1.0) offer(top.y, top.object);
        }
        const Vec3 from{x, start, z};
        const Vec3 rel{0.0, -span, 0.0};
        for (const std::int32_t item : triangles) {
            const Triangle &tri = triangles_[item];
            // Geometry3D::segment_intersects_triangle (Godot 4.7.2 core/math/geometry_3d.h).
            const Vec3 e1 = tri.b - tri.a, e2 = tri.c - tri.a;
            const Vec3 h = cross(rel, e2);
            const double a = dot(e1, h);
            if (std::abs(a) < ray_epsilon) continue;
            const double f = 1.0 / a;
            const Vec3 s = from - tri.a;
            const double u = f * dot(s, h);
            if (u < 0.0 || u > 1.0) continue;
            const Vec3 q = cross(s, e1);
            const double v = f * dot(rel, q);
            if (v < 0.0 || u + v > 1.0) continue;
            const double t = f * dot(e2, q);
            if (!(t > ray_epsilon && t <= 1.0)) continue;
            // GodotFaceShape3D::intersect_segment: a face turned away from the ray needs backface collision.
            if (dot(tri.normal, rel) > 0.0 && !tri.backface_collision) continue;
            offer(start + rel.y * t, tri.object);
        }
        if (!hit) return result;
        if (best_y <= from_y) {
            result.found = true;
            result.object = best_object;
            result.y = best_y;
            return result;
        }
        start = best_y - floor_ray_recast_step;
    }
    return result;
}

ContactSurface StaticGeometry::find_contact(const ActorBox &shape, Vec3 origin, GeometryQueryStats *stats) const {
    ContactSurface result;
    // SA find_contact: the body box extended down by CONTACT_DISTANCE, its top kept.
    const double bottom = origin.y + shape.centre_height - shape.half_extents.y - contact_distance;
    const double top = origin.y + shape.centre_height + shape.half_extents.y;
    const Vec3 centre{origin.x, (bottom + top) * 0.5, origin.z};
    const Vec3 half{shape.half_extents.x, (top - bottom) * 0.5, shape.half_extents.z};
    const Vec3 low = centre - half, high = centre + half;
    const Vec3 grow{rest_margin, rest_margin, rest_margin};
    const Vec3 rest_low = low - grow, rest_high = high + grow;
    const std::vector<std::int32_t> objects = candidates(rest_low, rest_high, stats);  // id order

    // SA better_contact: the largest normal y, then the smaller object id, then the earlier offer.
    const auto offer = [&](const Vec3 &normal, std::int32_t object) {
        if (!result.found || normal.y > result.normal.y || (normal.y == result.normal.y && better(object, result.object))) {
            result.found = true;
            result.object = object;
            result.normal = normal;
        }
    };

    bool convex = false;
    for (const std::int32_t index : objects) {
        const Object &object = objects_[index];
        if (!bounds_meet(object.min, object.max, low, high)) continue;
        if (object.kind == Kind::Hulls) {
            for (std::size_t i = 0; !convex && i < object.items.size(); ++i) {
                if (stats) ++stats->primitives;
                const Hull &hull = hulls_[object.items[i]];
                convex = bounds_meet(hull.min, hull.max, low, high) && hull_overlaps(hull, centre, half);
            }
            continue;
        }
        // Listed by intersect_shape: one triangle overlaps by Godot's box-face test, backface rule included.
        bool listed = false;
        for (std::size_t i = 0; !listed && i < object.items.size(); ++i) {
            if (stats) ++stats->primitives;
            const Triangle &tri = triangles_[object.items[i]];
            listed = bounds_meet(tri.min, tri.max, low, high) && box_overlaps_face(centre, half, tri.a, tri.b, tri.c, tri.backface_collision);
        }
        if (!listed) continue;
        for (const std::int32_t item : object.items) {
            const Triangle &tri = triangles_[item];
            if (!sa_triangle_overlaps_box(tri.a, tri.b, tri.c, centre, half)) continue;
            Vec3 face = cross(tri.b - tri.a, tri.c - tri.a);
            if (dot(face, face) < degenerate_triangle_squared) continue;
            face = normalized(face);
            if (dot(face, centre - tri.a) < 0.0) face = neg(face);
            offer(face, index);
        }
    }
    if (!convex) return result;

    // Godot get_rest_info over every shape in reach: the deepest contact, strict >, in id order.
    double best_depth = 0.0;
    std::int32_t best_object = no_object;
    bool best_is_hull = false;
    Vec3 best_axis;
    for (const std::int32_t index : objects) {
        const Object &object = objects_[index];
        for (const std::int32_t item : object.items) {
            if (stats) ++stats->primitives;
            double depth = 0.0;
            Vec3 axis;
            if (object.kind == Kind::Hulls) {
                const Hull &hull = hulls_[item];
                if (!bounds_meet(hull.min, hull.max, rest_low, rest_high) || !hull_rest(hull, centre, half, rest_margin, depth, axis)) continue;
            } else {
                const Triangle &tri = triangles_[item];
                if (!bounds_meet(tri.min, tri.max, rest_low, rest_high) ||
                    !box_face_rest(centre, half, tri.a, tri.b, tri.c, tri.backface_collision, rest_margin, depth, axis)) continue;
            }
            if (depth > best_depth) {
                best_depth = depth;
                best_object = index;
                best_is_hull = object.kind == Kind::Hulls;
                best_axis = axis;
            }
        }
    }
    if (best_object != no_object && best_is_hull && dot(best_axis, best_axis) > 1e-12) offer(normalized(best_axis), best_object);
    return result;
}

SweepContact StaticGeometry::sweep_to_contact(const ActorBox &shape, Vec3 origin, Vec3 displacement, GeometryQueryStats *stats) const {
    SweepContact result;
    result.contact = origin;
    const Vec3 half = shape.half_extents;
    const Vec3 lift{0.0, shape.centre_height, 0.0};
    const Vec3 start = origin + lift;
    const Vec3 &path = displacement;
    if (dot(path, path) < zero_motion_squared) {
        const Vec3 end = origin + displacement + lift;
        const std::int32_t hull = hull_at(candidates(end - half, end + half, stats), end, half, stats);
        if (hull != no_object) { result.blocked = true; result.object = hull; }
        return result;
    }
    const Vec3 margin{reach_margin, reach_margin, reach_margin};
    const Vec3 low = vmin(start, start + path) - half - margin;
    const Vec3 high = vmax(start, start + path) + half + margin;
    const std::vector<std::int32_t> objects = candidates(low, high, stats);
    const double path_length = length(path);

    // Hulls: two-sided (SA hull_sweep).
    double best = INFINITY;
    bool hull_considered = false;
    for (const std::int32_t index : objects) hull_considered = hull_considered || objects_[index].kind == Kind::Hulls;
    if (hull_considered) {
        const Vec3 end = start + path;
        bool decided = false;
        if (hull_at(objects, start, half, stats) != no_object) {
            const std::int32_t at_end = hull_at(objects, end, half, stats);
            if (at_end != no_object) {
                result.blocked = true; result.object = at_end; result.t = 0.0; best = 0.0;
                decided = true;
            }
        }
        if (!decided) {
            float best_safe = 1.0f, best_unsafe = 1.0f;
            for (const std::int32_t index : objects) {
                const Object &object = objects_[index];
                if (object.kind != Kind::Hulls) continue;
                for (const std::int32_t item : object.items) {
                    if (stats) ++stats->primitives;
                    const Hull &hull = hulls_[item];
                    if (!bounds_meet(hull.min, hull.max, low, high)) continue;
                    const Vec3 *points = points_.data() + hull.first;
                    double touch = 0.0;
                    if (!box_cast(points, hull.count, start, half, path, touch)) continue;  // never met
                    if (hull_overlaps(hull, start, half)) continue;                        // started inside: ignored
                    float safe = 0.0f, unsafe = 0.0f;
                    bisect_contact(touch, safe, unsafe);
                    if (safe < best_safe) { best_safe = safe; best_unsafe = unsafe; }
                }
            }
            if (best_unsafe < 1.0f) {
                const double probe_t = std::min(1.0, static_cast<double>(best_unsafe) + contact_probe_distance / path_length);
                std::int32_t blocker = hull_at(objects, start + path * probe_t, half, stats);
                if (blocker == no_object) blocker = hull_at(objects, end, half, stats);
                result.blocked = true;
                result.object = blocker;
                result.t = static_cast<double>(best_safe);
                best = result.t;
            }
        }
    }

    // Mesh triangles: one-sided against the motion (ExtrudedPolyList::end 0x40fa50).
    const Vec3 reach_centre = (low + high) * 0.5, reach_half = (high - low) * 0.5;
    double mesh_t = INFINITY;
    std::int32_t mesh_object = no_object;
    for (const std::int32_t index : objects) {
        const Object &object = objects_[index];
        if (object.kind != Kind::Mesh) continue;
        double object_t = INFINITY;
        bool listed = false;  // a triangle of this object overlaps the reach box (SA's reach intersect_shape)
        for (const std::int32_t item : object.items) {
            if (stats) ++stats->primitives;
            const Triangle &tri = triangles_[item];
            if (!bounds_meet(tri.min, tri.max, low, high)) continue;
            if (dot(tri.normal, path) > 0.0) continue;
            const double t = first_overlap_time(tri.a - start, tri.b - start, tri.c - start, half, path, contact_skin);
            if (t < 0.0) continue;
            // The swept box overlaps this triangle, so it lies in the reach box: with backface collision it lists the object.
            listed = listed || tri.backface_collision;
            object_t = std::min(object_t, t);
        }
        if (!(object_t < INFINITY)) continue;
        for (std::size_t i = 0; !listed && i < object.items.size(); ++i) {
            const Triangle &tri = triangles_[object.items[i]];
            listed = bounds_meet(tri.min, tri.max, low, high) &&
                     box_overlaps_face(reach_centre, reach_half, tri.a, tri.b, tri.c, tri.backface_collision);
        }
        if (!listed) continue;
        if (object_t < mesh_t || (object_t == mesh_t && better(index, mesh_object))) { mesh_t = object_t; mesh_object = index; }
    }
    if (mesh_object != no_object) {
        const double safe_t = std::max(0.0, mesh_t - contact_skin / path_length);
        if (!result.blocked || safe_t < best) {
            result.blocked = true;
            result.object = mesh_object;
            result.t = safe_t;
        }
    }
    if (result.blocked) result.contact = origin + path * result.t;
    return result;
}

}  // namespace native_core
