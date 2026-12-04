// StaticGeometry (runtime/core): the box sweeps and overlaps of OVStaticHullQueries (runtime/godot/content/static_authority.cpp, "SA") without Godot.
//
// Protects: hulls two-sided with Godot 4.7.2 cast_motion's eight bisection steps (the safe fraction is the contact) and the probe after contact naming the blocker;
//           meshes listed only when a triangle overlaps the reach box with that backface rule; a start inside a hull blocking at t = 0 only when the end is inside one too, else the box leaves; mesh triangles one-sided by normal . path > 0
//           (2015 client ExtrudedPolyList::end 0x40fa50) with the CONTACT_SKIN back-off; the backface rule of Godot's box-face test in penetration(); ties to the
//           smallest object id, not the order added; the grid testing only objects in the cells the query box covers.
// Truth:    hand derivation on a unit cube [0, 1]^3 and on a wall triangle in the plane x = 0 whose front normal Plane(a, b, c).normal is (-1, 0, 0); the bisection
//           fractions follow the loop of GodotPhysicsDirectSpaceState3D::cast_motion (godot_space_3d.cpp, 4.7.2) step by step for a first touch at t = 0.3; the
//           skin and body sizes are SA's (static_authority.hpp CONTACT_SKIN, BODY_BOTTOM, BODY_TOP, BODY_RADIUS). Each case states its derivation.
#include "native_core/static_geometry.hpp"

#include <cmath>
#include <cstdio>
#include <string>

using namespace native_core;

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

static const ActorBox unit_box{{0.5, 0.5, 0.5}, 0.0};  // a cube of edge 1 centred on the origin

static std::vector<Vec3> cube(Vec3 low, Vec3 high) {
    return {{low.x, low.y, low.z}, {high.x, low.y, low.z}, {low.x, high.y, low.z}, {high.x, high.y, low.z},
            {low.x, low.y, high.z}, {high.x, low.y, high.z}, {low.x, high.y, high.z}, {high.x, high.y, high.z}};
}

// The wall: a triangle in x = 0 covering y, z in [-10, 30] with y + z <= 20. (a - c) x (a - b) = (0, 0, -40) x (0, -40, 0) = (-1600, 0, 0): front normal (-1, 0, 0).
static void add_wall(StaticGeometry &g, std::int32_t object, double x, bool backface) {
    CHECK(g.add_triangle(object, {x, -10, -10}, {x, 30, -10}, {x, -10, 30}, backface), "wall triangle must be accepted");
}

static void hull_sweep_into_cube() {
    StaticGeometry g;
    const std::int32_t c = g.add_object("cube");
    CHECK(g.add_hull(c, cube({0, 0, 0}, {1, 1, 1})), "cube hull must be accepted");
    g.build();
    // Box centre (-2, .5, .5), right face at x = -1.5, moving 5 along +x: it first touches x = 0 after 1.5, t = 0.3. cast_motion's steps (low, hi, coeff):
    // .5 hits -> hi .5; .25 clear -> low .25; .375 hits; .3125 hits; .28125 clear; .296875 clear; .3046875 hits; .30078125 hits. Safe = .296875, unsafe = .30078125.
    // The probe at .30078125 + .0001 / 5 overlaps the cube, so it is the blocker; contact x = -2 + 5 * .296875 = -.515625.
    const SweepContact hit = g.sweep_to_contact(unit_box, {-2, 0.5, 0.5}, {5, 0, 0});
    CHECK(hit.blocked && hit.object == c && hit.t == 0.296875 && hit.contact.x == -0.515625 && hit.contact.y == 0.5,
          "cube sweep: blocked %d object %d t %.9f contact x %.9f", hit.blocked, hit.object, hit.t, hit.contact.x);
    // Moving 1 only: the right face ends at x = -.5, short of the cube: clear, contact is the origin.
    const SweepContact clear = g.sweep_to_contact(unit_box, {-2, 0.5, 0.5}, {1, 0, 0});
    CHECK(!clear.blocked && clear.object == StaticGeometry::no_object && clear.t == 0.0 && clear.contact.x == -2.0, "short sweep must be clear");
    // Hulls are two-sided: from x = 3 moving -5 meets the cube's +x face at the same fraction.
    const SweepContact back = g.sweep_to_contact(unit_box, {3, 0.5, 0.5}, {-5, 0, 0});
    CHECK(back.blocked && back.object == c && back.t == 0.296875, "cube from +x: blocked %d t %.9f", back.blocked, back.t);
}

