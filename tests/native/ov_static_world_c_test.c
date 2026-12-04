/*
 * Static world through the C interface (ov_core_c.h, ABI version 3): build a small world with
 * ov_static_world_* calls and query it, and step an actor against it with ov_move_step() and
 * the ov_static_world_query() adapter. Pure C, so it shows the header is usable without C++.
 *
 * World used by every case (metres, Y up):
 * - Terrain: 41 x 41 samples, spacing 1, origin 0 (world x in [0, 40], z in [-40, 0]); height 0
 *   for columns 0..30 and 3 for columns 31..40, no square split; square (5, 5) empty (flag bit 1).
 * - Hull "slab": local box x [-2, 2], y [0, 0.4], z [0.6, 4] placed by a +90 degree rotation about
 *   Y, rows (0 0 1 | 10), (0 1 0 | 0), (-1 0 0 | -10): world x [10.6, 14], z [-12, -8], top 0.4.
 * - Mesh "wall": two local triangles in the plane x = 0, y [0, 4], z [-4, 4], front normal -x,
 *   placed by a translation (6, 0, -10): the plane x = 6, z [-14, -6]; backface collision off.
 * - Box "crate": local bounds (-0.5, 0, -0.5)..(0.5, 1, 0.5), axis (0, 1, 0), angle pi/2, scale
 *   (4, 1, 1), at (8, 0, -20): world x [7.5, 8.5], z [-22, -18].
 * Body box (SA static_authority.hpp BODY_BOTTOM .501, BODY_TOP 1.8, BODY_RADIUS .21).
 */
#include "native_core/ov_core_c.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { ++failures; fprintf(stderr, "FAIL %s:%d ", __FILE__, __LINE__); fprintf(stderr, __VA_ARGS__); fprintf(stderr, "\n"); } } while (0)

static int near(double a, double b, double tolerance) { return fabs(a - b) <= tolerance; }
static const double kPi = 3.14159265358979323846;

static int slab_id = -2, wall_id = -2, crate_id = -2;

static ov_static_world *build_world(void) {
    static float heights[41 * 41];
    static unsigned char flags[40 * 40];
    for (int row = 0; row < 41; ++row)
        for (int col = 0; col < 41; ++col) heights[row * 41 + col] = col <= 30 ? 0.0f : 3.0f;
    memset(flags, 0, sizeof flags);
    flags[5 * 40 + 5] = 2; /* empty square */

    ov_static_world *world = ov_static_world_new();
    if (!world) return 0;
    CHECK(ov_static_world_bind_terrain(world, heights, 41, 41, 0.0, 0.0, 1.0, flags, 0) == OV_OK, "terrain bind");

    const double slab[8 * 3] = {-2, 0, 0.6,  2, 0, 0.6,  -2, 0.4, 0.6,  2, 0.4, 0.6,
                                -2, 0, 4,    2, 0, 4,    -2, 0.4, 4,    2, 0.4, 4};
    const double rot_y_90[12] = {0, 0, 1, 10,  0, 1, 0, 0,  -1, 0, 0, -10};
    CHECK(ov_static_world_add_hull(world, "slab", slab, 8, rot_y_90, &slab_id) == OV_OK, "slab hull");

    const double wall[2 * 9] = {0, 0, -4,  0, 4, -4,  0, 0, 4,
                                0, 4, -4,  0, 4, 4,   0, 0, 4};
    const double move_wall[12] = {1, 0, 0, 6,  0, 1, 0, 0,  0, 0, 1, -10};
    CHECK(ov_static_world_add_mesh(world, "wall", wall, 2, move_wall, 0, &wall_id) == OV_OK, "wall mesh");

    const double position[3] = {8, 0, -20}, axis[3] = {0, 1, 0}, scale[3] = {4, 1, 1};
    const double low[3] = {-0.5, 0, -0.5}, high[3] = {0.5, 1, 0.5};
    CHECK(ov_static_world_add_box(world, "crate", position, axis, kPi / 2, scale, low, high, &crate_id) == OV_OK, "crate box");
    return world;
}

