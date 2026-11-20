#include "native_core/interior_ray.hpp"

#include <cmath>

namespace native_core {
namespace {

struct Ctx {
    const InteriorBsp &bsp;
    bool flip;
    InteriorRayHit &hit;
};

bool is_leaf(const InteriorBsp &b, std::uint32_t node) { return ((node >> (b.version < 14 ? 15 : 19)) & 1) != 0; }
bool is_solid(const InteriorBsp &b, std::uint32_t node) { return ((node >> (b.version < 14 ? 14 : 18)) & 1) != 0; }

struct Plane { float n[3]; float d; };

Plane plane_of(const InteriorBsp &b, std::uint32_t word, bool flipped) {
    const std::size_t i = (word & 0x7fff) * 4;
    Plane p{{b.planes[i], b.planes[i + 1], b.planes[i + 2]}, b.planes[i + 3]};
    if (flipped) { p.n[0] = -p.n[0]; p.n[1] = -p.n[1]; p.n[2] = -p.n[2]; p.d = -p.d; }
    return p;
}

float distance(const Plane &p, const float v[3]) { return static_cast<float>(static_cast<double>(p.n[0]) * v[0] + static_cast<double>(p.n[1]) * v[1] + static_cast<double>(p.n[2]) * v[2] + p.d); }

int side(const Plane &p, const float v[3]) {
    const float d = distance(p, v);
    if (d > 0.005f) return 1;
    if (d < -0.005f) return -1;
    return 0;
}

bool cast_r(Ctx &c, std::uint32_t node, std::uint32_t plane_word, const float s[3], const float e[3]) {
    const InteriorBsp &b = c.bsp;
    while (!is_leaf(b, node)) {
        const Plane p = plane_of(b, b.plane_word[node], c.flip && (b.plane_word[node] & 0x8000));
        const int ss = side(p, s), es = side(p, e);
        const int code = es + 4 + ss * 3;
        const std::uint32_t front = b.front[node], back = b.back[node], word = b.plane_word[node];
        switch (code) {
        case 0: case 1: case 3: node = back; break;
        case 5: case 7: case 8: node = front; break;
        case 2: case 6: {
            // 0x434800: t = -(n . s + d) / (n . (e - s)); 0x435e70: the point at t.
            const double den = static_cast<double>(p.n[0]) * (e[0] - s[0]) + static_cast<double>(p.n[1]) * (e[1] - s[1]) + static_cast<double>(p.n[2]) * (e[2] - s[2]);
            const float t = den == 0.0 ? -1.0f : static_cast<float>(-(static_cast<double>(p.n[0]) * s[0] + static_cast<double>(p.n[1]) * s[1] + static_cast<double>(p.n[2]) * s[2] + p.d) / den);
            const float ip[3] = {s[0] + (e[0] - s[0]) * t, s[1] + (e[1] - s[1]) * t, s[2] + (e[2] - s[2]) * t};
            const std::uint32_t first = code == 2 ? back : front, second = code == 2 ? front : back;
            if (cast_r(c, first, plane_word, s, ip)) return true;
            return cast_r(c, second, word, ip, e);
        }
        case 4:
            if (!is_leaf(b, back) && cast_r(c, back, plane_word, s, e)) return true;
            if (is_leaf(b, front)) return false;
            return cast_r(c, front, plane_word, s, e);
        default: return false;
        }
    }
    if (!is_solid(b, node)) return false;
    for (int k = 0; k < 3; ++k) c.hit.point[k] = s[k];
    if ((plane_word & 0xffff) == 0xffff) {
        const double d[3] = {static_cast<double>(s[0]) - e[0], static_cast<double>(s[1]) - e[1], static_cast<double>(s[2]) - e[2]};
        if (s[0] == e[0] && s[1] == e[1] && s[2] == e[2]) { c.hit.normal[0] = 0; c.hit.normal[1] = 0; c.hit.normal[2] = 1; }
        else {
            const double len = std::sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
            for (int k = 0; k < 3; ++k) c.hit.normal[k] = static_cast<float>(d[k] / len);
        }
    } else {
        const Plane p = plane_of(b, plane_word, false);
        const int es = side(p, e);
        float n[3] = {p.n[0], p.n[1], p.n[2]};
        if ((plane_word & 0x8000) == 0) { if (es == 1) for (float &v : n) v = -v; }
        else { for (float &v : n) v = -v; if (es == -1) for (float &v : n) v = -v; }
        for (int k = 0; k < 3; ++k) c.hit.normal[k] = n[k];
    }
    return true;
}

}  // namespace

bool interior_cast(const InteriorBsp &bsp, const float start[3], const float end[3], InteriorRayHit &hit, bool flip_node_planes) {
    if (bsp.plane_word.empty()) return false;
    Ctx c{bsp, flip_node_planes, hit};
    if (!cast_r(c, 0, 0xffff, start, end)) return false;
    const double d[3] = {static_cast<double>(end[0]) - start[0], static_cast<double>(end[1]) - start[1], static_cast<double>(end[2]) - start[2]};
    const double length = std::sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
    hit.t = length < 1e-6 ? 0.0 : ((hit.point[0] - start[0]) * d[0] + (hit.point[1] - start[1]) * d[1] + (hit.point[2] - start[2]) * d[2]) / length / length;
    return true;
}

}  // namespace native_core