static void one_sided_triangle() {
    StaticGeometry g;
    const std::int32_t w = g.add_object("wall");
    add_wall(g, w, 0.0, true);
    g.build();
    // From the front (x < 0) along +x: normal . path = -5, so it counts. The face x = -.5 + 5t overlaps x = 0 by the skin at t = (1.5 + .0001) / 5;
    // backing off by skin / |d| gives t = .3 and contact x = -.5, the box face on the wall.
    const SweepContact front = g.sweep_to_contact(unit_box, {-2, 0.5, 0.5}, {5, 0, 0});
    CHECK(front.blocked && front.object == w && std::fabs(front.t - 0.3) < 1e-12 && std::fabs(front.contact.x + 0.5) < 1e-12,
          "front: blocked %d object %d t %.12f contact x %.12f", front.blocked, front.object, front.t, front.contact.x);
    // From behind (x > 0) along -x: normal . path = +5 > 0, the triangle is skipped and the box passes through.
    const SweepContact behind = g.sweep_to_contact(unit_box, {2, 0.5, 0.5}, {-5, 0, 0});
    CHECK(!behind.blocked && behind.object == StaticGeometry::no_object && behind.contact.x == 2.0, "behind: blocked %d t %.9f", behind.blocked, behind.t);
}

static void start_overlapping() {
    StaticGeometry g;
    const std::int32_t c = g.add_object("cube");
    CHECK(g.add_hull(c, cube({0, 0, 0}, {1, 1, 1})), "cube hull must be accepted");
    const std::int32_t w = g.add_object("wall");
    add_wall(g, w, 10.0, true);  // the wall moved to x = 10, normal (-1, 0, 0)
    g.build();
    const ActorBox small{{0.25, 0.25, 0.25}, 0.0};
    // Inside the cube: penetration names it; a move that ends inside too blocks at once.
    CHECK(g.penetration(small, {0.5, 0.5, 0.5}) == c, "penetration inside the cube");
    const SweepContact stay = g.sweep_to_contact(small, {0.5, 0.5, 0.5}, {0.1, 0, 0});
    CHECK(stay.blocked && stay.object == c && stay.t == 0.0 && stay.contact.x == 0.5, "inside to inside: blocked %d t %.9f", stay.blocked, stay.t);
    // Ending outside: the hull it starts in is ignored, so it leaves; x = .5 + 3 puts the box at [3.25, 3.75], short of the wall.
    const SweepContact leave = g.sweep_to_contact(small, {0.5, 0.5, 0.5}, {3, 0, 0});
    CHECK(!leave.blocked && leave.contact.x == 0.5, "inside to outside: blocked %d object %d t %.9f", leave.blocked, leave.object, leave.t);
    // Straddling the wall (box x in [9.5, 10.5]) and moving +x: already deeper than the skin, so t = max(0, 0 - skin / .1) = 0.
    CHECK(g.penetration(unit_box, {10, 0.5, 0.5}) == w, "penetration straddling the wall");
    const SweepContact into = g.sweep_to_contact(unit_box, {10, 0.5, 0.5}, {0.1, 0, 0});
    CHECK(into.blocked && into.object == w && into.t == 0.0 && into.contact.x == 10.0, "straddling, moving in: blocked %d t %.9f", into.blocked, into.t);
    // Moving -x out of it: normal . path = +.1 > 0, skipped.
    CHECK(!g.sweep_to_contact(unit_box, {10, 0.5, 0.5}, {-0.1, 0, 0}).blocked, "straddling, moving out must be clear");
    // Zero motion: meshes never hold a box that does not move; the hull does.
    CHECK(!g.sweep_to_contact(unit_box, {10, 0.5, 0.5}, {0, 0, 0}).blocked, "zero motion in the wall must be clear");
    const SweepContact still = g.sweep_to_contact(small, {0.5, 0.5, 0.5}, {0, 0, 0});
    CHECK(still.blocked && still.object == c && still.t == 0.0, "zero motion in the cube must block");
}