/*
 * Protects: the ABI guard for the static world: version 3 and the sizes of the two new structs
 *   (and the v2 structs, unchanged) as the library and this consumer compile them.
 * Truth: hand-derived LP64 layout (4-byte int, 8-byte double aligned to 8):
 *   ov_world_answer: 9 ints (36) padded to 40, position 24 (64), floor_y 8 (72), normal 24 (96).
 *   ov_floor_answer: 6 ints (24), y and terrain_y 16 (40). v2 sizes from ov_core_c_test.c.
 * Fails when the version stays 2 or a field is added (both shown in the report).
 */
static void abi_guard(void) {
    CHECK(OV_CORE_ABI_VERSION == 3 && ov_core_abi_version() == 3, "abi version %d", ov_core_abi_version());
    CHECK(ov_world_answer_size() == 96u && sizeof(ov_world_answer) == 96u, "ov_world_answer size %zu", ov_world_answer_size());
    CHECK(ov_floor_answer_size() == 40u && sizeof(ov_floor_answer) == 40u, "ov_floor_answer size %zu", ov_floor_answer_size());
    CHECK(ov_movement_parameters_size() == 152u && ov_actor_state_size() == 88u && ov_actor_input_size() == 32u &&
          ov_query_result_size() == 80u, "v2 sizes changed");
}

/*
 * Protects: one numbered code per SA refusal and its string.
 * Truth: the error strings of SA OVStaticWorldPolicy (runtime/godot/content/static_authority.cpp
 *   SA:575-650, and TerrainSamples::missing_floor_error for the three terrain ones), written out
 *   here by hand in the header's code order.
 * Fails when a string or a code number changes, or an unknown code gets a string.
 */
static void error_strings(void) {
    static const char *const expected[] = {"", "collision_geometry_unavailable", "non_finite_motion", "unknown_world",
                                           "world_bounds_exceeded", "terrain_step_exceeded", "terrain_frame_unbound",
                                           "terrain_no_floor", "terrain_footprint_exceeded", "static_object_collision"};
    const int codes[] = {OV_WORLD_NONE, OV_WORLD_COLLISION_GEOMETRY_UNAVAILABLE, OV_WORLD_NON_FINITE_MOTION,
                         OV_WORLD_UNKNOWN_WORLD, OV_WORLD_WORLD_BOUNDS_EXCEEDED, OV_WORLD_TERRAIN_STEP_EXCEEDED,
                         OV_WORLD_TERRAIN_FRAME_UNBOUND, OV_WORLD_TERRAIN_NO_FLOOR,
                         OV_WORLD_TERRAIN_FOOTPRINT_EXCEEDED, OV_WORLD_STATIC_OBJECT_COLLISION};
    for (int i = 0; i < 10; ++i) {
        const char *s = ov_world_error_string(codes[i]);
        CHECK(codes[i] == i && s && strcmp(s, expected[i]) == 0, "code %d string %s", codes[i], s ? s : "(null)");
    }
    CHECK(ov_world_error_string(10) == 0 && ov_world_error_string(-1) == 0, "unknown codes have no string");
}

/*
 * Protects: every refusal reaches the caller as its own code through the world's queries.
 * Truth: hand derivation from SA:575-650 over the world above:
 * - collision_geometry_unavailable: validate_motion before finish (nothing bound, SA:590).
 * - non_finite_motion: a NaN displacement (SA:591).
 * - world_bounds_exceeded: (2039, 0, -10) + (2, 0, 0) has x 2041 > 2040 (SA:594).
 * - terrain_step_exceeded: (30, 0, -10.5) + (0.5, 0, 0): the terrain at x 30.5 is 1.5 (half way from
 *   0 to 3), above probe_top 0 + 0.5 + 0.5 tan 45 = 1.0, and the origin is on terrain, so it blocks
 *   (SA:579), with floor_y 1.5.
 * - terrain_frame_unbound: floor_at in a finished world with no terrain and no geometry (SA:584).
 * - terrain_no_floor: floor_at (5.5, -5.5) over the empty square (5, 5).
 * - terrain_footprint_exceeded: floor_at (45, -10), outside the 40 m grid.
 * - unknown_world: settle_spawn of a NaN position (SA:641).
 * - static_object_collision: settle_spawn at (8, 0, -20), feet inside the crate (SA:646).
 * Fails when a refusal maps to another code (shown in the report).
 */
