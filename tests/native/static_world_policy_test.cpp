// StaticWorldPolicy (runtime/core): floor_at, validate_motion and settle_spawn of OVStaticWorldPolicy (runtime/godot/content/static_authority.cpp, "SA",
// SA:575-650) over TerrainSamples, StaticGeometry and StaticObjectBoxes, without Godot.
//
// Protects: every error string SA returns, in SA's order; the 0.5 m step onto a hull top (MAX_STEP_HEIGHT); the 45 degree climb allowance on terrain
//           (MAX_STEP_HEIGHT + h tan 45); the 0.35 m ground snap plus the slope allowance on a downslope (GROUND_SNAP_DISTANCE); inclusive world bounds;
//           terrain that blocks only an origin on or near it; terrain winning a floor tie; slide-off of a straight fall caught by a ridge edge, and no slide on
//           a flat top or for a mixed move; the static box point test at the settled feet; settle_spawn onto the highest floor under the headroom.
// Truth:    hand derivation from SA:575-650 and the constants of static_authority.hpp:152-158 (WORLD_HORIZONTAL_LIMIT 2040, WORLD_MIN_Y 0, WORLD_MAX_Y 2048,
//           MAX_STEP_HEIGHT .5, MAX_WALKABLE_SLOPE_DEGREES 45, GROUND_SNAP_DISTANCE .35, SPAWN_SETTLE_HEADROOM 2) and the body box of static_authority.hpp
//           (BODY_BOTTOM .501, BODY_TOP 1.8, BODY_RADIUS .21). Terrain is a 41 x 41 grid, spacing 1, origin 0: world x in [0, 40), z in (-40, 0], heights
//           linear in x so every triangle split gives the same plane. Each case states its derivation.
#include "native_core/static_world_policy.hpp"

#include <cmath>
#include <cstdio>
#include <string>
#include <vector>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static TerrainSamples plane(double base, double per_x, const std::vector<uint8_t> &flags = {}) {
    std::vector<float> heights(41 * 41);
    for (int row = 0; row < 41; ++row)
        for (int col = 0; col < 41; ++col) heights[row * 41 + col] = static_cast<float>(base + per_x * col);
    TerrainSamples t;
    if (!t.bind(heights, 41, 41, 0.0, 0.0, 1.0, flags, false)) std::printf("terrain bind failed\n");
    return t;
}

static std::vector<Vec3> cube(Vec3 low, Vec3 high) {
    return {{low.x, low.y, low.z}, {high.x, low.y, low.z}, {low.x, high.y, low.z}, {high.x, high.y, low.z},
            {low.x, low.y, high.z}, {high.x, low.y, high.z}, {low.x, high.y, high.z}, {high.x, high.y, high.z}};
}

struct World {
    TerrainSamples terrain;
    StaticGeometry geometry;
    StaticObjectBoxes boxes;
    StaticWorldPolicy policy;
    explicit World(TerrainSamples t) : terrain(std::move(t)) {}
    std::int32_t slab(const char *id, Vec3 low, Vec3 high) {
        const std::int32_t o = geometry.add_object(id);
        if (!geometry.add_hull(o, cube(low, high))) std::printf("hull %s rejected\n", id);
        return o;
    }
    void ready() {
        geometry.build();
        if (!policy.configure(&terrain)) std::printf("policy configure failed\n");
        policy.bind_geometry(&geometry);
        policy.bind_boxes(&boxes);
    }
};

static bool near(double a, double b, double tolerance = 1e-6) { return std::fabs(a - b) <= tolerance; }