static void backface_rule() {
    // Godot's box-face test: box x in [-.1, .9] against the wall at x = 0. On the normal axis the depths are .1 (to the back) and .9, so the least-depth axis is
    // (1, 0, 0), dot normal = -1 < -.0002: without backface collision there is no overlap; with it there is. Box x in [-.9, .1]: least-depth axis (-1, 0, 0), overlap either way.
    StaticGeometry g;
    const std::int32_t one = g.add_object("one_sided");
    add_wall(g, one, 0.0, false);
    const std::int32_t two = g.add_object("two_sided");
    add_wall(g, two, 5.0, true);
    g.build();
    CHECK(g.penetration(unit_box, {0.4, 0.5, 0.5}) == StaticGeometry::no_object, "mostly behind a one-sided wall must not overlap");
    CHECK(g.penetration(unit_box, {-0.4, 0.5, 0.5}) == one, "mostly in front of a one-sided wall must overlap");
    CHECK(g.penetration(unit_box, {5.4, 0.5, 0.5}) == two, "mostly behind a two-sided wall must overlap");
}

static void mesh_listed_by_reach_box() {
    // SA lists meshes with an intersect_shape of the reach box (swept bounds grown by .01), which applies the backface rule. One-sided wall at x = 0.
    // d = 1.6: reach x in [-2.51, .11], centre -1.2 in front; least-depth axis on the normal is (-1, 0, 0), so the mesh is listed and blocks at
    // t = (1.5 + .0001) / 1.6 - .0001 / 1.6 = .9375. d = 5: reach x in [-2.51, 3.51], centre .5 behind; least-depth axis (1, 0, 0) faces away, the mesh is not listed.
    StaticGeometry g;
    const std::int32_t one = g.add_object("one_sided");
    add_wall(g, one, 0.0, false);
    g.build();
    const SweepContact near_hit = g.sweep_to_contact(unit_box, {-2, 0.5, 0.5}, {1.6, 0, 0});
    CHECK(near_hit.blocked && near_hit.object == one && std::fabs(near_hit.t - 0.9375) < 1e-12, "short sweep: blocked %d t %.12f", near_hit.blocked, near_hit.t);
    CHECK(!g.sweep_to_contact(unit_box, {-2, 0.5, 0.5}, {5, 0, 0}).blocked, "long sweep whose reach centre is behind a one-sided mesh must pass");
}

static void ties_to_smallest_id() {
    // Two cubes at x in [0, 1], one at z in [0, 1] and one at z in [1.2, 2.2]; the box at z = 1.1 spans [.6, 1.6] and meets both at t = .3.
    // "b_cube" is added first, so a rule that keeps the first added would name it.
    StaticGeometry g;
    const std::int32_t b = g.add_object("b_cube");
    CHECK(g.add_hull(b, cube({0, 0, 0}, {1, 1, 1})), "b hull");
    const std::int32_t a = g.add_object("a_cube");
    CHECK(g.add_hull(a, cube({0, 0, 1.2}, {1, 1, 2.2})), "a hull");
    // Two walls in the same plane x = 20 (front normal -x), "b_wall" added first.
    const std::int32_t bw = g.add_object("b_wall");
    add_wall(g, bw, 20.0, true);
    const std::int32_t aw = g.add_object("a_wall");
    add_wall(g, aw, 20.0, true);
    g.build();
    const SweepContact hull = g.sweep_to_contact(unit_box, {-2, 0.5, 1.1}, {5, 0, 0});
    CHECK(hull.blocked && hull.object == a && hull.t == 0.296875, "hull tie: object %d (a %d, b %d) t %.9f", hull.object, a, b, hull.t);
    CHECK(g.penetration(unit_box, {0.5, 0.5, 1.1}) == a, "penetration tie must name a_cube");
    const SweepContact mesh = g.sweep_to_contact(unit_box, {18, 0.5, 0.5}, {5, 0, 0});
    CHECK(mesh.blocked && mesh.object == aw && std::fabs(mesh.t - 0.3) < 1e-12, "mesh tie: object %d (a %d, b %d) t %.12f", mesh.object, aw, bw, mesh.t);
}