static void refusals(void) {
    ov_world_answer a;
    ov_floor_answer f;
    const double nan_value = nan("");

    ov_static_world *early = ov_static_world_new();
    const double o0[3] = {1, 0, -1}, d0[3] = {1, 0, 0};
    CHECK(ov_static_world_validate_motion(early, o0, d0, 1, &a) == OV_OK && !a.ok &&
          a.error == OV_WORLD_COLLISION_GEOMETRY_UNAVAILABLE, "before finish: error %d", a.error);
    CHECK(ov_static_world_finish(early) == OV_OK, "empty finish");
    CHECK(ov_static_world_floor_at(early, 1, -1, 1, 1, 1, &f) == OV_OK && !f.ok && f.error == OV_WORLD_TERRAIN_FRAME_UNBOUND &&
          !f.has_y && !f.has_source, "no terrain: error %d", f.error);
    ov_static_world_free(early);

    ov_static_world *world = build_world();
    CHECK(ov_static_world_finish(world) == OV_OK, "finish");
    const double nan_d[3] = {nan_value, 0, 0};
    CHECK(ov_static_world_validate_motion(world, o0, nan_d, 1, &a) == OV_OK && !a.ok && a.error == OV_WORLD_NON_FINITE_MOTION,
          "nan motion: error %d", a.error);
    const double o_edge[3] = {2039, 0, -10}, d_edge[3] = {2, 0, 0};
    CHECK(ov_static_world_validate_motion(world, o_edge, d_edge, 1, &a) == OV_OK && !a.ok &&
          a.error == OV_WORLD_WORLD_BOUNDS_EXCEEDED, "bounds: error %d", a.error);
    const double o_cliff[3] = {30, 0, -10.5}, d_cliff[3] = {0.5, 0, 0};
    CHECK(ov_static_world_validate_motion(world, o_cliff, d_cliff, 1, &a) == OV_OK && !a.ok &&
          a.error == OV_WORLD_TERRAIN_STEP_EXCEEDED && a.has_floor_y && near(a.floor_y, 1.5, 1e-9) &&
          a.object_id == OV_WORLD_NO_ID && !a.has_floor_source, "cliff: error %d floor %d %g", a.error, a.has_floor_y, a.floor_y);
    CHECK(ov_static_world_floor_at(world, 5.5, -5.5, 10, 10, 1, &f) == OV_OK && !f.ok && f.error == OV_WORLD_TERRAIN_NO_FLOOR,
          "empty square: error %d", f.error);
    CHECK(ov_static_world_floor_at(world, 45, -10, 10, 10, 1, &f) == OV_OK && !f.ok && f.error == OV_WORLD_TERRAIN_FOOTPRINT_EXCEEDED,
          "outside grid: error %d", f.error);
    const double nan_p[3] = {nan_value, 0, 0};
    CHECK(ov_static_world_settle_spawn(world, nan_p, &a) == OV_OK && !a.ok && a.error == OV_WORLD_UNKNOWN_WORLD,
          "nan spawn: error %d", a.error);
    const double in_crate[3] = {8, 0, -20};
    CHECK(ov_static_world_settle_spawn(world, in_crate, &a) == OV_OK && !a.ok && a.error == OV_WORLD_STATIC_OBJECT_COLLISION &&
          a.object_id == crate_id, "spawn in crate: error %d object %d", a.error, a.object_id);
    ov_static_world_free(world);
}