// Protects: the error strings that need no geometry: collision_geometry_unavailable (no store or no boxes), non_finite_motion, unknown_world, and
//           terrain_frame_unbound when no bound terrain was configured. Truth: SA:590-593, SA:640-641, SA:584 with TerrainSamples::missing_floor_error.
static void input_errors() {
    TerrainSamples terrain = plane(0.0, 0.0);
    StaticGeometry geometry;
    geometry.build();
    StaticObjectBoxes boxes;
    StaticWorldPolicy policy;
    CHECK(policy.configure(&terrain), "configure with bound terrain");
    CHECK(policy.validate_motion({10, 0, -10}, {1, 0, 0}).error == "collision_geometry_unavailable", "no store, no boxes");
    policy.bind_geometry(&geometry);
    CHECK(policy.validate_motion({10, 0, -10}, {1, 0, 0}).error == "collision_geometry_unavailable", "no boxes");
    CHECK(policy.settle_spawn({10, 0, -10}).error == "collision_geometry_unavailable", "spawn without boxes");
    policy.bind_boxes(&boxes);
    CHECK(policy.validate_motion({10, 0, -10}, {1, 0, 0}).ok, "flat move must pass once bound");
    CHECK(policy.validate_motion({10, 0, -10}, {std::nan(""), 0, 0}).error == "non_finite_motion", "NaN displacement");
    CHECK(policy.validate_motion({INFINITY, 0, -10}, {1, 0, 0}).error == "non_finite_motion", "infinite origin");
    CHECK(policy.settle_spawn({std::nan(""), 0, -10}).error == "unknown_world", "NaN spawn");

    TerrainSamples unbound;
    StaticWorldPolicy bare;
    CHECK(!bare.configure(&unbound) && !bare.configure(nullptr), "unbound or null terrain must not configure");
    bare.bind_geometry(&geometry);
    bare.bind_boxes(&boxes);
    const WorldAnswer no_terrain = bare.validate_motion({10, 0, -10}, {1, 0, 0});
    CHECK(!no_terrain.ok && no_terrain.error == "terrain_frame_unbound", "no terrain: %s", no_terrain.error.c_str());
}

// Protects: world bounds are inclusive and checked on origin + displacement before any floor; terrain_footprint_exceeded and terrain_no_floor come from
//           the terrain. Truth: SA within_bounds (|x|, |z| <= 2040, 0 <= y <= 2048). x = 2040 passes the bounds and then has no terrain (the grid ends at
//           x = 40), so it fails with terrain_footprint_exceeded; 2040.001 is world_bounds_exceeded. Square (20, 10) marked EMPTY covers world x in
//           [20, 21), z in (-11, -10]: terrain_no_floor.
static void world_bounds_and_missing_terrain() {
    std::vector<uint8_t> flags(40 * 40);
    for (int sy = 0; sy < 40; ++sy)
        for (int sx = 0; sx < 40; ++sx) flags[sy * 40 + sx] = ((sx ^ sy) & 1) == 0 ? TERRAIN_SPLIT45 : 0;
    flags[10 * 40 + 20] |= TERRAIN_EMPTY;
    World w(plane(0.0, 0.0, flags));
    w.ready();
    const StaticWorldPolicy &p = w.policy;
    CHECK(p.validate_motion({2039.5, 1, -10}, {0.5, 0, 0}).error == "terrain_footprint_exceeded", "x = 2040 is inside the bounds");
    CHECK(p.validate_motion({2039.5, 1, -10}, {0.501, 0, 0}).error == "world_bounds_exceeded", "x = 2040.001");
    CHECK(p.validate_motion({-2039.5, 1, -10}, {-0.501, 0, 0}).error == "world_bounds_exceeded", "x = -2040.001");
    CHECK(p.validate_motion({10, 1, -2039.5}, {0, 0, -0.501}).error == "world_bounds_exceeded", "z = -2040.001");
    CHECK(p.validate_motion({10, 1, 2039.5}, {0, 0, 0.5}).error == "terrain_footprint_exceeded", "z = 2040 is inside the bounds");
    CHECK(p.validate_motion({10, 0.5, -10}, {0, -0.501, 0}).error == "world_bounds_exceeded", "y = -.001");
    CHECK(p.validate_motion({10, 2047.5, -10}, {0, 0.501, 0}).error == "world_bounds_exceeded", "y = 2048.001");
    CHECK(StaticWorldPolicy::within_bounds({2040, 0, -2040}) && StaticWorldPolicy::within_bounds({-2040, 2048, 2040}), "bound corners are inside");
    const WorldAnswer hole = p.validate_motion({19.5, 0, -10.5}, {1, 0, 0});
    CHECK(!hole.ok && hole.error == "terrain_no_floor", "empty square: %s", hole.error.c_str());
}