static void grid_skips_far_cells() {
    // Cells of 16 m. The box at (.5, .5, .5) covers x, z in [0, 1]: cell (0, 0) only. The far cube at x = 1000 lies in cell (62, 0), so only the near cube is tested.
    StaticGeometry g;
    const std::int32_t near_cube = g.add_object("near");
    CHECK(g.add_hull(near_cube, cube({0, 0, 0}, {1, 1, 1})), "near hull");
    const std::int32_t far_cube = g.add_object("far");
    CHECK(g.add_hull(far_cube, cube({1000, 0, 0}, {1001, 1, 1})), "far hull");
    g.build();
    GeometryQueryStats stats;
    CHECK(g.penetration(unit_box, {0.5, 0.5, 0.5}, &stats) == near_cube, "near penetration");
    CHECK(stats.cells == 1 && stats.objects == 1 && stats.primitives == 1, "near query work: cells %zu objects %zu primitives %zu", stats.cells, stats.objects, stats.primitives);
    GeometryQueryStats far_stats;
    CHECK(g.penetration(unit_box, {1000.5, 0.5, 0.5}, &far_stats) == far_cube && far_stats.objects == 1, "far penetration: objects %zu", far_stats.objects);
    GeometryQueryStats empty_stats;
    CHECK(g.penetration(unit_box, {500, 0.5, 0.5}, &empty_stats) == StaticGeometry::no_object && empty_stats.objects == 0, "empty cell: objects %zu", empty_stats.objects);
}

static void body_box() {
    // SA's body box: size (2 * .21, 1.8 - .501, 2 * .21) centred .5 * (.501 + 1.8) above the feet.
    const ActorBox body = ActorBox::from_body(StaticGeometry::body_bottom, StaticGeometry::body_top, StaticGeometry::body_radius);
    CHECK(body.half_extents.x == 0.21 && std::fabs(body.half_extents.y - 0.6495) < 1e-15 && body.half_extents.z == 0.21 && std::fabs(body.centre_height - 1.1505) < 1e-15,
          "body box half (%g %g %g) centre %g", body.half_extents.x, body.half_extents.y, body.half_extents.z, body.centre_height);
}

// An up-facing triangle at height y covering x + z <= 20 on [-10, 30]^2: (a - c) x (a - b) = (0, 0, -40) x (-40, 0, 0) = (0, 1600, 0), front normal +y.
// down = true swaps b and c, giving front normal -y.
static void add_floor_triangle(StaticGeometry &g, std::int32_t object, double y, bool down, bool backface) {
    const Vec3 a{-10, y, -10}, b{30, y, -10}, c{-10, y, 30};
    CHECK(down ? g.add_triangle(object, a, c, b, backface) : g.add_triangle(object, a, b, c, backface), "floor triangle must be accepted");
}

