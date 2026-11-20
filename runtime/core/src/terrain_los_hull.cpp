#include "native_core/terrain_los_hull.hpp"

#include <cmath>

namespace native_core {
namespace {

struct V3 {
    float x, y, z;
};

V3 sub(const float *a, const float *b) { return {a[0] - b[0], a[1] - b[1], a[2] - b[2]}; }

float length_squared(const V3 &v) { return v.z * v.z + v.x * v.x + v.y * v.y; }

}  // namespace

LosHull build_los_hull(const std::vector<float> &triangles) {
    LosHull hull;
    for (std::size_t t = 0; t + 9 <= triangles.size(); t += 9) {
        const float *a = &triangles[t], *b = a + 3, *c = a + 6;
        const V3 ab = sub(b, a), ac = sub(c, a);
        V3 n{ac.y * ab.z - ab.y * ac.z, ab.x * ac.z - ac.x * ab.z, ac.x * ab.y - ac.y * ab.x};  // (c - a) x (b - a)
        if (length_squared(n) < 0.001f) {
            const V3 cb = sub(c, b), ab2 = sub(a, b);  // (a - b) x (c - b)
            n = {cb.z * ab2.y - cb.y * ab2.z, cb.x * ab2.z - ab2.x * cb.z, ab2.x * cb.y - cb.x * ab2.y};
            if (length_squared(n) < 0.001f) {
                const V3 bc = sub(b, c), ac2 = sub(a, c);  // (a - c) x (b - c)
                n = {ac2.z * bc.y - ac2.y * bc.z, ac2.x * bc.z - bc.x * ac2.z, bc.x * ac2.y - ac2.x * bc.y};  // (b - c) x (a - c)
                if (length_squared(n) < 0.001f) continue;
            }
        }
        const float squared = static_cast<float>((static_cast<double>(n.x) * n.x + static_cast<double>(n.y) * n.y) + static_cast<double>(n.z) * n.z);
        const float inverse = static_cast<float>(1.0 / static_cast<double>(static_cast<float>(std::sqrt(static_cast<double>(squared)))));
        n = {static_cast<float>(n.x * static_cast<double>(inverse)), static_cast<float>(n.y * static_cast<double>(inverse)), static_cast<float>(n.z * static_cast<double>(inverse))};
        const float k = n.y * a[1] + n.x * a[0] + n.z * a[2];
        bool duplicate = false;
        for (std::size_t i = 0; i < hull.normals.size() && !duplicate; ++i) {
            const ShadowPoint &m = hull.normals[i];
            const double dot = static_cast<double>(m.z) * n.z + static_cast<double>(n.x) * m.x + static_cast<double>(m.y) * n.y;
            duplicate = 0.99 < dot && std::fabs(static_cast<double>(k) - hull.offsets[i]) < 0.01f;
        }
        if (duplicate) continue;
        hull.normals.push_back({n.x, n.y, n.z});
        hull.offsets.push_back(k);
    }
    return hull;
}

bool los_hull_ray(const LosHull &hull, const ShadowPoint &start, const ShadowPoint &end) {
    LosHullHit unused;
    return los_hull_cast(hull, start, end, unused);
}

bool los_hull_cast(const LosHull &hull, const ShadowPoint &start, const ShadowPoint &end, LosHullHit &hit) {
    double enter = -0.01, leave = 1.01;
    bool entered = false;
    std::size_t entry = 0;
    for (std::size_t i = 0; i < hull.normals.size(); ++i) {
        const ShadowPoint &n = hull.normals[i];
        const double a = (static_cast<double>(n.z) * start.z + static_cast<double>(start.x) * n.x + static_cast<double>(n.y) * start.y) - hull.offsets[i];
        const double b = (static_cast<double>(n.z) * end.z + static_cast<double>(end.x) * n.x + static_cast<double>(n.y) * end.y) - hull.offsets[i];
        if (a * b <= 0.0) {
            if (a == 0.0 && b == 0.0) continue;
            const double t = std::fabs(a) / std::fabs(a - b);
            if (a > 0.0) {
                if (t > enter) { enter = t; entered = true; entry = i; }
            } else if (t < leave) {
                leave = t;
            }
            if (enter > leave) return false;
        } else if (a > 0.0) {
            return false;
        }
    }
    if (entered) { hit.t = enter; hit.normal = hull.normals[entry]; }
    return entered;
}

} // namespace native_core