// Protects: MAX_STEP_HEIGHT .5 bounds the hull floors a move can step onto. Truth: slab A top .5 at x in [10, 14]; from (8.6, 0, -10) by (1.6, 0, 0) the
//           candidate (10.2, 0, -10) has hull_top = 0 + .5, top_below finds .5 <= .5, it beats terrain 0, the candidate rises onto it (.5 - 0 <= .5 + 1.6)
//           and the body box (bottom at feet + .501) stays above the slab on the whole path: ok, grounded, y .5, floor_source "step". Slab B top .55: its top
//           is above hull_top .5, the recast from .5495 starts inside it, so the floor is terrain 0 and the box (bottom .501 < .55) meets the slab's side:
//           static_object_collision "high_step".
static void step_onto_hull() {
    World low(plane(0.0, 0.0));
    low.slab("step", {10, 0, -14}, {14, 0.5, -6});
    low.ready();
    const WorldAnswer up = low.policy.validate_motion({8.6, 0, -10}, {1.6, 0, 0});
    CHECK(up.ok && up.grounded && up.floor_source == "step" && near(up.position.y, 0.5, 1e-9) && near(up.floor_y, 0.5, 1e-9),
          "step .5: ok %d error %s source %s y %.9f", up.ok, up.error.c_str(), up.floor_source.c_str(), up.position.y);
    World high(plane(0.0, 0.0));
    high.slab("high_step", {10, 0, -14}, {14, 0.55, -6});
    high.ready();
    const WorldAnswer blocked = high.policy.validate_motion({8.6, 0, -10}, {1.6, 0, 0});
    CHECK(!blocked.ok && blocked.error == "static_object_collision" && blocked.object_id == "high_step",
          "step .55: ok %d error %s object %s", blocked.ok, blocked.error.c_str(), blocked.object_id.c_str());
}

// Protects: the climb allowance on terrain is MAX_STEP_HEIGHT + h tan(45 degrees). Truth: terrain y = 1 + k x; from x = 10 on the terrain by (10, 0, 0)
//           the rise is 10 k and probe_top = y0 + .5 + 10 tan 45 = y0 + 10.5: k = .99 (rise 9.9) and k = 1.04 (10.4) are climbed onto the terrain,
//           k = 1.06 (10.6) is terrain_step_exceeded from floor_at with floor_y = 1 + 20 k.
static void slope_limit_on_terrain() {
    for (const double k : {0.99, 1.04, 1.06}) {
        World w(plane(1.0, k));
        w.ready();
        const double y0 = w.terrain.height_at(10, -10), y1 = w.terrain.height_at(20, -10);
        const WorldAnswer a = w.policy.validate_motion({10, y0, -10}, {10, 0, 0});
        if (k < 1.05) {
            CHECK(a.ok && a.grounded && a.floor_source == "terrain" && near(a.position.y, y1), "slope %.2f: ok %d error %s y %.6f", k, a.ok, a.error.c_str(), a.position.y);
        } else {
            CHECK(!a.ok && a.error == "terrain_step_exceeded" && a.has_floor_y && near(a.floor_y, y1), "slope %.2f: ok %d error %s floor %.6f", k, a.ok, a.error.c_str(), a.floor_y);
        }
    }
}

// Protects: the climb check after the floor (SA:609-610) for a rising candidate. Truth: terrain y = 1 + 2 x; from x = 10 on the terrain by (1, 1, 0):
//           probe_top = y0 + 1 + .5 + 1 = y0 + 2.5 admits the terrain at y0 + 2, the candidate y0 + 1 is below it, and y0 + 2 - y0 = 2 > .5 + 1:
//           terrain_step_exceeded with floor_y y0 + 2.
static void climb_check_after_floor() {
    World w(plane(1.0, 2.0));
    w.ready();
    const double y0 = w.terrain.height_at(10, -10);
    const WorldAnswer a = w.policy.validate_motion({10, y0, -10}, {1, 1, 0});
    CHECK(!a.ok && a.error == "terrain_step_exceeded" && a.has_floor_y && near(a.floor_y, y0 + 2.0), "rising climb: ok %d error %s floor %.6f", a.ok, a.error.c_str(), a.floor_y);
}