// Protects: top_below hits a hull at its top and a triangle by its front side, and a ray that starts inside a hull ignores it (SA top_below,
//           intersect_ray with hit_from_inside false); a down-facing triangle is hit only with backface collision.
// Truth:    hand derivation. Slab [-5, 5] x [-.2, 0] x [-5, 5]: the ray from from_y + .1 meets its top y = 0. From_y = -.05: the first ray starts at .05 and
//           meets the top at 0 > -.05, so the next starts at -.0005, inside the slab, which it ignores; nothing else lies below, so there is no floor.
//           GodotFaceShape3D::intersect_segment drops a face whose Plane normal has a positive dot with the ray direction unless backface collision is on.
static void top_below_floor_slab() {
    StaticGeometry slab_only;
    const std::int32_t s = slab_only.add_object("slab");
    CHECK(slab_only.add_hull(s, cube({-5, -0.2, -5}, {5, 0, 5})), "slab hull");
    slab_only.build();
    const SurfaceHit on = slab_only.top_below(0.3, 0.7, 1.0);
    CHECK(on.found && on.object == s && std::fabs(on.y) < 1e-9, "slab only: found %d object %d y %.12f", on.found, on.object, on.y);
    CHECK(!slab_only.top_below(0.3, 0.7, -0.05).found, "a ray that recasts from inside the slab must ignore it");
    CHECK(!slab_only.top_below(6.0, 0.7, 1.0).found, "outside the slab there is no floor");

    StaticGeometry tris;
    const std::int32_t t_up = tris.add_object("up");
    add_floor_triangle(tris, t_up, 0.5, false, false);
    const std::int32_t t_down = tris.add_object("down");
    add_floor_triangle(tris, t_down, 0.25, true, false);
    const std::int32_t t_both = tris.add_object("both");
    add_floor_triangle(tris, t_both, 0.0, true, true);
    tris.build();
    // From 1: the up-facing triangle at .5. From .4: the down-facing one at .25 is skipped, the back-faced one at 0 is hit.
    const SurfaceHit hi = tris.top_below(1.0, 1.0, 1.0);
    CHECK(hi.found && hi.object == t_up && hi.y == 0.5, "up triangle: found %d object %d y %.12f", hi.found, hi.object, hi.y);
    const SurfaceHit lo = tris.top_below(1.0, 1.0, 0.4);
    CHECK(lo.found && lo.object == t_both && lo.y == 0.0, "down-facing triangle needs backface collision: found %d object %d y %.12f", lo.found, lo.object, lo.y);
}

// Protects: top_below returns the highest surface at or below from_y, recasting past a surface that lies in (from_y, from_y + lift] (SA top_below).
// Truth:    hand derivation. Slabs: floor [-.2, 0], B [.9, 1.05], C [1.8, 2]. From 1: the ray starts at 1.1 (C is above it), meets B at 1.05 > 1, recasts
//           from 1.0495 inside B, ignores B and meets the floor at 0. From 1.06: B at 1.05. From 2.5: C at 2. From 1.95: C at 2 > 1.95, recast from 1.9995
//           inside C, B at 1.05.
static void top_below_stacked_slabs() {
    StaticGeometry g;
    const std::int32_t floor = g.add_object("floor");
    CHECK(g.add_hull(floor, cube({-5, -0.2, -5}, {5, 0, 5})), "floor hull");
    const std::int32_t b = g.add_object("slab_b");
    CHECK(g.add_hull(b, cube({-5, 0.9, -5}, {5, 1.05, 5})), "B hull");
    const std::int32_t c = g.add_object("slab_c");
    CHECK(g.add_hull(c, cube({-5, 1.8, -5}, {5, 2.0, 5})), "C hull");
    g.build();
    const SurfaceHit h1 = g.top_below(0.5, 0.5, 1.0);
    CHECK(h1.found && h1.object == floor && std::fabs(h1.y) < 1e-9, "from 1: object %d y %.12f", h1.object, h1.y);
    const SurfaceHit h2 = g.top_below(0.5, 0.5, 1.06);
    CHECK(h2.found && h2.object == b && std::fabs(h2.y - 1.05) < 1e-9, "from 1.06: object %d y %.12f", h2.object, h2.y);
    const SurfaceHit h3 = g.top_below(0.5, 0.5, 2.5);
    CHECK(h3.found && h3.object == c && std::fabs(h3.y - 2.0) < 1e-9, "from 2.5: object %d y %.12f", h3.object, h3.y);
    const SurfaceHit h4 = g.top_below(0.5, 0.5, 1.95);
    CHECK(h4.found && h4.object == b && std::fabs(h4.y - 1.05) < 1e-9, "from 1.95: object %d y %.12f", h4.object, h4.y);
}