/*
 * Protects: ids cross as stable indices with a lookup; adds after finish are refused.
 * Truth: the header's id contract: 0 is "terrain", 1 "interior_hull", then ids in first-add order.
 */
static void ids_and_phase(void) {
    ov_static_world *world = build_world();
    CHECK(ov_static_world_finish(world) == OV_OK, "finish");
    CHECK(slab_id == 2 && wall_id == 3 && crate_id == 4 && ov_static_world_id_count(world) == 5, "ids %d %d %d", slab_id, wall_id, crate_id);
    CHECK(strcmp(ov_static_world_id(world, OV_WORLD_ID_TERRAIN), "terrain") == 0 &&
          strcmp(ov_static_world_id(world, OV_WORLD_ID_UNNAMED_HULL), "interior_hull") == 0 &&
          strcmp(ov_static_world_id(world, slab_id), "slab") == 0 && strcmp(ov_static_world_id(world, wall_id), "wall") == 0 &&
          strcmp(ov_static_world_id(world, crate_id), "crate") == 0 && ov_static_world_id(world, 5) == 0 &&
          ov_static_world_id(world, OV_WORLD_NO_ID) == 0, "id strings");
    const double p[3] = {0, 0, 0};
    const double identity[12] = {1, 0, 0, 0,  0, 1, 0, 0,  0, 0, 1, 0};
    CHECK(ov_static_world_add_hull(world, "late", p, 1, identity, 0) == OV_ERR_WORLD_PHASE && ov_static_world_finish(world) == OV_ERR_WORLD_PHASE,
          "phase");
    ov_static_world_free(world);
}

/*
 * Protects: a hull placed by the 3x4 row-major transform is stepped onto (SA MAX_STEP_HEIGHT 0.5).
 * Truth: SA validate_motion (SA:589-636) by hand: (10, 0, -10) + (1, 0, 0) lands at x 11 inside the
 *   slab's world footprint x [10.6, 14] (it is there only with the rotation read row-major: read
 *   transposed, the slab lies at x [6, 9.4]); hull_top 0 + 0.5 finds its top 0.4 above terrain 0, the
 *   candidate y 0 is below it and 0.4 <= 0.5 + 1 tan 45, so the body rises onto it; the body box
 *   bottom (0.501 above the feet) never reaches the top 0.4, so the sweep is clear. The hull top
 *   comes from a GJK point cast that stops within 1 nm (static_geometry.hpp), so 1e-6 tolerance.
 * Fails when the transform is ignored or read transposed (shown in the report).
 */
static void hull_step(const ov_static_world *world) {
    ov_world_answer a;
    const double o[3] = {10, 0, -10}, d[3] = {1, 0, 0};
    CHECK(ov_static_world_validate_motion(world, o, d, 1, &a) == OV_OK && a.ok && a.error == OV_WORLD_NONE && a.grounded &&
          near(a.position[0], 11, 1e-12) && near(a.position[1], 0.4, 1e-6) && near(a.position[2], -10, 1e-12) &&
          a.has_floor_y && near(a.floor_y, 0.4, 1e-6) && a.has_floor_source && a.floor_source == slab_id &&
          a.object_id == OV_WORLD_NO_ID && !a.has_normal && a.collider == OV_WORLD_NO_ID,
          "hull step: ok %d error %d pos %g %g %g source %d", a.ok, a.error, a.position[0], a.position[1], a.position[2], a.floor_source);
}

/*
 * Protects: a mesh placed by its transform blocks the body box with the mesh's id.
 * Truth: SA validate_motion: (5, 0, -10) + (1, 0, 0) moves the body's +x face from 5.21 to 6.21,
 *   across the plane x = 6 whose front normal (-1, 0, 0) faces the motion, so the sweep blocks
 *   (static_geometry.hpp sweep_to_contact) and the answer is static_object_collision with object
 *   "wall"; the move is not a vertical fall, so there is no slide and no normal (SA:620-633).
 * Fails when the mesh transform is ignored (the wall then lies at x = 0, z [-4, 4]; shown).
 */