// Protects: a grounded body snaps down onto a floor at most GROUND_SNAP_DISTANCE + h tan 45 below the candidate; others stay where they are. Truth:
//           terrain y = 200 - k x; from x = 10 on the terrain by (.1, 0, 0) the drop is .1 k against .35 + .1 = .45: k = 3 (.3) and k = 4 (.4) snap,
//           grounded, onto the terrain; k = 5 (.5) keeps the candidate height, not grounded, floor_y the terrain; k = 3 with grounded false does not snap.
static void ground_snap_on_downslope() {
    for (const double k : {3.0, 4.0, 5.0}) {
        World w(plane(200.0, -k));
        w.ready();
        const double y0 = w.terrain.height_at(10, -10), y1 = w.terrain.height_at(10.1, -10);
        const WorldAnswer a = w.policy.validate_motion({10, y0, -10}, {0.1, 0, 0});
        if (k < 4.5) {
            CHECK(a.ok && a.grounded && near(a.position.y, y1) && near(a.floor_y, y1), "drop %.1f: ok %d grounded %d y %.6f", 0.1 * k, a.ok, a.grounded, a.position.y);
        } else {
            CHECK(a.ok && !a.grounded && near(a.position.y, y0) && near(a.floor_y, y1), "drop %.1f: ok %d grounded %d y %.6f", 0.1 * k, a.ok, a.grounded, a.position.y);
        }
        if (k == 3.0) {
            const WorldAnswer air = w.policy.validate_motion({10, y0, -10}, {0.1, 0, 0}, false);
            CHECK(air.ok && !air.grounded && near(air.position.y, y0), "airborne must not snap: grounded %d y %.6f", air.grounded, air.position.y);
        }
    }
}

// Protects: terrain blocks a floor above the probe only for an origin on, above or within .05 below the terrain under it; an origin further below uses a
//           hull floor under the terrain, and without one gets terrain_step_exceeded (SA:600, SA:579, SA:582-583). Floor ties go to terrain (SA:581 strict >).
// Truth:    terrain y = 1 + 5 x: 51 under x = 10, 56 under x = 11. Slab "cave" top 1 at x in [10.5, 12]. Moving by (1, 0, 0) gives probe_top = origin.y + 1.5
//           and hull_top = origin.y + .5. From y 1 (50 below the terrain): terrain does not block, 56 > 2.5 is skipped, the cave top 1 is the floor, the
//           candidate sits on it and the box (bottom 1.501) clears it: ok, floor_source "cave"; without the slab, terrain_step_exceeded, floor_y 56. From
//           y 50.96 (.04 below): terrain blocks, 56 > 52.46: terrain_step_exceeded, floor_y 56. From y 50.94 (.06 below): it does not block, the cave top 1
//           is the floor, the candidate is 49.94 above it: ok, not grounded, floor_source "cave". Terrain 0 and a slab top 0 under the same column: terrain.
static void terrain_blocking_and_ties() {
    World cave(plane(1.0, 5.0));
    cave.slab("cave", {10.5, 0, -12}, {12, 1, -8});
    cave.ready();
    const WorldAnswer under = cave.policy.validate_motion({10, 1, -10}, {1, 0, 0});
    CHECK(under.ok && under.floor_source == "cave" && near(under.position.y, 1.0, 1e-9), "cave floor: ok %d error %s source %s", under.ok, under.error.c_str(), under.floor_source.c_str());
    const WorldAnswer blocks = cave.policy.validate_motion({10, 50.96, -10}, {1, 0, 0});
    CHECK(!blocks.ok && blocks.error == "terrain_step_exceeded" && near(blocks.floor_y, 56.0), "within .05 terrain must block: %s", blocks.error.c_str());
    const WorldAnswer below = cave.policy.validate_motion({10, 50.94, -10}, {1, 0, 0});
    CHECK(below.ok && !below.grounded && below.floor_source == "cave" && near(below.floor_y, 1.0, 1e-9), ".06 below must not block: ok %d error %s source %s",
          below.ok, below.error.c_str(), below.floor_source.c_str());
    World open(plane(1.0, 5.0));
    open.ready();
    const WorldAnswer nothing = open.policy.validate_motion({10, 1, -10}, {1, 0, 0});
    CHECK(!nothing.ok && nothing.error == "terrain_step_exceeded" && nothing.has_floor_y && near(nothing.floor_y, 56.0), "no hull: %s", nothing.error.c_str());

    World tie(plane(0.0, 0.0));
    tie.slab("level", {18, -1, -22}, {22, 0, -18});
    tie.ready();
    const FloorAnswer f = tie.policy.floor_at(20, -20, 1.0, 1.0, true);
    CHECK(f.ok && f.source == "terrain" && f.y == 0.0, "tie: ok %d source %s", f.ok, f.source.c_str());
}