// Protects: a hull and a triangle at the same height on the line tie to the smaller object id, whichever kind it is and whichever was added first.
// Truth:    SA top_below keeps Godot intersect_ray's answer, which keeps the first of equal distances (strict <) in broadphase order; the store breaks
//           ties between objects by smallest id (class contract). Both surfaces are at y = 1 exactly: the slab [0, 1] and an up-facing triangle at 1.
static void top_below_hull_triangle_tie() {
    for (int swap = 0; swap < 2; ++swap) {
        StaticGeometry g;
        const std::int32_t hull = g.add_object(swap ? "a_hull" : "b_hull");
        CHECK(g.add_hull(hull, cube({-5, 0, -5}, {5, 1, 5})), "tie hull");
        const std::int32_t tri = g.add_object(swap ? "b_tri" : "a_tri");
        add_floor_triangle(g, tri, 1.0, false, false);
        g.build();
        const SurfaceHit hit = g.top_below(0.5, 0.5, 1.5);
        const std::int32_t want = swap ? hull : tri;
        CHECK(hit.found && hit.object == want && std::fabs(hit.y - 1.0) < 1e-9, "tie %d: object %d (want %d) y %.12f", swap, hit.object, want, hit.y);
    }
}

// Protects: top_below gives up after floor_ray_max_recasts rays (SA FLOOR_RAY_MAX_RECASTS = 8), even with a floor below.
// Truth:    hand derivation. From 1, up-facing triangles at 1.01, 1.02, ... each lie above from_y and below the previous ray's start, so each ray meets the
//           next one down. With 7 of them (1.01 .. 1.07) rays 1 to 7 meet them and ray 8, from 1.0095, meets the floor slab top at 0. With 8 (1.01 .. 1.08)
//           all eight rays meet triangles above from_y and there is no answer.
static void top_below_recast_limit() {
    for (int count = 7; count <= 8; ++count) {
        StaticGeometry g;
        const std::int32_t floor = g.add_object("floor");
        CHECK(g.add_hull(floor, cube({-5, -0.2, -5}, {5, 0, 5})), "floor hull");
        for (int i = 1; i <= count; ++i) add_floor_triangle(g, g.add_object("step" + std::to_string(i)), 1.0 + 0.01 * i, false, false);
        g.build();
        const SurfaceHit hit = g.top_below(0.5, 0.5, 1.0);
        if (count == 7) CHECK(hit.found && hit.object == floor && std::fabs(hit.y) < 1e-9, "7 above: found %d object %d y %.12f", hit.found, hit.object, hit.y);
        else CHECK(!hit.found && hit.object == StaticGeometry::no_object, "8 above: found %d object %d y %.12f", hit.found, hit.object, hit.y);
    }
}

// A box of edge 1 whose origin is its bottom centre: the contact box spans y in [origin.y - .03, origin.y + 1].
static const ActorBox stand_box{{0.5, 0.5, 0.5}, 0.5};

static bool near3(Vec3 v, Vec3 w, double eps) { return std::fabs(v.x - w.x) < eps && std::fabs(v.y - w.y) < eps && std::fabs(v.z - w.z) < eps; }