static void mesh_wall(const ov_static_world *world) {
    ov_world_answer a;
    const double o[3] = {5, 0, -10}, d[3] = {1, 0, 0};
    CHECK(ov_static_world_validate_motion(world, o, d, 1, &a) == OV_OK && !a.ok && a.error == OV_WORLD_STATIC_OBJECT_COLLISION &&
          a.object_id == wall_id && !a.has_normal && a.collider == OV_WORLD_NO_ID,
          "mesh wall: ok %d error %d object %d", a.ok, a.error, a.object_id);
}

/*
 * Protects: a box added with axis, angle and scale is hit at the settled feet, and only where it is.
 * Truth: StaticObjectBoxes / SA collision_at (SA:533-547) by hand: the crate's world footprint is
 *   x [7.5, 8.5], z [-22, -18]. Feet at (8, 0, -21.5) are inside it (static_object_collision,
 *   "crate"); feet at (9.5, 0, -20) are outside it, though inside the unrotated box x [6, 10],
 *   z [-20.5, -19.5]. No hull or mesh lies on either path.
 * Fails when the angle or the scale is dropped (shown in the report).
 */
static void box_hit(const ov_static_world *world) {
    ov_world_answer a;
    const double o1[3] = {8, 0, -23.5}, d1[3] = {0, 0, 2};
    CHECK(ov_static_world_validate_motion(world, o1, d1, 1, &a) == OV_OK && !a.ok && a.error == OV_WORLD_STATIC_OBJECT_COLLISION &&
          a.object_id == crate_id, "box hit: ok %d error %d object %d", a.ok, a.error, a.object_id);
    const double o2[3] = {9.5, 0, -23}, d2[3] = {0, 0, 3};
    CHECK(ov_static_world_validate_motion(world, o2, d2, 1, &a) == OV_OK && a.ok && a.floor_source == OV_WORLD_ID_TERRAIN &&
          near(a.position[2], -20, 1e-12), "beside the box: ok %d error %d", a.ok, a.error);
}

/*
 * Protects: floor_at answers with height, source and terrain height, and the step refusal's height.
 * Truth: SA floor_at (SA:575-587) by hand: column (12, -10) has terrain 0 and the slab top 0.4 under
 *   hull_top 1, so the floor is 0.4 from "slab" with terrain_y 0; column (30.5, -10.5) has terrain 1.5
 *   above probe_top 1 and terrain blocks, so terrain_step_exceeded with y 1.5 and no source.
 * Fails when the source or the step height is dropped (shown in the report).
 */
static void floor_answers(const ov_static_world *world) {
    ov_floor_answer f;
    CHECK(ov_static_world_floor_at(world, 12, -10, 1, 1, 1, &f) == OV_OK && f.ok && f.error == OV_WORLD_NONE && f.has_y &&
          near(f.y, 0.4, 1e-6) && f.has_source && f.source == slab_id && f.has_terrain_y && f.terrain_y == 0.0,
          "floor_at slab: ok %d y %g source %d terrain %d %g", f.ok, f.y, f.source, f.has_terrain_y, f.terrain_y);
    CHECK(ov_static_world_floor_at(world, 30.5, -10.5, 1, 1, 1, &f) == OV_OK && !f.ok && f.error == OV_WORLD_TERRAIN_STEP_EXCEEDED &&
          f.has_y && near(f.y, 1.5, 1e-9) && !f.has_source && f.source == OV_WORLD_NO_ID && !f.has_terrain_y,
          "floor_at cliff: ok %d error %d y %g", f.ok, f.error, f.y);
}

/*
 * Protects: settle_spawn settles onto the highest floor under the headroom.
 * Truth: SA settle_spawn (SA:639-650) by hand: (12, 1.5, -10) has ceiling 1.5 + 2 = 3.5; terrain 0
 *   and the slab top 0.4 are under it, the slab is higher, and the body box at feet y 0.4 starts at
 *   0.901, clear of the slab: ok, grounded, y 0.4, source "slab".
 * Fails when grounded or the source is dropped (shown in the report).
 */