// Protects: a straight fall stopped by the body box on a ridge edge slides along the contact plane; a flat top holds it, with its normal; a mixed move
//           does not slide (SA:619-633). Truth: flat terrain 0; ridge prism along z with cross-section (9.9, 1.9), (10.1, 1.9), (10, 2) for z in [-12, -8].
//           Feet (9.795, 1.949, -10): the box spans x [9.585, 10.005], so it covers the apex but its centre column misses the ridge (floor: terrain 0).
//           Falling by (0, -1, 0), not grounded, the box bottom 2.45 meets the apex at t = .45; the eight cast_motion bisection steps give safe
//           t = .44921875, so the contact box bottom is 2.00078. find_contact's box (extended .03 down) overlaps the ridge by .0292 on y but by
//           (.005 + .0292) / sqrt 2 = .0242 on the left roof normal (-1, 1, 0) / sqrt 2, which wins. The fall projected on it is (-.5, -.5, 0); that move
//           keeps the box's lower right corner .445 above the left roof's line and lands over terrain: ok, position (9.295, 1.449, -10), not grounded,
//           normal (-.7071, .7071, 0), collider "ridge". A flat bar [9.9, 10.1] x [1.9, 2] instead gives the y axis (x overlap .105): normal (0, 1, 0), no
//           horizontal slide, static_object_collision "bar" with the normal. Adding .0001 of x to the fall onto the ridge skips the slide entirely.
static void slide_off_ridge_edge() {
    World ridge(plane(0.0, 0.0));
    const std::int32_t r = ridge.geometry.add_object("ridge");
    CHECK(ridge.geometry.add_hull(r, {{9.9, 1.9, -12}, {10.1, 1.9, -12}, {10, 2, -12}, {9.9, 1.9, -8}, {10.1, 1.9, -8}, {10, 2, -8}}), "ridge hull");
    ridge.ready();
    const WorldAnswer slid = ridge.policy.validate_motion({9.795, 1.949, -10}, {0, -1, 0}, false);
    const double h = std::sqrt(0.5);
    CHECK(slid.ok && !slid.grounded && near(slid.position.x, 9.295) && near(slid.position.y, 1.449) && near(slid.position.z, -10) &&
              slid.has_normal && near(slid.normal.x, -h) && near(slid.normal.y, h) && slid.collider == "ridge" && slid.floor_source == "terrain",
          "ridge slide: ok %d error %s pos (%.6f, %.6f) normal (%.6f, %.6f, %.6f) collider %s", slid.ok, slid.error.c_str(), slid.position.x,
          slid.position.y, slid.normal.x, slid.normal.y, slid.normal.z, slid.collider.c_str());
    const WorldAnswer mixed = ridge.policy.validate_motion({9.795, 1.949, -10}, {0.0001, -1, 0}, false);
    CHECK(!mixed.ok && mixed.error == "static_object_collision" && mixed.object_id == "ridge" && !mixed.has_normal,
          "mixed fall: ok %d error %s has_normal %d", mixed.ok, mixed.error.c_str(), mixed.has_normal);

    World bar(plane(0.0, 0.0));
    bar.slab("bar", {9.9, 1.9, -12}, {10.1, 2, -8});
    bar.ready();
    const WorldAnswer held = bar.policy.validate_motion({9.795, 1.949, -10}, {0, -1, 0}, false);
    CHECK(!held.ok && held.error == "static_object_collision" && held.object_id == "bar" && held.has_normal && near(held.normal.y, 1.0) &&
              near(held.normal.x, 0.0),
          "flat bar: ok %d error %s normal (%.6f, %.6f, %.6f)", held.ok, held.error.c_str(), held.normal.x, held.normal.y, held.normal.z);
}

