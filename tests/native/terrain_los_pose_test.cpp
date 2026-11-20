// Placement rays against line-of-sight meshes posed by their "root" sequence, and the fixed per-instance phase.
//
// Protects: that a replicator placement ray sees a line-of-sight mesh where the "root" sequence has moved it (TSStatic::castRay 0x4c0d90 poses the nodes
//           0x616a80 and moves the ray into each piece's node space 0x617260 before the hull test 0x6202b0), with linear interpolation between keyframes
//           (los_pose_offset), and that the phase of each placed shape is the same value on every run (los_phase; the recorded deviation from the original's
//           session-wide random generator 0x86c8a8).
// Truth:    (1) a unit cube moved by a three-key translation worked by hand below; (2) the firefly: the keyframes of firefly.dts as tools/lighting/export_shadow_scene.py
//           reads them from the shape file, and the hit windows of the Enchanted_Forest mushroom ray worked out by hand from those keys: the ray
//           hits only for phases 0 - 0.035, 0.343 - 0.354, 0.790 - 0.810 and 0.959 - 1.0; (3) equality of two evaluations.
//
// Usage: terrain_los_pose_test [SCENE.txt SHAPE_ID]
//   Parts 1 and 3 always run. Part 2 needs a scene written by export_shadow_scene.py for Enchanted_Forest (the LSHAPE and LANIM entries of the firefly shape,
//   given as SHAPE_ID) and prints "SKIPPED part 2" without one.
#include "los_pose.hpp"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <map>
#include <set>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static void tri(std::vector<float> &out, const float n[3], float ax, float ay, float az, float bx, float by, float bz, float cx, float cy, float cz) {
    const float ux = cx - ax, uy = cy - ay, uz = cz - az, vx = bx - ax, vy = by - ay, vz = bz - az;
    const float nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    if (nx * n[0] + ny * n[1] + nz * n[2] < 0) { std::swap(bx, cx); std::swap(by, cy); std::swap(bz, cz); }
    for (float v : {ax, ay, az, bx, by, bz, cx, cy, cz}) out.push_back(v);
}

static LosHull unit_cube() {
    std::vector<float> cube;
    const float nx[3] = {1, 0, 0}, mx[3] = {-1, 0, 0}, ny[3] = {0, 1, 0}, my[3] = {0, -1, 0}, nz[3] = {0, 0, 1}, mz[3] = {0, 0, -1};
    tri(cube, nx, 1, 0, 0, 1, 1, 0, 1, 1, 1); tri(cube, nx, 1, 0, 0, 1, 1, 1, 1, 0, 1);
    tri(cube, mx, 0, 0, 0, 0, 1, 0, 0, 1, 1); tri(cube, mx, 0, 0, 0, 0, 1, 1, 0, 0, 1);
    tri(cube, ny, 0, 1, 0, 1, 1, 0, 1, 1, 1); tri(cube, ny, 0, 1, 0, 1, 1, 1, 0, 1, 1);
    tri(cube, my, 0, 0, 0, 1, 0, 0, 1, 0, 1); tri(cube, my, 0, 0, 0, 1, 0, 1, 0, 0, 1);
    tri(cube, nz, 0, 0, 1, 1, 0, 1, 1, 1, 1); tri(cube, nz, 0, 0, 1, 1, 1, 1, 0, 1, 1);
    tri(cube, mz, 0, 0, 0, 1, 0, 0, 1, 1, 0); tri(cube, mz, 0, 0, 0, 1, 1, 0, 0, 1, 0);
    return build_los_hull(cube);
}

/** Phases in steps of 1/1000 at which the vertical segment (x, y, z from top to bottom) hits the posed hull, as [first, last] runs. */
static std::vector<std::pair<double, double>> windows(const LosHull &hull, const LosAnimation &a, float x, float y, float top, float bottom) {
    std::vector<std::pair<double, double>> runs;
    bool prev = false;
    for (int n = 0; n <= 1000; ++n) {
        LosHullHit h;
        const bool hit = los_hull_cast_posed(hull, &a, n / 1000.0, {x, y, top}, {x, y, bottom}, h) && h.t <= 1.0;
        if (hit && !prev) runs.push_back({n / 1000.0, n / 1000.0});
        if (hit) runs.back().second = n / 1000.0;
        prev = hit;
    }
    return runs;
}