static void spawn(const ov_static_world *world) {
    ov_world_answer a;
    const double p[3] = {12, 1.5, -10};
    CHECK(ov_static_world_settle_spawn(world, p, &a) == OV_OK && a.ok && a.grounded && near(a.position[1], 0.4, 1e-6) &&
          a.position[0] == 12 && a.position[2] == -10 && a.has_floor_y && near(a.floor_y, a.position[1], 0.0) &&
          a.has_floor_source && a.floor_source == slab_id, "spawn: ok %d error %d y %g source %d", a.ok, a.error, a.position[1], a.floor_source);
}

/*
 * Protects: ov_move_step() collides against a static world through ov_static_world_query() with no
 *   host code: a strafing actor stops at the mesh wall, and a falling actor lands on the hull top.
 * Truth: hand-derived from the world: the wall plane is x = 6 and the body radius 0.21, so the
 *   feet can never pass x = 5.79; 40 ticks of strafing right (+x at yaw 0) from x 5 reach the wall
 *   (the run reaches 6 m/s, ov_core_c_test.c, far more than 0.79 m in 1.28 s), so the actor ends
 *   in (5.5, 5.79]. Landing: from (12, 0.41, -10) at rest in the air, one 0.032 s tick falls
 *   -20 * 0.032^2 = 0.02048 m (ov_core_c_test.c), below the slab top 0.4, and SA's floor rule
 *   raises the feet onto it.
 * Fails when the adapter ignores the answer's position, or the world has no wall (shown).
 */
static void move_through_adapter(const ov_static_world *world) {
    ov_movement_parameters p;
    ov_movement_parameters_default(&p);
    ov_actor_state actor = {{5, 0, -10}, {0, 0, 0}, 0.0, 1, 1, 0, 0, 0, OV_JUMP_INITIAL_SINCE_CONTACT, 0, 0};
    const ov_actor_input strafe = {1.0, 0.0, 0.0, 0};
    for (int i = 0; i < 40; ++i) {
        const int rc = ov_move_step(&p, &actor, 1, &strafe, 0.032, ov_static_world_query, (void *)world);
        if (rc != OV_OK) { CHECK(0, "strafe tick %d returned %d", i, rc); break; }
    }
    CHECK(actor.position[0] > 5.5 && actor.position[0] <= 5.79 + 1e-9 && near(actor.position[2], -10, 1e-9),
          "strafe into wall: x %.9f z %.9f", actor.position[0], actor.position[2]);

    ov_actor_state faller = {{12, 0.41, -10}, {0, 0, 0}, 0.0, 0, 0, 0, 0, 0, OV_JUMP_INITIAL_SINCE_CONTACT, 0, 0};
    const ov_actor_input still = {0.0, 0.0, 0.0, 0};
    const int rc = ov_move_step(&p, &faller, 1, &still, 0.032, ov_static_world_query, (void *)world);
    CHECK(rc == OV_OK && near(faller.position[1], 0.4, 1e-6) && faller.static_grounded,
          "landing: rc %d y %.9f grounded %d", rc, faller.position[1], faller.static_grounded);

    ov_query_result r;
    CHECK(ov_static_world_query(0, actor.position, actor.velocity, 1, &r) != 0, "adapter refuses a NULL world");
}

int main(void) {
    abi_guard();
    error_strings();
    refusals();
    ids_and_phase();
    ov_static_world *world = build_world();
    CHECK(world && ov_static_world_finish(world) == OV_OK, "finish");
    hull_step(world);
    mesh_wall(world);
    box_hit(world);
    floor_answers(world);
    spawn(world);
    move_through_adapter(world);
    ov_static_world_free(world);
    if (failures) { fprintf(stderr, "%d failures\n", failures); return 1; }
    puts("ov_static_world_c checks passed");
    return 0;
}
