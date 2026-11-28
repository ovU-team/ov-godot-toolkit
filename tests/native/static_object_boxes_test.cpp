// StaticObjectBoxes (runtime/core): the oriented-box point test of OVStaticObjectBoxes (runtime/godot/content/static_authority.cpp, "SA", SA:438-547) without Godot.
//
// Protects: the box test is the oriented local box, not its world bounds; both bounds grow by COLLISION_EPSILON and are inclusive; a box is listed in every
//           16 m grid cell its world bounds cover and a point looks only in its own cell; scale stretches the local box; a degenerate scale skips the box, an
//           invalid scale means 1 and an invalid or zero-length rotation axis means no rotation; the first box in add order answers, whatever its id.
// Truth:    hand derivation. Rotation about +y by a: Godot Basis::set_axis_angle gives rows [c, 0, s], [0, 1, 0], [-s, 0, c]; its inverse is the transpose, so a
//           world offset (dx, dz) maps to local (c dx - s dz, s dx + c dz). Constants from static_authority.hpp (STATIC_GRID_CELL 16, COLLISION_EPSILON 1e-4)
//           and static_authority.cpp (EPSILON_SCALE 1e-6). Each case states its derivation.
#include "native_core/static_object_boxes.hpp"

#include <cmath>
#include <cstdio>
#include <limits>
#include <string>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static const Vec3 no_axis{0, 0, 0};
static const Vec3 unit_scale{1, 1, 1};

// A slab local [-1, 1] x [0, 2] x [-.1, .1] turned 45 degrees about +y at (10, 0, -10). Its world bounds reach |dx|, |dz| <= .7071 (1 + .1) = .778.
// Offset (.5, .5, -.5): local x = .7071 (.5) + .7071 (.5) = .7071 <= 1, local z = .3536 - .3536 = 0: inside.
// Offset (.5, .5, .5): local x = 0, local z = .7071 > .1: outside, though inside the world bounds.
static void rotated_box() {
    StaticObjectBoxes boxes;
    const double quarter = std::acos(-1.0) / 4.0;
    const std::int32_t slab = boxes.add("slab", {10, 0, -10}, {0, 1, 0}, quarter, unit_scale, {-1, 0, -0.1}, {1, 2, 0.1});
    CHECK(slab == 0, "slab must be added as box 0, got %d", slab);
    CHECK(std::fabs(boxes.world_max(slab).x - (10 + 1.1 * std::sqrt(0.5))) < 1e-12, "world bounds x max %.12f", boxes.world_max(slab).x);
    CHECK(boxes.collision_at({10.5, 0.5, -10.5}) == "slab", "point along the slab must hit");
    CHECK(boxes.collision_at({10.5, 0.5, -9.5}).empty(), "point across the thin side must miss though inside the world bounds");
    CHECK(boxes.collision_at({10.0, 2.5, -10.0}).empty(), "point above the slab must miss");
    // Local z runs along column 2 = (s, 0, c): local (0, 1, .099) is world offset .099 (s, 0, c), inside; local (0, 1, .101) is outside.
    const double s = std::sqrt(0.5);
    CHECK(boxes.collision_at({10 + 0.099 * s, 1.0, -10 + 0.099 * s}) == "slab", "local z .099 must be inside");
    CHECK(boxes.collision_at({10 + 0.101 * s, 1.0, -10 + 0.101 * s}).empty(), "local z .101 must be outside");
}

// Box [0, 1]^3 at the origin: x = 1.00009 is within COLLISION_EPSILON of the face, x = 1.00011 is not; x = 1 exactly is inside (inclusive).
static void epsilon_and_inclusive() {
    StaticObjectBoxes boxes;
    boxes.add("cube", {0, 0, 0}, no_axis, 0.0, unit_scale, {1, 1, 1}, {0, 0, 0});
    CHECK(boxes.collision_at({1.0, 0.5, 0.5}) == "cube", "face point is inside");
    CHECK(boxes.collision_at({1.00009, 0.5, 0.5}) == "cube", "point within epsilon is inside");
    CHECK(boxes.collision_at({1.00011, 0.5, 0.5}).empty(), "point past epsilon is outside");
    CHECK(boxes.collision_at({0.5, -0.00009, 0.5}) == "cube", "point within epsilon below is inside");
}

