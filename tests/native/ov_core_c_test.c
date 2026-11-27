/*
 * Protects (second case, floor clamp): a falling actor that would cross y = 0 within one
 *   step is stopped at the floor by the static certifier instead of passing through it.
 * Truth: hand-derived. Original floor rule: OVMotionCertifier::certify
 *   (runtime/godot/motion/motion_certifier.cpp:20-94 before this move, now
 *   runtime/core/src/static_certifier.cpp "from.y + motion.y < 0.0"): the sweep is cut to
 *   motion.y = -from.y and the event time is -from.y / velocity.y. From y = 0.01 at rest in
 *   the air, one 0.032 s tick: vy = -20 * 0.032 = -0.64 m/s, free fall -0.02048 m (below
 *   the floor), clamped sweep -0.01 m, event at 0.01 / 0.64 = 0.015625 s, rest at y = 0.
 *   The query is open air (no floor of its own), so only the clamp keeps y at 0.
 * Fails when the clamp block ("from.y + motion.y < 0.0") is removed: the sweep is
 *   -0.02048 and the actor ends at y = -0.01048 (shown below).
 *
 * Protects (first case): the C interface runs prepare -> static solve -> post_solve, so a
 *   walking actor reaches the original ground run speed.
 * Truth: tests/native/run_speed_test.cpp "forward_from_rest_sequence" (original
 *   Player::updateMove 0x49437d..0x494b2b): from rest at 1.28 m/s per 0.032 s
 *   tick, capped at 6.0 m/s forward (-Z) after 5 ticks; 10 ticks stay at 6.0.
 * Fails when prepare is skipped (velocity left at rest) and, with
 *   -DOV_TEST_SKIP_PREPARE, when run_force is zero so no acceleration applies.
 */
#include "native_core/ov_core_c.h"

#include <math.h>
#include <stdio.h>

/* Flat ground at y = 0: a sweep keeps x and z, clamps y to 0, grounded when on or below it. */
static int flat_ground(void *user, const double o[3], const double d[3], int grounded,
                       ov_query_result *out) {
    (void)user; (void)grounded;
    out->ok = 1; out->error = OV_QUERY_NONE;
    out->position[0] = o[0] + d[0];
    out->position[1] = o[1] + d[1] < 0.0 ? 0.0 : o[1] + d[1];
    out->position[2] = o[2] + d[2];
    out->grounded = out->position[1] <= 0.0;
    out->has_normal = out->grounded;
    out->normal[0] = 0.0; out->normal[1] = 1.0; out->normal[2] = 0.0;
    return 0;
}

/* Open air: no floor of its own; records the y displacement of every sweep (not probes). */
typedef struct { int calls; double sweep_y[8]; } air_log;
static int open_air(void *user, const double o[3], const double d[3], int grounded,
                    ov_query_result *out) {
    air_log *log = (air_log *)user; (void)grounded;
    if (log->calls < 8) log->sweep_y[log->calls] = d[1];
    log->calls++;
    out->ok = 1; out->error = OV_QUERY_NONE;
    for (int i = 0; i < 3; ++i) out->position[i] = o[i] + d[i];
    out->grounded = out->position[1] <= 0.0;
    out->has_normal = 0;
    return 0;
}

static int fall_onto_floor(void) {
    ov_movement_parameters p;
    ov_movement_parameters_default(&p);
    ov_actor_state actor = {{0, 0.01, 0}, {0, 0, 0}, 0.0, 0, 0, 0, 0};
    const ov_actor_input input = {0.0, 0.0, 0.0, 0};
    air_log log = {0, {0}};
    int rc = ov_move_step(&p, &actor, 1, &input, 0.032, open_air, &log);
    if (rc != OV_OK) { fprintf(stderr, "FAILED fall returned %d\n", rc); return 1; }
    /* call 0 is the ground probe (-0.001); call 1 is the first certified sweep: -from.y = -0.01 */
    if (fabs(log.sweep_y[1] + 0.01) > 1e-12 || fabs(actor.position[1]) > 1e-12) {
        fprintf(stderr, "FAILED fall: first sweep y %g (expected -0.01), rest y %g (expected 0)\n",
                log.sweep_y[1], actor.position[1]);
        return 1;
    }
    return 0;
}

/*
 * Protects (third case, jump counters): ov_movement_parameters_default() gives the original
 *   jump timing and ov_move_step() writes the next jump counters back into the actor state.
 * Truth: PlayerData jumpDelay default 10 (0x48c329) and the canJump limit 8 (0x48a139); a
 *   ground jump sets delay 10, since_contact 8 and presses 1 (0x4959a5..0x4959cb).
 */