// Protects: a static box blocks by the settled feet point only (SA:616: no sweep through it), and an unnamed hull reports interior_hull. Truth: box
//           "crate" local [-1, 0, -1] .. [1, 2, 1] at (20, 0, -20); from (17, 0, -20) by (2.5, 0, 0) the feet end at x = 19.5, inside: static_object_collision
//           "crate"; by (5, 0, 0) they end at x = 22, outside, so the move passes though the path crosses the box. A hull with an empty id in the way of a
//           move is reported as interior_hull (OVStaticHullQueries::object_id).
static void static_box_hit() {
    World w(plane(0.0, 0.0));
    w.boxes.add("crate", {20, 0, -20}, {0, 0, 0}, 0.0, {1, 1, 1}, {-1, 0, -1}, {1, 2, 1});
    w.slab("", {30, 0, -32}, {31, 3, -28});
    w.ready();
    const WorldAnswer hit = w.policy.validate_motion({17, 0, -20}, {2.5, 0, 0});
    CHECK(!hit.ok && hit.error == "static_object_collision" && hit.object_id == "crate", "box: ok %d error %s object %s", hit.ok, hit.error.c_str(), hit.object_id.c_str());
    const WorldAnswer through = w.policy.validate_motion({17, 0, -20}, {5, 0, 0});
    CHECK(through.ok && near(through.position.x, 22.0), "box is a point test at the end: ok %d error %s", through.ok, through.error.c_str());
    const WorldAnswer unnamed = w.policy.validate_motion({28, 0, -30}, {4, 0, 0});
    CHECK(!unnamed.ok && unnamed.error == "static_object_collision" && unnamed.object_id == "interior_hull", "unnamed hull: %s", unnamed.object_id.c_str());
}

// Protects: settle_spawn settles on the highest floor at or below position.y + 2 and rejects a spawn whose settled body overlaps a hull or whose feet are
//           in a box; terrain above the headroom never blocks (SA:639-650). Truth: flat terrain 0; slab "lower" [.8, 1], slab "upper" [2.9, 3.1] over
//           x, z in [18, 22] x [-22, -18]. Spawn y .5: ceiling 2.5, the ray from 2.6 starts below "upper" and meets "lower" at 1; the box [1.501, 2.8] is clear:
//           ok at 1, source "lower". Spawn y 1.2: ceiling 3.2, "upper" at 3.1. Beam [.6, 1.5] at x in [30, 32]: spawn y -1 has ceiling 1, its ray starts inside
//           the beam, the floor is terrain 0 and the box [.501, 1.8] overlaps the beam: static_object_collision "beam". Box "crate" at the feet:
//           static_object_collision "crate". Terrain at 5 with spawn y 1: ceiling 3 skips it and nothing else is there: terrain_step_exceeded.
static void spawn_onto_highest_floor() {
    World w(plane(0.0, 0.0));
    w.slab("lower", {18, 0.8, -22}, {22, 1, -18});
    w.slab("upper", {18, 2.9, -22}, {22, 3.1, -18});
    w.slab("beam", {30, 0.6, -22}, {32, 1.5, -18});
    w.boxes.add("crate", {10, 0, -30}, {0, 0, 0}, 0.0, {1, 1, 1}, {-1, 0, -1}, {1, 2, 1});
    w.ready();
    const WorldAnswer low = w.policy.settle_spawn({20, 0.5, -20});
    CHECK(low.ok && low.grounded && low.floor_source == "lower" && near(low.position.y, 1.0, 1e-9) && near(low.floor_y, 1.0, 1e-9),
          "spawn .5: ok %d error %s source %s y %.9f", low.ok, low.error.c_str(), low.floor_source.c_str(), low.position.y);
    const WorldAnswer high = w.policy.settle_spawn({20, 1.2, -20});
    CHECK(high.ok && high.floor_source == "upper" && near(high.position.y, 3.1, 1e-9), "spawn 1.2: ok %d source %s y %.9f", high.ok, high.floor_source.c_str(), high.position.y);
    const WorldAnswer beam = w.policy.settle_spawn({31, -1.0, -20});
    CHECK(!beam.ok && beam.error == "static_object_collision" && beam.object_id == "beam", "beam: ok %d error %s object %s", beam.ok, beam.error.c_str(), beam.object_id.c_str());
    const WorldAnswer crate = w.policy.settle_spawn({10, 0, -30});
    CHECK(!crate.ok && crate.error == "static_object_collision" && crate.object_id == "crate", "crate: %s %s", crate.error.c_str(), crate.object_id.c_str());
    World hill(plane(5.0, 0.0));
    hill.ready();
    CHECK(hill.policy.settle_spawn({10, 1, -10}).error == "terrain_step_exceeded", "terrain above the headroom");
}

int main() {
    input_errors();
    world_bounds_and_missing_terrain();
    step_onto_hull();
    slope_limit_on_terrain();
    climb_check_after_floor();
    ground_snap_on_downslope();
    terrain_blocking_and_ties();
    slide_off_ridge_edge();
    static_box_hit();
    spawn_onto_highest_floor();
    if (failures == 0) std::printf("static_world_policy_test: all passed\n");
    return failures == 0 ? 0 : 1;
}