// Box [15, 17] x [0, 1] x [7, 9] covers grid cells x 0 and 1 (floor(15 / 16) = 0, floor(17 / 16) = 1): a point at x = 16.5 looks in cell 1 and finds it.
static void grid_cells() {
    StaticObjectBoxes boxes;
    boxes.add("straddle", {16, 0, 8}, no_axis, 0.0, unit_scale, {-1, 0, -1}, {1, 1, 1});
    CHECK(boxes.collision_at({15.5, 0.5, 8}) == "straddle", "cell 0 side");
    CHECK(boxes.collision_at({16.5, 0.5, 8}) == "straddle", "cell 1 side must be listed too");
    // Negative cells: [-17, -15] covers floor(-17 / 16) = -2 .. floor(-15 / 16) = -1.
    boxes.add("negative", {-16, 0, -8}, no_axis, 0.0, unit_scale, {-1, 0, -1}, {1, 1, 1});
    CHECK(boxes.collision_at({-16.5, 0.5, -8}) == "negative" && boxes.collision_at({-15.5, 0.5, -8}) == "negative", "negative cells");
}

// Scale (2, 1, 1) on local [-1, 1]: world x spans [-2, 2]. A scale component of 1e-7 skips the box; a NaN scale is read as 1; a zero axis with a
// non-zero angle is no rotation (SA zero_axis_identity); a NaN angle is no rotation.
static void scale_and_rotation_inputs() {
    StaticObjectBoxes boxes;
    boxes.add("wide", {0, 0, 0}, no_axis, 0.0, {2, 1, 1}, {-1, 0, -1}, {1, 1, 1});
    CHECK(boxes.collision_at({1.5, 0.5, 0}) == "wide" && boxes.collision_at({2.1, 0.5, 0}).empty(), "scale must stretch the box");
    CHECK(boxes.add("flat", {0, 0, 0}, no_axis, 0.0, {1, 1e-7, 1}, {-1, 0, -1}, {1, 1, 1}) == StaticObjectBoxes::no_box, "degenerate scale must skip");
    CHECK(boxes.add("bad", {std::nan(""), 0, 0}, no_axis, 0.0, unit_scale, {-1, 0, -1}, {1, 1, 1}) == StaticObjectBoxes::no_box, "non-finite position must skip");
    StaticObjectBoxes other;
    other.add("nan_scale", {40, 0, 0}, no_axis, 0.0, {std::nan(""), 3, 3}, {-1, 0, -1}, {1, 1, 1});
    CHECK(other.collision_at({40.9, 0.5, 0}) == "nan_scale" && other.collision_at({41.5, 0.5, 0}).empty(), "NaN scale must read as 1");
    // Thin slab x in [-1, 1], z in [-.1, .1]. Turned 90 degrees it would hold (0, .5, .9); unturned it must not.
    other.add("zero_axis", {80, 0, 0}, no_axis, std::acos(-1.0) / 2.0, unit_scale, {-1, 0, -0.1}, {1, 2, 0.1});
    CHECK(other.collision_at({80.9, 0.5, 0}) == "zero_axis" && other.collision_at({80, 0.5, 0.9}).empty(), "zero axis must mean no rotation");
    other.add("nan_angle", {120, 0, 0}, {0, 1, 0}, std::nan(""), unit_scale, {-1, 0, -0.1}, {1, 2, 0.1});
    CHECK(other.collision_at({120.9, 0.5, 0}) == "nan_angle", "NaN angle must mean no rotation");
}

// Two overlapping boxes: the first added answers even though its id sorts after the second's (SA walks the cell in index order).
static void add_order() {
    StaticObjectBoxes boxes;
    boxes.add("b_first", {0, 0, 0}, no_axis, 0.0, unit_scale, {-1, 0, -1}, {1, 1, 1});
    boxes.add("a_second", {0, 0, 0}, no_axis, 0.0, unit_scale, {-1, 0, -1}, {1, 1, 1});
    CHECK(boxes.collision_at({0, 0.5, 0}) == "b_first", "first added must answer, got %s", boxes.collision_at({0, 0.5, 0}).c_str());
}

int main() {
    rotated_box();
    epsilon_and_inclusive();
    grid_cells();
    scale_and_rotation_inputs();
    add_order();
    if (failures == 0) std::printf("static_object_boxes_test: all passed\n");
    return failures == 0 ? 0 : 1;
}