static int jump_counters_carried(void) {
    ov_movement_parameters p;
    ov_movement_parameters_default(&p);
    if (p.jump_delay_ticks != 10 || p.jump_skip_contacts_max != 8 || p.jump_count != 1) {
        fprintf(stderr, "FAILED jump defaults %d %d %d\n", p.jump_delay_ticks, p.jump_skip_contacts_max, p.jump_count);
        return 1;
    }
    ov_actor_state actor = {{0, 0, 0}, {0, 0, 0}, 0.0, 1, 1, 0, 0};
    const ov_actor_input input = {0.0, 0.0, 0.0, 1};
    if (ov_move_step(&p, &actor, 1, &input, 0.032, flat_ground, 0) != OV_OK) return 1;
    if (actor.jump_delay != 10 || actor.jump_since_contact != 8 || actor.jump_presses != 1 || actor.position[1] <= 0.0) {
        fprintf(stderr, "FAILED jump counters %d %d %d, y %g\n", actor.jump_delay, actor.jump_since_contact,
                actor.jump_presses, actor.position[1]);
        return 1;
    }
    return 0;
}

/*
 * Protects: the ABI guard a foreign binding checks at startup: the size functions and the
 *   version function report what the header's structs and macro are in this consumer.
 * Truth: hand-derived layout on LP64 (8-byte double, 4-byte int, structs aligned to 8), not
 *   sizeof of the code under test:
 *   ov_movement_parameters: 13 doubles (104) + 3 ints (12) = 116, padded to 120.
 *   ov_actor_state: 7 doubles (56) + 4 ints (16) + 4 jump ints (16) = 88.
 *   ov_actor_input: 3 doubles (24) + 1 int (4) = 28, padded to 32.
 *   ov_query_result: 2 ints (8) + position 24 = 32; 2 ints (8) = 40; normal 24 = 64;
 *   has_floor int (4) = 68, padded to 72 for floor_y; + double (8) = 80.
 *   A layout change must bump OV_CORE_ABI_VERSION and these numbers together.
 * Fails when any size function or ov_core_abi_version() returns another value, or when a field
 *   is added to a struct (shown by adding one int to ov_actor_state: 88 becomes 96).
 */
#define OV_EXPECTED_ABI_VERSION 1
#define OV_EXPECTED_MOVEMENT_PARAMETERS_SIZE 120u
#define OV_EXPECTED_ACTOR_STATE_SIZE 88u
#define OV_EXPECTED_ACTOR_INPUT_SIZE 32u
#define OV_EXPECTED_QUERY_RESULT_SIZE 80u
static int abi_guard(void) {
    if (ov_core_abi_version() != OV_EXPECTED_ABI_VERSION || OV_CORE_ABI_VERSION != OV_EXPECTED_ABI_VERSION ||
        ov_movement_parameters_size() != OV_EXPECTED_MOVEMENT_PARAMETERS_SIZE ||
        ov_actor_state_size() != OV_EXPECTED_ACTOR_STATE_SIZE ||
        ov_actor_input_size() != OV_EXPECTED_ACTOR_INPUT_SIZE ||
        ov_query_result_size() != OV_EXPECTED_QUERY_RESULT_SIZE ||
        sizeof(ov_movement_parameters) != OV_EXPECTED_MOVEMENT_PARAMETERS_SIZE ||
        sizeof(ov_actor_state) != OV_EXPECTED_ACTOR_STATE_SIZE ||
        sizeof(ov_actor_input) != OV_EXPECTED_ACTOR_INPUT_SIZE ||
        sizeof(ov_query_result) != OV_EXPECTED_QUERY_RESULT_SIZE) {
        fprintf(stderr, "FAILED abi guard version %d sizes %zu %zu %zu %zu\n", ov_core_abi_version(),
                ov_movement_parameters_size(), ov_actor_state_size(), ov_actor_input_size(), ov_query_result_size());
        return 1;
    }
    return 0;
}

int main(void) {
    if (abi_guard()) return 1;
    if (fall_onto_floor()) return 1;
    if (jump_counters_carried()) return 1;
    ov_movement_parameters p;
    ov_movement_parameters_default(&p);
#ifdef OV_TEST_SKIP_PREPARE
    p.run_force = 0.0; /* stands in for a skipped prepare: no run acceleration is applied */
#endif
    ov_actor_state actor = {{0, 0, 0}, {0, 0, 0}, 0.0, 1, 1, 0, 0};
    const ov_actor_input input = {0.0, 1.0, 0.0, 0};
    for (int i = 0; i < 10; ++i) {
        int rc = ov_move_step(&p, &actor, 1, &input, 0.032, flat_ground, 0);
        if (rc != OV_OK) { fprintf(stderr, "FAILED step %d returned %d\n", i, rc); return 1; }
    }
    const double speed = -actor.velocity[2];
    if (fabs(speed - 6.0) > 0.001 || fabs(actor.velocity[0]) > 1e-9 || !actor.static_grounded) {
        fprintf(stderr, "FAILED speed %g (expected 6.0), grounded %d\n", speed, actor.static_grounded);
        return 1;
    }
    puts("ov_core_c checks passed");
    return 0;
}