// Protects: find_contact extends the box down by contact_distance (SA CONTACT_DISTANCE .03, 0x7e8b78) and, for a hull, offers Godot get_rest_info's
//           least-depth separating axis, pointing out of the hull (SA find_contact's convex branch).
// Truth:    hand derivation. Box bottom at .02 over a mesh floor at 0: the contact box reaches -.01, so it touches; at .04 it stops at .01 and touches
//           nothing. Slab [-5, 5] x [-.2, 0] x [-5, 5] with the box bottom at .02: overlap .01 on y, far more on x and z, so the normal is (0, 1, 0). Wedge
//           x, z in [-5, 5], y from -3 up to .25 x + .25 z, box bottom at 0: along the top face normal n = (-.25, 1, -.25) / sqrt(1.125), which no box
//           axis crossed with a hull edge gives, the deepest box corner (.5, -.03, .5) lies (.25 + .03) / 1.0607 = .2640 below the face; along y the
//           box must rise .28, so n wins and is the normal.
static void find_contact_reach_and_hull_normal() {
    StaticGeometry mesh;
    const std::int32_t floor = mesh.add_object("floor");
    add_floor_triangle(mesh, floor, 0.0, false, false);
    mesh.build();
    const ContactSurface near_floor = mesh.find_contact(stand_box, {0, 0.02, 0});
    CHECK(near_floor.found && near_floor.object == floor && near3(near_floor.normal, {0, 1, 0}, 1e-12), "floor .02 below: found %d object %d n (%g %g %g)",
          near_floor.found, near_floor.object, near_floor.normal.x, near_floor.normal.y, near_floor.normal.z);
    CHECK(!mesh.find_contact(stand_box, {0, 0.04, 0}).found, "floor .04 below must be out of reach");

    StaticGeometry slab;
    const std::int32_t s = slab.add_object("slab");
    CHECK(slab.add_hull(s, cube({-5, -0.2, -5}, {5, 0, 5})), "slab hull");
    slab.build();
    const ContactSurface on_slab = slab.find_contact(stand_box, {0, 0.02, 0});
    CHECK(on_slab.found && on_slab.object == s && near3(on_slab.normal, {0, 1, 0}, 1e-12), "slab: found %d object %d n (%g %g %g)",
          on_slab.found, on_slab.object, on_slab.normal.x, on_slab.normal.y, on_slab.normal.z);
    CHECK(!slab.find_contact(stand_box, {0, 0.04, 0}).found, "slab .04 below must be out of reach");

    StaticGeometry wedge;
    const std::int32_t w = wedge.add_object("wedge");
    CHECK(wedge.add_hull(w, {{-5, -3, -5}, {5, -3, -5}, {-5, -3, 5}, {5, -3, 5}, {-5, -2.5, -5}, {5, 0, -5}, {-5, 0, 5}, {5, 2.5, 5}}), "wedge hull");
    wedge.build();
    const ContactSurface on_wedge = wedge.find_contact(stand_box, {0, 0, 0});
    const double k = 1.0 / std::sqrt(1.125);
    CHECK(on_wedge.found && on_wedge.object == w && near3(on_wedge.normal, {-0.25 * k, k, -0.25 * k}, 1e-9), "wedge: found %d n (%.12f %.12f %.12f)",
          on_wedge.found, on_wedge.normal.x, on_wedge.normal.y, on_wedge.normal.z);
}

// Protects: of the offered normals the one with the largest y wins (SA better_contact, Player::findContact 0x492540), and a hull's normal is offered
//           only when get_rest_info's deepest shape is that hull, not a triangle.
// Truth:    hand derivation. Mesh floor at 0 (normal (0, 1, 0)) and a two-sided slope y + z = .3, its normal turned toward the box centre (0, .485, 0):
//           (0, 1, 1) / sqrt 2; y 1 beats .7071 although "a_slope" has the smaller id. Slab top 0 with the box bottom at 0: rest depth .03 + .0001. A wall
//           at x = .4 overlaps the box (x in [-.5, .5]) by .1, depth .1001 > .0301: the rest shape is the wall, no hull normal is offered, and the wall's
//           own normal (-1, 0, 0) is the answer. At x = .49 the wall's depth is .0101 < .0301: the slab's (0, 1, 0) is offered and wins.
static void find_contact_highest_normal() {
    {
        StaticGeometry g;
        const std::int32_t slope = g.add_object("a_slope");
        CHECK(g.add_triangle(slope, {-10, 10.3, -10}, {10, 10.3, -10}, {0, -9.7, 10}, true), "slope triangle");
        const std::int32_t floor = g.add_object("z_floor");
        add_floor_triangle(g, floor, 0.0, false, false);
        g.build();
        const ContactSurface c = g.find_contact(stand_box, {0, 0, 0});
        CHECK(c.found && c.object == floor && near3(c.normal, {0, 1, 0}, 1e-12), "floor and slope: object %d n (%g %g %g)", c.object, c.normal.x, c.normal.y, c.normal.z);
        StaticGeometry only;
        const std::int32_t s = only.add_object("a_slope");
        CHECK(only.add_triangle(s, {-10, 10.3, -10}, {10, 10.3, -10}, {0, -9.7, 10}, true), "slope triangle");
        only.build();
        const ContactSurface sc = only.find_contact(stand_box, {0, 0, 0});
        const double r = std::sqrt(0.5);
        CHECK(sc.found && sc.object == s && near3(sc.normal, {0, r, r}, 1e-12), "slope alone: n (%.12f %.12f %.12f)", sc.normal.x, sc.normal.y, sc.normal.z);
    }
    for (int deep = 0; deep < 2; ++deep) {
        StaticGeometry g;
        const std::int32_t wall = g.add_object("a_wall");
        add_wall(g, wall, deep ? 0.4 : 0.49, true);
        const std::int32_t slab = g.add_object("z_slab");
        CHECK(g.add_hull(slab, cube({-5, -0.2, -5}, {5, 0, 5})), "slab hull");
        g.build();
        const ContactSurface c = g.find_contact(stand_box, {0, 0, 0});
        if (deep) CHECK(c.found && c.object == wall && near3(c.normal, {-1, 0, 0}, 1e-12), "deep wall: object %d n (%g %g %g)", c.object, c.normal.x, c.normal.y, c.normal.z);
        else CHECK(c.found && c.object == slab && near3(c.normal, {0, 1, 0}, 1e-12), "shallow wall: object %d n (%g %g %g)", c.object, c.normal.x, c.normal.y, c.normal.z);
    }
}

