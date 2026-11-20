#include "native_core/shadow_volume_bsp.hpp"

#include <cmath>

namespace native_core {
namespace {

constexpr double plane_epsilon = 0.004999999888241291;  // the float 0.005 at 0x7532c8, negated at 0x7532c4
constexpr double volume_reach = 10.0;                    // 0x755748

double side_of(const ShadowPoint &p, const ShadowPlane &pl) {
    return static_cast<double>(p.z) * pl.normal[2] + static_cast<double>(p.y) * pl.normal[1] + static_cast<double>(p.x) * pl.normal[0] + pl.distance;
}

/// Per vertex 1 front (>= +eps), -1 back (<= -eps), 0 on the plane: the three-way test of 0x5d9a00.
int vertex_class(const ShadowPoint &p, const ShadowPlane &pl) {
    const double v = side_of(p, pl);
    if (v >= plane_epsilon) return 1;
    return v <= -plane_epsilon ? -1 : 0;
}

/// PlaneF::intersect 0x434800: -(n . a + d) / (n . (b - a)), 1e20 when the dot is zero.
float intersect(const ShadowPlane &pl, const ShadowPoint &a, const ShadowPoint &b) {
    const float vx = b.x - a.x, vy = b.y - a.y, vz = b.z - a.z;
    const double dot = static_cast<double>(pl.normal[0]) * vx + static_cast<double>(pl.normal[1]) * vy + static_cast<double>(pl.normal[2]) * vz;
    if (static_cast<float>(dot) == 0.0f) return 1.0000000200408773e+20f;
    const float dist = static_cast<float>(static_cast<double>(a.x) * pl.normal[0] + static_cast<double>(a.y) * pl.normal[1] + static_cast<double>(a.z) * pl.normal[2] + pl.distance);
    return static_cast<float>(-static_cast<double>(dist) / static_cast<float>(dot));
}

/// m_point3F_interpolate (0x5ad390): from * (1 - t) + to * t.
ShadowPoint interpolate(const ShadowPoint &from, const ShadowPoint &to, float t) {
    const float inverse = 1.0f - t;
    return {static_cast<float>(static_cast<double>(from.x) * inverse + static_cast<double>(to.x) * t),
            static_cast<float>(static_cast<double>(from.y) * inverse + static_cast<double>(to.y) * t),
            static_cast<float>(static_cast<double>(from.z) * inverse + static_cast<double>(to.z) * t)};
}

} // namespace

void split_shadow_poly(const ShadowPoly &poly, const ShadowPlane &plane, ShadowPoly &front, ShadowPoly &back) {
    front = ShadowPoly{};
    back = ShadowPoly{};
    back.plane = front.plane = poly.plane;
    back.volume = front.volume = poly.volume;
    const std::size_t n = poly.vertices.size();
    std::vector<int> side(n);
    for (std::size_t i = 0; i < n; ++i) side[i] = vertex_class(poly.vertices[i], plane);
    for (std::size_t i = 0; i < n; ++i) {
        const std::size_t next = (i + 1) % n;
        const ShadowPoint &v = poly.vertices[i];
        const auto cross = [&] {
            const ShadowPoint point = interpolate(v, poly.vertices[next], intersect(plane, v, poly.vertices[next]));
            back.vertices.push_back(point);
            front.vertices.push_back(point);
        };
        if (side[i] == 0) {
            front.vertices.push_back(v);
            back.vertices.push_back(v);
        } else if (side[i] == 1) {
            front.vertices.push_back(v);
            if (side[next] == -1) cross();
        } else {
            back.vertices.push_back(v);
            if (side[next] == 1) cross();
        }
    }
}

float ShadowVolumeBsp::polygon_area(const ShadowPoly &poly) {
    const std::size_t n = poly.vertices.size();
    double sx = 0.0, sy = 0.0, sz = 0.0;
    for (std::size_t i = 0; i < n; ++i) {
        const ShadowPoint &a = poly.vertices[i], &b = poly.vertices[(i + 1) % n];
        sx += static_cast<double>(a.y) * b.z - static_cast<double>(b.y) * a.z;
        sy += static_cast<double>(b.x) * a.z - static_cast<double>(b.z) * a.x;
        sz += static_cast<double>(b.y) * a.x - static_cast<double>(a.y) * b.x;
    }
    const float dot = static_cast<float>(static_cast<double>(poly.plane.normal[2]) * static_cast<float>(sz) + static_cast<double>(static_cast<float>(sx)) * poly.plane.normal[0] +
                                         static_cast<double>(poly.plane.normal[1]) * static_cast<float>(sy));
    return static_cast<float>(static_cast<double>(dot) * (dot < 0.0f ? -0.5 : 0.5));
}

int ShadowVolumeBsp::classify(const ShadowPoly &poly, const ShadowPlane &plane) const {
    bool front = false, back = false;
    for (const ShadowPoint &p : poly.vertices) {
        const double v = side_of(p, plane);
        if (v >= plane_epsilon) {
            if (back) return 3;
            front = true;
        } else if (v <= -plane_epsilon) {
            if (front) return 3;
            back = true;
        }
    }
    if (front || back) return front ? 0 : 1;
    return 2;
}

void ShadowVolumeBsp::build_poly_volume(ShadowPoly &poly, const float light[3]) {
    std::vector<int> chain;
    const std::size_t n = poly.vertices.size();
    for (std::size_t i = 0; i < n; ++i) {
        const ShadowPoint &from = poly.vertices[i], &to = poly.vertices[(i + 1) % n];
        if (from.x == to.x && from.y == to.y && from.z == to.z) continue;
        const ShadowPoint reach{static_cast<float>(to.x + static_cast<double>(light[0]) * volume_reach), static_cast<float>(to.y + static_cast<double>(light[1]) * volume_reach),
                                static_cast<float>(to.z + static_cast<double>(light[2]) * volume_reach)};
        planes_.push_back(plane_from_points(from, to, reach));
        chain.push_back(static_cast<int>(planes_.size()) - 1);
    }
    planes_.push_back(poly.plane);
    chain.push_back(static_cast<int>(planes_.size()) - 1);
    volumes_.push_back(std::move(chain));
    poly.volume = static_cast<int>(volumes_.size()) - 1;
}

void ShadowVolumeBsp::insert_poly(ShadowPoly first) {
    struct Work {
        int owner;  // node whose child slot receives the polygon, -1 for the root
        bool back;
        ShadowPoly poly;
    };
    std::vector<Work> stack;
    stack.push_back({-1, false, std::move(first)});
    while (!stack.empty()) {
        Work w = std::move(stack.back());
        stack.pop_back();
        int &slot = w.owner < 0 ? root_ : (w.back ? nodes_[static_cast<std::size_t>(w.owner)].back : nodes_[static_cast<std::size_t>(w.owner)].front);
        if (slot < 0) {  // 0x5da7e0, empty slot: insertShadowVolume 0x5d99b0 copies the chain
            int owner = w.owner;
            bool back = w.back;
            for (int plane : volumes_[static_cast<std::size_t>(w.poly.volume)]) {
                nodes_.push_back({-1, -1, plane});
                const int created = static_cast<int>(nodes_.size()) - 1;
                int &target = owner < 0 ? root_ : (back ? nodes_[static_cast<std::size_t>(owner)].back : nodes_[static_cast<std::size_t>(owner)].front);
                target = created;
                owner = created;
                back = false;
            }
            continue;
        }
        const int node = slot;
        const ShadowPlane &plane = planes_[static_cast<std::size_t>(nodes_[static_cast<std::size_t>(node)].plane)];
        const int cls = classify(w.poly, plane);
        const auto to_front = [&](ShadowPoly p) {  // insertPolyFront 0x5da770: no front child means the polygon is already shadowed
            if (nodes_[static_cast<std::size_t>(node)].front >= 0) stack.push_back({node, false, std::move(p)});
        };
        if (cls == 0 || cls == 2) {
            to_front(std::move(w.poly));
        } else if (cls == 1) {
            stack.push_back({node, true, std::move(w.poly)});  // insertPolyBack 0x5da8e0
        } else {
            ShadowPoly front, back;
            split_shadow_poly(w.poly, plane, front, back);
            stack.push_back({node, true, std::move(back)});  // pushed first so that the front part is handled first
            to_front(std::move(front));
        }
    }
}

void ShadowVolumeBsp::query(int node, ShadowPoly poly, std::vector<ShadowPoly> &lit) const {
    while (true) {
        if (node < 0) return;  // an empty tree: the polygon is discarded
        const Node &n = nodes_[static_cast<std::size_t>(node)];
        const ShadowPlane &plane = planes_[static_cast<std::size_t>(n.plane)];
        const int cls = classify(poly, plane);
        if (cls == 0) {
            if (n.front < 0) return;  // inside a whole volume: shadowed
            node = n.front;
        } else if (cls == 1 || cls == 2) {
            if (n.back < 0) {
                lit.push_back(std::move(poly));
                return;
            }
            node = n.back;
        } else {
            ShadowPoly front, back;
            split_shadow_poly(poly, plane, front, back);
            if (n.front < 0) return;  // 0x5da150 case 3: the back part is lost with the front part
            query(n.front, std::move(front), lit);
            if (n.back < 0) {
                lit.push_back(std::move(back));
                return;
            }
            node = n.back;
            poly = std::move(back);
        }
    }
}

float ShadowVolumeBsp::lit_area(const ShadowPoly &poly) const {
    std::vector<ShadowPoly> lit;
    query(root_, poly, lit);
    // The original pushes each piece on the front of a list (0x5d92c0) and sums it recursively from the head.
    float total = 0.0f;
    for (std::size_t i = 0; i < lit.size(); ++i) total = static_cast<float>(static_cast<double>(total) + polygon_area(lit[i]));
    return total;
}

} // namespace native_core
