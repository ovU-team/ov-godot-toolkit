// Interior::castRay_r (Windows 0x588400) on a hand-built tree: the unit cube [0, 1]^3 as a solid, six face planes in a chain.
//
// Protects: the side tests with the 0.005 band (0x405f10), the four crossing cases (back to front, front to back, both on the plane, same side), the split at
//           t = -(n . s + d) / (n . (e - s)) (0x434800), the entering plane carried into the second half only, the leaf and solid bits, the normal facing the start
//           (or start - end from inside), and the fraction 0x588a10 reports.
// Truth:    hand derivation on the unit cube: the cube is the chain of its six outward face planes (+z, -z, +x, -x, +y, -y), each node's front child empty and the back
//           child the next plane, the last back child solid. The crossings are counted from the geometry below.
#include "native_core/interior_ray.hpp"

#include <cmath>
#include <cstdio>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static InteriorBsp cube(bool flipped_top) {
    InteriorBsp b;
    b.version = 13;  // leaf bit 0x8000, solid bit 0x4000
    const std::uint32_t empty = 0x8000, solid = 0x8000 | 0x4000;
    // planes: 0 +z (0,0,1) d -1; 1 -z (0,0,-1) d 0; 2 +x d -1; 3 -x d 0; 4 +y d -1; 5 -y d 0. The top may be stored negated with the flip bit.
    const float planes[6][4] = {{0, 0, 1, -1}, {0, 0, -1, 0}, {1, 0, 0, -1}, {-1, 0, 0, 0}, {0, 1, 0, -1}, {0, -1, 0, 0}};
    for (int i = 0; i < 6; ++i) {
        float p[4] = {planes[i][0], planes[i][1], planes[i][2], planes[i][3]};
        std::uint32_t word = static_cast<std::uint32_t>(i);
        if (i == 0 && flipped_top) { for (float &v : p) v = -v; word |= 0x8000; }
        for (float v : p) b.planes.push_back(v);
        b.plane_word.push_back(word);
        b.front.push_back(empty);
        b.back.push_back(i == 5 ? solid : static_cast<std::uint32_t>(i + 1));
    }
    return b;
}

