// The line-of-sight hull and its ray test, against hand-derived geometry.
//
// Protects: TSMesh::buildConvexHull (Windows 0x621b20 with 0x621750: plane from (c - a) x (b - a), the 0.001 degeneracy limit, the two fallback
//           edge pairs, normalisation, k = n . a, the 0.99 / 0.01 duplicate rule) and TSMesh::castRay (0x6202b0: outside start crossing into the hull
//           hits, inside start never hits, a segment wholly outside one plane misses, entry -0.01 / exit 1.01 start values).
// Truth:    a unit cube [0,1]^3 worked by hand: 12 triangles give 6 planes (coplanar pairs are duplicates), with outward normals; the segment cases
//           below are counted from the geometry. The winding is the original's: a triangle's normal (c - a) x (b - a) must point out of the solid.
#include "native_core/terrain_los_hull.hpp"

#include <cmath>
#include <cstdio>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static void tri(std::vector<float> &out, const float n[3], float ax, float ay, float az, float bx, float by, float bz, float cx, float cy, float cz) {
    // (c - a) x (b - a) must agree with the outward normal n; otherwise swap b and c.
    const float ux = cx - ax, uy = cy - ay, uz = cz - az, vx = bx - ax, vy = by - ay, vz = bz - az;
    const float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    if (nx * n[0] + ny * n[1] + nz * n[2] < 0) { std::swap(bx, cx); std::swap(by, cy); std::swap(bz, cz); }
    for (float v : {ax, ay, az, bx, by, bz, cx, cy, cz}) out.push_back(v);
}

