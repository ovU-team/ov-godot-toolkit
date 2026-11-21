/*
 * Protects: the C interface runs prepare -> static solve -> post_solve, so a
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

int main(void) {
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