int main() {
    for (const bool flipped : {false, true}) {
        const InteriorBsp b = cube(flipped);
        InteriorRayHit h;
        // From above, straight down through the top: the segment crosses z = 1 at t = (3 - 1) / 4 = 0.5; the hit is (0.5, 0.5, 1) with the top's normal (0, 0, 1).
        {
            const float s[3] = {0.5f, 0.5f, 3}, e[3] = {0.5f, 0.5f, -1};
            CHECK(interior_cast(b, s, e, h, true), "down through the top must hit (flipped %d)", flipped);
            CHECK(std::fabs(h.t - 0.5) < 1e-6 && h.point[2] == 1.0f && h.normal[2] == 1.0f && h.normal[0] == 0.0f, "top hit t %.6f point z %.4f normal (%g %g %g)", h.t, h.point[2], h.normal[0], h.normal[1], h.normal[2]);
        }
        // From the side along +x at y = z = 0.5 from x = -1 to 3: enters at x = 0, t = 1 / 4, normal (-1, 0, 0).
        {
            const float s[3] = {-1, 0.5f, 0.5f}, e[3] = {3, 0.5f, 0.5f};
            CHECK(interior_cast(b, s, e, h, true) && std::fabs(h.t - 0.25) < 1e-6 && h.point[0] == 0.0f && h.normal[0] == -1.0f && h.normal[1] == 0.0f, "side hit t %.6f x %.4f normal x %g", h.t, h.point[0], h.normal[0]);
        }
        // Starting inside solid: the hit is the start, t = 0, the normal start - end normalised: (0, 0, -1) for a segment going up.
        {
            const float s[3] = {0.5f, 0.5f, 0.5f}, e[3] = {0.5f, 0.5f, 5};
            CHECK(interior_cast(b, s, e, h, true) && h.t == 0.0 && h.point[2] == 0.5f && h.normal[2] == -1.0f, "inside start: t %.6f normal z %g", h.t, h.normal[2]);
        }
        // A slanted entry through the -x face: (-1, .5, .25) -> (3, .5, .75) crosses x = 0 at t = 1/4, z = .375; the normal is the face's (-1, 0, 0), not the segment's direction
        // (the plane carried into the second half is the -x plane's own, 0x588400 passes *puVar10 there).
        {
            const float s[3] = {-1, 0.5f, 0.25f}, e[3] = {3, 0.5f, 0.75f};
            CHECK(interior_cast(b, s, e, h, true) && std::fabs(h.t - 0.25) < 1e-6 && std::fabs(h.point[2] - 0.375f) < 1e-6 && h.normal[0] == -1.0f && h.normal[1] == 0.0f && h.normal[2] == 0.0f,
                  "slanted entry: t %.6f z %.4f normal (%g %g %g)", h.t, h.point[2], h.normal[0], h.normal[1], h.normal[2]);
        }
        // The 0.005 band: 0.1 above the top is in front, 0.1 below behind (a band of 0.5 would call both on the plane): (.5, .5, 1.1) -> (.5, .5, .9) crosses at t = 1/2.
        {
            const float s[3] = {0.5f, 0.5f, 1.1f}, e[3] = {0.5f, 0.5f, 0.9f};
            CHECK(interior_cast(b, s, e, h, true) && std::fabs(h.t - 0.5) < 1e-5 && std::fabs(h.point[2] - 1.0f) < 1e-5f, "0.1 above the plane is in front: t %.6f z %.4f", h.t, h.point[2]);
        }
        // On the top plane but outside the cube (x = 2): the back chain ends in an empty leaf, and a leaf on the front ends the search with no hit.
        {
            const float s[3] = {2, 0.5f, 1.001f}, e[3] = {2, 0.5f, 1.001f};
            CHECK(!interior_cast(b, s, e, h, true), "an on-plane segment outside the cube must miss");
        }
        // Beside the cube (x = 2 going up) and a segment that stops above it (z from 3 to 1.5) miss.
        {
            const float a[3] = {2, 0.5f, 0.5f}, b2[3] = {2, 0.5f, 5}, c[3] = {0.5f, 0.5f, 3}, d[3] = {0.5f, 0.5f, 1.5f};
            CHECK(!interior_cast(b, a, b2, h, true), "a segment beside the cube must miss");
            CHECK(!interior_cast(b, c, d, h, true), "a segment that stops above the cube must miss");
        }
        // Both ends on the top plane (z = 1 within 0.005): the back child is tried first and holds the solid, so it hits with the start as its point; the segment has no length so the normal is (0, 0, 1) and t = 0.
        {
            const float s[3] = {0.5f, 0.5f, 1.001f}, e[3] = {0.5f, 0.5f, 1.001f};
            CHECK(interior_cast(b, s, e, h, true) && h.point[2] == 1.001f && h.normal[2] == 1.0f && h.t == 0.0, "on-plane segment");
        }
    }
    // The flip bit decides the sides: the top stored negated with the flip bit gives the same hit only when the side tests flip it back.
    {
        const InteriorBsp b = cube(true);
        InteriorRayHit h;
        const float s[3] = {0.5f, 0.5f, 3}, e[3] = {0.5f, 0.5f, -1};
        CHECK(interior_cast(b, s, e, h, true) && h.point[2] == 1.0f, "flipped top, flip honoured: the hit is on the top, z = 1");
        // Hand: stored as n = (0, 0, -1), d = 1 the top has the start (z = 3) at distance -2, behind it, so the whole segment goes back, through the chain's other
        // planes (all behind) into the solid leaf with the start as the point: z = 3.
        CHECK(interior_cast(b, s, e, h, false) && h.point[2] == 3.0f, "flipped top, flip ignored: the hit moves to the start, z = 3 (got %g)", h.point[2]);
    }
    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("interior_ray_test: ok\n");
    return 0;
}