int main(int argc, char **argv) {
    // Part 1. A unit cube [0,1]^3 moved along x by keys 0, 2, 0 (a cycle: key 1 at phase 1/2, linear between). Its x range is [dx, dx + 1] with dx = 4 p for p <= 1/2 and
    // 4 (1 - p) after. The vertical segment at x = 1.5, y = 0.5 crosses the cube when 0 <= 1.5 - dx <= 1, that is dx in [0.5, 1.5]: p in [0.125, 0.375] and [0.625, 0.875].
    {
        const LosHull cube = unit_cube();
        LosAnimation a;
        a.keys = {{0, 0, 0}, {2, 0, 0}, {0, 0, 0}};
        const auto w = windows(cube, a, 1.5f, 0.5f, 2.0f, -1.0f);
        CHECK(w.size() == 2, "expected two hit windows, got %zu", w.size());
        if (w.size() == 2) {
            CHECK(std::fabs(w[0].first - 0.125) <= 0.0011 && std::fabs(w[0].second - 0.375) <= 0.0011, "first window %.3f - %.3f, expected 0.125 - 0.375", w[0].first, w[0].second);
            CHECK(std::fabs(w[1].first - 0.625) <= 0.0011 && std::fabs(w[1].second - 0.875) <= 0.0011, "second window %.3f - %.3f, expected 0.625 - 0.875", w[1].first, w[1].second);
        }
        const auto off = los_pose_offset(a, 0.25);
        CHECK(std::fabs(off[0] - 1.0f) < 1e-6f && off[1] == 0.0f && off[2] == 0.0f, "offset at phase 0.25 is %.6f %.6f %.6f, expected 1 0 0", off[0], off[1], off[2]);
        LosHullHit h;
        CHECK(!los_hull_cast_posed(cube, &a, 0.0, {1.5f, 0.5f, 2.0f}, {1.5f, 0.5f, -1.0f}, h), "the cube at rest must not be hit at x = 1.5");
        CHECK(los_hull_cast_posed(cube, nullptr, 0.9, {0.5f, 0.5f, 2.0f}, {0.5f, 0.5f, -1.0f}, h), "a mesh without an animation stays at its rest pose whatever the phase");
    }

    // Part 2. The firefly of Enchanted_Forest, from the scene written for the shape file.
    if (argc >= 3) {
        const int shape = std::atoi(argv[2]);
        std::ifstream f(argv[1]);
        std::string line;
        std::vector<LosHull> hulls;
        std::map<int, LosAnimation> anims;
        while (std::getline(f, line)) {
            std::istringstream is(line);
            std::string word;
            is >> word;
            if (word == "LSHAPE") {
                int id, meshes;
                is >> id >> meshes;
                for (int m = 0; m < meshes && std::getline(f, line); ++m) {
                    std::istringstream ms(line);
                    std::string tag;
                    int count;
                    ms >> tag >> count;
                    std::vector<float> t;
                    for (int i = 0; i < count && std::getline(f, line); ++i) { std::istringstream ts(line); float v; while (ts >> v) t.push_back(v); }
                    if (id == shape) hulls.push_back(build_los_hull(t));
                }
            } else if (word == "LANIM") {
                int id, mesh;
                LosAnimation a = read_los_animation(is, f, id, mesh);
                if (id == shape) anims[mesh] = std::move(a);
            }
        }
        CHECK(!hulls.empty() && anims.size() == 1 && anims.count(0) == 1, "firefly shape %d: %zu hulls, %zu animated meshes", shape, hulls.size(), anims.size());
        if (anims.count(0) == 1) {
            const LosAnimation &a = anims[0];
            CHECK(a.keys.size() == 601 && a.cyclic && std::fabs(a.duration - 20.0333) < 1e-3, "firefly root: %zu keys, cyclic %d, duration %.4f; expected 601, cyclic, 20.0333", a.keys.size(), a.cyclic, a.duration);
            // The mushroom ray in the firefly's shape space and its hand-computed windows (packet figures, 0.001 resolution).
            const auto w = windows(hulls[0], a, 0.0531f, 0.0597f, 99.9594f, -306.113f);
            const double want[4][2] = {{0.0, 0.035}, {0.343, 0.354}, {0.790, 0.810}, {0.959, 1.0}};
            CHECK(w.size() == 4, "expected four hit windows, got %zu", w.size());
            for (std::size_t i = 0; i < w.size() && i < 4; ++i)
                CHECK(std::fabs(w[i].first - want[i][0]) <= 0.0021 && std::fabs(w[i].second - want[i][1]) <= 0.0021, "window %zu is %.3f - %.3f, expected %.3f - %.3f", i, w[i].first, w[i].second, want[i][0], want[i][1]);
        }
    } else {
        std::printf("SKIPPED part 2 (firefly keyframes): no scene given\n");
    }

    // Part 3. Fixed phases: the same inputs give the same value, every value is in [0, 1), and the identity matters.
    {
        std::set<double> seen;
        bool same = true, range = true;
        for (int r = 0; r < 20; ++r)
            for (int k = 0; k < 50; ++k) {
                const double a = los_phase("Enchanted_Forest", 1, r, k), b = los_phase("Enchanted_Forest", 1, r, k);
                same = same && a == b;
                range = range && a >= 0.0 && a < 1.0;
                seen.insert(a);
            }
        CHECK(same, "two evaluations of los_phase differ");
        CHECK(range, "a phase left [0, 1)");
        CHECK(seen.size() == 1000, "1000 distinct identities gave %zu distinct phases", seen.size());
        CHECK(los_phase("Godpath", 1, 1, 0) != los_phase("Enchanted_Forest", 1, 1, 0), "the world name must change the phase");
        CHECK(los_phase("Godpath", 0, 1, 0) != los_phase("Godpath", 1, 1, 0), "a mission static and a replicated shape with the same numbers must differ");
        // The value is also fixed across builds: 0.126643 is the phase the first shape of replicator 18 of Enchanted_Forest got when the scheme was recorded.
        CHECK(std::fabs(los_phase("Enchanted_Forest", 1, 18, 0) - 0.126643) < 1e-6, "los_phase(Enchanted_Forest, replicated 18, 0) = %.6f, recorded 0.126643", los_phase("Enchanted_Forest", 1, 18, 0));
    }

    if (failures == 0) std::printf("terrain_los_pose_test ok\n");
    return failures == 0 ? 0 : 1;
}