// Protects: equal contact normals tie to the smaller object id (SA better_contact compares ids), and equal rest depths keep the first shape in id order.
// Truth:    hand derivation. Two slabs with tops at 0 side by side under the box (bottom at 0): each rest depth is .03 + .0001 along y, so get_rest_info's
//           strict > keeps the first, "a_slab", though "b_slab" was added first. A slab "a_slab" and a mesh floor "b_floor", both at 0: equal rest depths,
//           the slab (first in id order) is the rest shape; the floor offers (0, 1, 0) before it and the slab's equal normal wins by its smaller id.
//           With the ids swapped the floor is first, so it is the rest shape, no hull normal is offered and "a_floor" is the answer.
static void find_contact_tie_by_id() {
    {
        StaticGeometry g;
        const std::int32_t b = g.add_object("b_slab");
        CHECK(g.add_hull(b, cube({-5, -0.2, -5}, {0, 0, 5})), "b slab");
        const std::int32_t a = g.add_object("a_slab");
        CHECK(g.add_hull(a, cube({0, -0.2, -5}, {5, 0, 5})), "a slab");
        g.build();
        const ContactSurface c = g.find_contact(stand_box, {0, 0, 0});
        CHECK(c.found && c.object == a && near3(c.normal, {0, 1, 0}, 1e-12), "two slabs: object %d (a %d, b %d)", c.object, a, b);
    }
    for (int swap = 0; swap < 2; ++swap) {
        StaticGeometry g;
        const std::int32_t slab = g.add_object(swap ? "b_slab" : "a_slab");
        CHECK(g.add_hull(slab, cube({-5, -0.2, -5}, {5, 0, 5})), "slab hull");
        const std::int32_t floor = g.add_object(swap ? "a_floor" : "b_floor");
        add_floor_triangle(g, floor, 0.0, false, false);
        g.build();
        const ContactSurface c = g.find_contact(stand_box, {0, 0, 0});
        const std::int32_t want = swap ? floor : slab;
        CHECK(c.found && c.object == want && near3(c.normal, {0, 1, 0}, 1e-12), "slab and floor %d: object %d (want %d)", swap, c.object, want);
    }
}

int main() {
    hull_sweep_into_cube();
    one_sided_triangle();
    start_overlapping();
    backface_rule();
    mesh_listed_by_reach_box();
    ties_to_smallest_id();
    grid_skips_far_cells();
    body_box();
    top_below_floor_slab();
    top_below_stacked_slabs();
    top_below_hull_triangle_tie();
    top_below_recast_limit();
    find_contact_reach_and_hull_normal();
    find_contact_highest_normal();
    find_contact_tie_by_id();
    if (failures == 0) std::printf("static_geometry_test: all passed\n");
    return failures == 0 ? 0 : 1;
}
