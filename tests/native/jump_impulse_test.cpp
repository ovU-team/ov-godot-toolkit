#include "native_core/runtime.hpp"

#include <cmath>
#include <cstdio>

using namespace native_core;

namespace {
int failures = 0;

void check(bool ok, const char *label) {
    if (!ok) {
        ++failures;
        std::fprintf(stderr, "FAILED %s\n", label);
    }
}

bool near(double a, double b) { return std::abs(a - b) <= 1e-9; }

constexpr double tick = 0.032;
constexpr double impulse = 85.0 / 9.0;  // jumpForce 85 / mass 9 (0x4954dc..0x4954f7)

/// An actor settled on a jump surface (counters 0, not a new actor).
MovementState settled(double vy = 0.0) {
    MovementState s;
    s.jump = JumpState{0, 0, 0, 0};
    s.vertical_velocity = vy;
    return s;
}
}  // namespace

int main() {
    const MovementParameters defaults;
    check(near(defaults.jump_impulse(), impulse) && near(defaults.jump_vertical_factor(), 1.0) &&
              defaults.min_jump_speed == 500.0 && defaults.max_jump_speed == 1000.0 && defaults.jump_force_mod == 1.0,
          "defaults_are_the_cited_playerdata_values");

    // Protects: a ground jump ADDS the impulse to the tick's sum with gravity instead of replacing vy.
    // Truth: hand-derived from 0x494566..0x494591 and 0x4954dc..0x4954f7: on a support that is not
    //   static ground, previous vy -1, gravity 20 * 0.032 = 0.64: vy = -1 - 0.64 + 85/9 = 7.804444..;
    //   from static ground the gravity term is absent: vy = 0 + 85/9.
    {
        MovementState s = settled(-1.0);
        const auto m = prepare_motion(s, {}, true, tick, true, false);
        check(m.launched && near(m.velocity.y, -1.0 - 0.64 + impulse), "ground_jump_adds_to_previous_vy_and_gravity");
        const auto from_static = prepare_motion(settled(), {}, true, tick, true, true);
        check(from_static.launched && near(from_static.velocity.y, impulse), "static_ground_jump_is_the_impulse");
    }

    // Protects: a jump is refused above maxJumpSpeed and scaled between min and max.
    // Truth: 0x494bef..0x494c27 with min 2, max 10: vy 11 refuses; vy 6 gives scale 1 - (6-2)/(10-2) = 0.5,
    //   so vy = 6 - 0.64 + 0.5 * 85/9 = 10.082222..; vy 6 with the key refused (max 5) falls to 5.36.
    {
        MovementParameters p;
        p.min_jump_speed = 2.0;
        p.max_jump_speed = 10.0;
        const auto scaled = prepare_motion(settled(6.0), {}, true, tick, true, false, p);
        check(scaled.launched && near(scaled.velocity.y, 6.0 - 0.64 + 0.5 * impulse), "speed_scale_halves_the_impulse");
        const auto refused = prepare_motion(settled(11.0), {}, true, tick, true, false, p);
        check(!refused.launched && near(refused.velocity.y, 11.0 - 0.64) && refused.jump.delay == 0, "jump_above_max_is_refused");
        p.max_jump_speed = 5.0;
        const auto limit = prepare_motion(settled(5.0), {}, true, tick, true, false, p);
        check(limit.launched, "jump_at_exactly_max_is_allowed");
    }

    // Protects: the mid-air branch raises a downward vy to 0 before adding the impulse.
    // Truth: 0x49560a..0x495616: airborne (contact_timer becomes 1), vy -5 -> 0, then
    //   -0.64 + 85/9 = 8.804444..; a rising actor (vy 3) keeps it: 3 - 0.64 + 85/9.
    {
        const auto falling = prepare_motion(settled(-5.0), {}, true, tick, false, false);
        check(falling.launched && near(falling.velocity.y, -0.64 + impulse), "mid_air_jump_while_falling_starts_from_zero");
        const auto rising = prepare_motion(settled(3.0), {}, true, tick, false, false);
        check(rising.launched && near(rising.velocity.y, 3.0 - 0.64 + impulse), "mid_air_jump_while_rising_keeps_vy");
    }

    // Protects: a slope jump adds the horizontal part only when moving into the slope normal.
    // Truth: 0x495953..0x495977 with normal (0.6, 0.8, 0): vertical = 0.8 * 85/9 = 7.555556; intent +x
    //   gives dot 0.6 and planar x = run step 1.28 + 0.6 * 85/9 = 6.946667; intent -x gives dot -0.6: no
    //   addition, x = -1.28.
    {
        MovementState s = settled();
        s.jump_normal = {0.6, 0.8, 0.0};
        const auto into = prepare_motion(s, {6.0, 0.0, 0.0}, true, tick, true, true);
        check(near(into.velocity.y, 0.8 * impulse) && near(into.velocity.x, 1.28 + 0.6 * impulse), "slope_jump_into_the_normal_adds_horizontal");
        const auto away = prepare_motion(s, {-6.0, 0.0, 0.0}, true, tick, true, true);
        check(near(away.velocity.y, 0.8 * impulse) && near(away.velocity.x, -1.28), "slope_jump_away_adds_no_horizontal");
        const auto flat = prepare_motion(settled(), {6.0, 0.0, 0.0}, true, tick, true, true);
        check(near(flat.velocity.x, 1.28), "flat_jump_adds_no_horizontal");
    }

    // Protects: the power-up force modifier and the object scale enter the impulse as parameters.
    // Truth: 0x4954b6..0x4954f7: jumpForceMod 2 -> 85 * 2 / 9; scale_z 2 -> factor 0.25 * 2 + 0.75 = 1.25.
    {
        MovementParameters p;
        p.jump_force_mod = 2.0;
        p.scale_z = 2.0;
        const auto m = prepare_motion(settled(), {}, true, tick, true, true, p);
        check(near(m.velocity.y, 2.0 * impulse * 1.25), "force_mod_and_scale_z_enter_the_impulse");
    }

    if (failures) return 1;
    std::printf("native jump impulse checks passed\n");
    return 0;
}
