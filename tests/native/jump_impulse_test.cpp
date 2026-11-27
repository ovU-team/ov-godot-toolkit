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

    // Protects: a ground jump ADDS the impulse to the tick's sum with gravity instead of replacing vy,
    //   from static ground too (no special case).
    // Truth: hand-derived from 0x494566..0x494591, 0x495bc5..0x495bef and 0x4954dc..0x4954f7: gravity
    //   20 * 0.032 = 0.64; previous vy -1: vy = -1 - 0.64 + 85/9 = 7.804444..; previous vy 0 on static
    //   ground: vy = 0 - 0.64 + 85/9 = 8.804444...
    {
        MovementState s = settled(-1.0);
        const auto m = prepare_motion(s, {}, true, tick, true, false);
        check(m.launched && near(m.velocity.y, -1.0 - 0.64 + impulse), "ground_jump_adds_to_previous_vy_and_gravity");
        const auto from_static = prepare_motion(settled(), {}, true, tick, true, true);
        check(from_static.launched && near(from_static.velocity.y, -0.64 + impulse), "static_ground_jump_includes_the_gravity_term");
    }

    // Protects: a jump is refused above maxJumpSpeed and scaled between min and max.
    // Truth: 0x494bef..0x494c27 with min 2, max 10: vy 11 refuses; vy 6 gives scale 1 - (6-2)/(10-2) = 0.5,
    //   so vy = 6 - 0.64 + 0.5 * 85/9 = 10.082222..; vy 11 with the key held and max 10 falls to 10.36.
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

    // Protects: the speed refusal applies only when the key is held and canJump passes; then it skips the
    //   whole counter block (no delay countdown, no since_contact reset or increment, no release bump) and
    //   keeps the walk-off update. A held key that canJump refuses runs the block at any speed.
    // Truth: key held 0x494bbf, canJump 0x494be2 (fn 0x48a0f0) false -> 0x495ae2; only then
    //   0x494bef..0x494c0a -> 0x495b47, past 0x495ae2..0x495b45; the walk-off update 0x494b77..0x494b82
    //   runs before. Max 10, vy 11, key held. On contact {delay 3, since 4, presses 0, timer 0}: canJump
    //   fails (delay 3 != 0, presses 0), so the contact block runs: delay 2, since 0, presses 0 ->
    //   {2, 0, 0, 0}. Airborne {0, 4, 1, 2}: timer + 1 of the walk-off (presses 1 stays), canJump passes
    //   (delay 0, since 4 < 8), so the jump is refused: {0, 4, 1, 3} (the airborne block would make since 5).
    {
        MovementParameters p;
        p.max_jump_speed = 10.0;
        MovementState contact = settled(11.0);
        contact.jump = JumpState{3, 4, 0, 0};
        const auto on_contact = prepare_motion(contact, {}, true, tick, true, false, p);
        check(!on_contact.launched && on_contact.jump == JumpState{2, 0, 0, 0}, "above_max_without_canjump_runs_the_contact_block");
        MovementState air = settled(11.0);
        air.jump = JumpState{0, 4, 1, 2};
        const auto in_air = prepare_motion(air, {}, true, tick, false, false, p);
        check(!in_air.launched && in_air.jump == JumpState{0, 4, 1, 3}, "refused_jump_skips_the_airborne_counts");
    }

    // Protects: the mid-air branch needs presses > 0 before the jump adds 1; without it the jump takes
    //   the ground branch and keeps a downward vy.
    // Truth: 0x4955fe (count <= 0 goes to the ground branch 0x495900), then +0x910 != 0 at 0x49560a.
    //   Ground branch, key held since the ground (counters 0, vy -5): vy = -5 - 0.64 + 85/9 = 3.804444..
    //   Mid-air branch, N = 2, counters {delay 0, since 9, presses 2, timer 3} (released after a jump), vy -5
    //   raised to 0: vy = 0 - 0.64 + 85/9 = 8.804444..; vy 3 keeps it: 3 - 0.64 + 85/9 = 11.804444...
    {
        const auto edge = prepare_motion(settled(-5.0), {}, true, tick, false, false);
        check(edge.launched && near(edge.velocity.y, -5.0 - 0.64 + impulse), "edge_grace_jump_keeps_the_downward_vy");
        MovementParameters p;
        p.jump_count = 2;
        MovementState falling = settled(-5.0);
        falling.jump = JumpState{0, 9, 2, 3};
        const auto cleared = prepare_motion(falling, {}, true, tick, false, false, p);
        check(cleared.launched && near(cleared.velocity.y, -0.64 + impulse), "mid_air_jump_while_falling_starts_from_zero");
        MovementState rising = settled(3.0);
        rising.jump = JumpState{0, 9, 2, 3};
        const auto kept = prepare_motion(rising, {}, true, tick, false, false, p);
        check(kept.launched && near(kept.velocity.y, 3.0 - 0.64 + impulse), "mid_air_jump_while_rising_keeps_vy");
    }

    // Protects: a slope jump adds the horizontal part only when moving into the slope normal.
    // Truth: 0x495953..0x495977 with normal (0.6, 0.8, 0): vertical = -0.64 + 0.8 * 85/9 = 6.915556;
    //   intent +x gives dot 0.6 and planar x = run step 1.28 + 0.6 * 85/9 = 6.946667; intent -x gives dot
    //   -0.6: no addition, x = -1.28.
    {
        MovementState s = settled();
        s.jump_normal = {0.6, 0.8, 0.0};
        const auto into = prepare_motion(s, {6.0, 0.0, 0.0}, true, tick, true, true);
        check(near(into.velocity.y, -0.64 + 0.8 * impulse) && near(into.velocity.x, 1.28 + 0.6 * impulse), "slope_jump_into_the_normal_adds_horizontal");
        const auto away = prepare_motion(s, {-6.0, 0.0, 0.0}, true, tick, true, true);
        check(near(away.velocity.y, -0.64 + 0.8 * impulse) && near(away.velocity.x, -1.28), "slope_jump_away_adds_no_horizontal");
        const auto flat = prepare_motion(settled(), {6.0, 0.0, 0.0}, true, tick, true, true);
        check(near(flat.velocity.x, 1.28), "flat_jump_adds_no_horizontal");
    }

    // Protects: the horizontal jump part goes through horizontal drag.
    // Truth: 0x495bc5..0x495bef add it to the velocity, 0x495c11..0x495cad then resist: with resist_speed 2,
    //   c = 1.28 + 0.6 * 85/9 = 6.946667 and x = c - 1 * 0.032 * (c - 2) = 6.788373. Drag before the
    //   jump part (the run step 1.28 is below 2) would leave 6.946667.
    {
        MovementParameters p;
        p.resist_speed = 2.0;
        MovementState s = settled();
        s.jump_normal = {0.6, 0.8, 0.0};
        const auto m = prepare_motion(s, {6.0, 0.0, 0.0}, true, tick, true, true, p);
        check(std::abs(m.velocity.x - 6.788373) < 1e-6, "jump_horizontal_part_goes_through_drag");
    }

    // Protects: the power-up force modifier and the object scale enter the impulse as parameters.
    // Truth: 0x4954b6..0x4954f7: jumpForceMod 2 -> 85 * 2 / 9; scale_z 2 -> factor 0.25 * 2 + 0.75 = 1.25;
    //   vy = -0.64 + 2 * 85/9 * 1.25 = 22.971111...
    {
        MovementParameters p;
        p.jump_force_mod = 2.0;
        p.scale_z = 2.0;
        const auto m = prepare_motion(settled(), {}, true, tick, true, true, p);
        check(near(m.velocity.y, -0.64 + 2.0 * impulse * 1.25), "force_mod_and_scale_z_enter_the_impulse");
    }

    if (failures) return 1;
    std::printf("native jump impulse checks passed\n");
    return 0;
}