int main() {
    std::vector<float> cube;
    const float nx[3] = {1, 0, 0}, mx[3] = {-1, 0, 0}, ny[3] = {0, 1, 0}, my[3] = {0, -1, 0}, nz[3] = {0, 0, 1}, mz[3] = {0, 0, -1};
    tri(cube, nx, 1, 0, 0, 1, 1, 0, 1, 1, 1); tri(cube, nx, 1, 0, 0, 1, 1, 1, 1, 0, 1);
    tri(cube, mx, 0, 0, 0, 0, 1, 0, 0, 1, 1); tri(cube, mx, 0, 0, 0, 0, 1, 1, 0, 0, 1);
    tri(cube, ny, 0, 1, 0, 1, 1, 0, 1, 1, 1); tri(cube, ny, 0, 1, 0, 1, 1, 1, 0, 1, 1);
    tri(cube, my, 0, 0, 0, 1, 0, 0, 1, 0, 1); tri(cube, my, 0, 0, 0, 1, 0, 1, 0, 0, 1);
    tri(cube, nz, 0, 0, 1, 1, 0, 1, 1, 1, 1); tri(cube, nz, 0, 0, 1, 1, 1, 1, 0, 1, 1);
    tri(cube, mz, 0, 0, 0, 1, 0, 0, 1, 1, 0); tri(cube, mz, 0, 0, 0, 1, 1, 0, 0, 1, 0);
    const LosHull hull = build_los_hull(cube);
    CHECK(hull.normals.size() == 6, "cube hull has %zu planes, expected 6", hull.normals.size());
    int outward = 0;
    for (std::size_t i = 0; i < hull.normals.size(); ++i) {
        const ShadowPoint &n = hull.normals[i];
        // The plane through a face: +x faces have k = 1, -x faces k = 0 (n . p = k with n = -x gives k = 0).
        const bool plus = n.x + n.y + n.z > 0;
        outward += std::fabs(std::fabs(n.x) + std::fabs(n.y) + std::fabs(n.z) - 1.0f) < 1e-5f && std::fabs(hull.offsets[i] - (plus ? 1.0f : 0.0f)) < 1e-5f;
    }
    CHECK(outward == 6, "only %d planes are unit axis planes with k = 1 (positive) or 0 (negative)", outward);

    // Degenerate triangles are dropped (collinear points), and a nearly coplanar duplicate (k differs by 0.005) is not added; 0.02 is.
    std::vector<float> odd = {0, 0, 0, 1, 0, 0, 2, 0, 0};
    CHECK(build_los_hull(odd).normals.empty(), "a collinear triangle must add no plane");
    std::vector<float> two = {0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0.005f, 0, 1, 0.005f, 1, 0, 0.005f};  // both normal +z? (c-a)x(b-a) for the first is (0,0,1)*(-1)
    CHECK(build_los_hull(two).normals.size() == 1, "a plane 0.005 away with the same normal is a duplicate: %zu planes", build_los_hull(two).normals.size());
    std::vector<float> three = {0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0.02f, 0, 1, 0.02f, 1, 0, 0.02f};
    CHECK(build_los_hull(three).normals.size() == 2, "a plane 0.02 away is new: %zu planes", build_los_hull(three).normals.size());

    // The 0.99 limit on n . n': normal (0, .0999, .995) against +z has dot .995 (duplicate); (0, .15, .9887) has dot .9887 (a new plane).
    std::vector<float> tilt = {0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0.995f, -0.0999f, 1, 0, 0};
    CHECK(build_los_hull(tilt).normals.size() == 1, "dot .995 at the same k is a duplicate: %zu planes", build_los_hull(tilt).normals.size());
    std::vector<float> steep = {0, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0.9887f, -0.15f, 1, 0, 0};
    CHECK(build_los_hull(steep).normals.size() == 2, "dot .9887 is a new plane: %zu planes", build_los_hull(steep).normals.size());

    const auto ray = [&](float sx, float sy, float sz, float ex, float ey, float ez) { return los_hull_ray(hull, {sx, sy, sz}, {ex, ey, ez}); };
    CHECK(ray(-2, 0.5f, 0.5f, 0.5f, 0.5f, 0.5f), "a segment ending inside must hit");
    CHECK(ray(-2, 0.5f, 0.5f, 3, 0.5f, 0.5f), "a segment through the cube must hit");
    CHECK(!ray(-2, 0.5f, 0.5f, -0.5f, 0.5f, 0.5f), "a segment that stops short must miss");
    CHECK(!ray(-2, 2, 0.5f, 3, 2, 0.5f), "a segment passing beside must miss");
    CHECK(!ray(0.5f, 0.5f, 0.5f, 3, 0.5f, 0.5f), "a segment starting inside never hits");
    CHECK(!ray(0.5f, 0.5f, 0.5f, 0.6f, 0.5f, 0.5f), "a segment wholly inside never hits");
    CHECK(ray(0.5f, 0.5f, 3, 0.5f, 0.5f, 0.5f), "from above into the cube must hit");
    CHECK(!ray(1.5f, 0.5f, 0.5f, 1.5f, 0.5f, 3), "a segment wholly in front of the +x plane must miss");

    // The entry fraction and plane (info t = local_2c / local_28 at 0x62043d, normal = the hull plane): hand-counted on the unit cube.
    // (-1, .5, .5) -> (3, .5, .5) crosses x = 0 after 1 of 4 units: t = 0.25 with normal (-1, 0, 0). (.5, .5, 3) -> (.5, .5, -1) crosses z = 1 after 2 of 4: t = 0.5, normal (0, 0, 1).
    {
        LosHullHit hit;
        CHECK(los_hull_cast(hull, {-1, 0.5f, 0.5f}, {3, 0.5f, 0.5f}, hit), "the cast must hit");
        CHECK(std::fabs(hit.t - 0.25) < 1e-9 && hit.normal.x == -1.0f && hit.normal.y == 0.0f && hit.normal.z == 0.0f, "entry t %.6f normal (%g %g %g)", hit.t, hit.normal.x, hit.normal.y, hit.normal.z);
        CHECK(los_hull_cast(hull, {0.5f, 0.5f, 3}, {0.5f, 0.5f, -1}, hit), "the vertical cast must hit");
        CHECK(std::fabs(hit.t - 0.5) < 1e-9 && hit.normal.z == 1.0f && hit.normal.x == 0.0f, "vertical entry t %.6f normal z %g", hit.t, hit.normal.z);
        LosHullHit untouched{7.0, {1, 2, 3}};
        CHECK(!los_hull_cast(hull, {-2, 2, 0.5f}, {3, 2, 0.5f}, untouched) && untouched.t == 7.0, "a miss leaves the hit unchanged");
    }

    if (failures) { std::printf("%d failure(s)\n", failures); return 1; }
    std::printf("terrain_los_hull_test: all checks passed\n");
    return 0;
}
