#include "native_core/ordered_workers.hpp"
#include "native_core/runtime.hpp"

#include <cstdio>
#include <vector>

using namespace native_core;

namespace {
int failures = 0;

void check(bool ok, const char *label) {
    if (!ok) {
        ++failures;
        std::fprintf(stderr, "FAILED %s\n", label);
    }
}

MovementParameters with_count(int jump_count) {
    MovementParameters p;
    p.jump_count = jump_count;
    return p;
}

/// One tick of the rule; contact counts as both the run and the jump surface.
bool tick(JumpState &state, bool held, bool contact, const MovementParameters &p) {
    const JumpStep step = step_jump(state, held, contact, contact, p);
    state = step.state;
    return step.launched;
}

/// Walks on the ground for three ticks without jumping, so the counters are
/// the settled ground values (delay 0, since_contact 0, presses 0).
JumpState settled_on_ground(const MovementParameters &p) {
    JumpState state;
    for (int i = 0; i < 3; ++i) tick(state, false, true, p);
    return state;
}
} // namespace

int main() {
    const MovementParameters defaults;
    check(defaults.jump_delay_ticks == 10 && defaults.jump_skip_contacts_max == 8 && defaults.jump_count == 1,
          "defaults_are_original");

    // Protects: the edge grace of a ground jump after walking off a ledge.
    // Truth: hand-derived from canJump (0x48a12f: delay == 0 && since_contact
    // < 8, limit at 0x48a139) and the airborne count (0x495b28: since_contact
    // += 1 per airborne tick). On airborne tick k since_contact is k - 1 when
    // canJump runs, so ticks 1..8 jump and tick 9 does not.
    for (int k = 1; k <= 9; ++k) {
        JumpState state = settled_on_ground(defaults);
        bool launched = false;
        for (int t = 1; t <= k; ++t) {
            const bool jumped = tick(state, t == k, false, defaults);
            if (t < k) check(!jumped, "ledge_no_jump_before_press");
            launched = jumped;
        }
        char label[64];
        std::snprintf(label, sizeof label, "ledge_airborne_tick_%d_%s", k, k <= 8 ? "allowed" : "refused");
        check(launched == (k <= 8), label);
    }

    // Protects: the jump delay while jump is held on the ground.
    // Truth: hand-derived from the jump (0x4959a5..0x4959cb: delay = 10) and
    // the contact countdown (0x495ae6: delay -= 1 per contact tick): delay is
    // 0 again after 10 contact ticks, so with contact every tick and the key
    // held the jumps land every jump_delay + 1 ticks. A new actor starts with
    // since_contact 15 (Player constructor 0x48c988..0x48cb21, store 0x48c994), which is not
    // below 8 (0x48a12f), so tick 0 cannot jump; its contact tick sets since_contact to 0 and
    // delay stays 0, so the first jump is tick 1, then 12, 23 and 34.
    {
        check(JumpState{}.since_contact == 15 && JumpState{}.delay == 0 && JumpState{}.presses == 0 &&
                  JumpState{}.contact_timer == 0,
              "new_actor_counters_are_the_constructor_values");
        JumpState state;
        std::vector<int> jumps;
        for (int t = 0; t < 40; ++t)
            if (tick(state, true, true, defaults)) jumps.push_back(t);
        check(jumps == std::vector<int>({1, 12, 23, 34}), "held_on_ground_every_11_ticks_after_the_first_contact");
    }
    // Protects: a new actor with the key held in mid-air (never touched a surface) cannot jump.
    // Truth: since_contact 15 is not below 8 (0x48a12f) and presses is 0 until a release.
    {
        JumpState state;
        bool any = false;
        for (int t = 0; t < 20; ++t) any = tick(state, true, false, defaults) || any;
        check(!any, "new_actor_cannot_jump_in_mid_air");
    }

    // Protects: an N = 2 air jump needs a release and the delay in airborne ticks.
    // Truth: hand-derived from the multi-jump test (0x48a147..0x48a172:
    // presses even, since_contact - 8 >= delay, presses < 2N). After the
    // ground jump delay = 10, since_contact = 8, presses = 1; a release makes
    // presses 2 (0x495b2e..0x495b3f) and since_contact reaches 8 + 10 when
    // canJump runs on airborne tick 11, so a press on tick 10 is refused and one
    // on tick 11 jumps. Held without release, presses stays odd: no air jump.
    {
        const MovementParameters p = with_count(2);
        for (int k : {10, 11}) {
            JumpState state = settled_on_ground(p);
            check(tick(state, true, true, p), "n2_ground_jump");
            bool launched = false;
            for (int t = 1; t <= k; ++t) launched = tick(state, t == k, false, p);
            check(launched == (k == 11), k == 10 ? "n2_air_jump_tick_10_refused" : "n2_air_jump_tick_11_allowed");
        }
        JumpState held = settled_on_ground(p);
        tick(held, true, true, p);
        bool any = false;
        for (int t = 1; t <= 40; ++t) any = tick(held, true, false, p) || any;
        check(!any, "n2_no_air_jump_without_release");
    }

    // Protects: the number of air jumps after walking off a ledge with N jumps.
    // Truth: hand-derived. Airborne tick 1 with the key up sets presses = 1 (the
    // constant, 0x494b82) and the release bump (0x495b28..0x495b3f) makes it 2 in
    // the same tick, for every N. Each air jump adds 1 and its release 1, so
    // presses runs 2 -> 3 -> 4 -> 5 -> 6 and the multi-jump gate (presses < 2N)
    // closes at 2N: N = 2 closes at 4 after one jump; N = 3 allows a second jump
    // at presses 4 and closes at 6. delay stays 10 in the air: jump 1 on tick 2
    // (ground jump, since_contact 1 < 8), jump 2 on tick 14 (since_contact 8 + 11
    // after the release on 13, minus 8 = 11 >= 10). Pressing on every even tick
    // for 60 ticks gives 1 air jump for N = 2 and 2 for N = 3.
    for (int n : {2, 3}) {
        const MovementParameters p = with_count(n);
        JumpState state = settled_on_ground(p);
        int count = 0;
        for (int t = 1; t <= 60; ++t) count += tick(state, t % 2 == 0, false, p) ? 1 : 0;
        check(count == (n == 2 ? 1 : 2), n == 2 ? "walk_off_n2_one_air_jump" : "walk_off_n3_two_air_jumps");
    }

    // Protects: the run-surface-free counter grows by 1 per airborne tick, whatever N is.
    // Truth: 0x494b5a adds 1 (not the jump count); it is 0 on a run surface (0x4946ea).
    {
        const MovementParameters p = with_count(3);
        JumpState state = settled_on_ground(p);
        for (int t = 0; t < 4; ++t) tick(state, false, false, p);
        check(state.contact_timer == 4, "contact_timer_grows_by_one_per_airborne_tick");
        tick(state, false, true, p);
        check(state.contact_timer == 0, "contact_timer_resets_on_a_run_surface");
    }

    // Protects: step_jump reports the mid-air branch only when presses > 0 before the jump adds 1, and the
    //   speed refusal is tested only after canJump: a held key that canJump refuses runs the counter block
    //   whatever the speed, and one that canJump allows is refused and skips it.
    // Truth: 0x4955fe (count <= 0 takes the ground branch 0x495900), 0x49560a (+0x910 != 0); key held
    //   0x494bbf, canJump 0x494be2 (fn 0x48a0f0) false -> 0x495ae2, only then 0x494bef..0x494c0a -> 0x495b47.
    //   Key held since the ground, walk-off tick: presses stays 0, timer 1: ground branch. Key up on the
    //   walk-off tick: presses 1 (0x494b82) then the release bump 2, but the jump needs the key: with the
    //   key held on the next tick, presses 2 > 0 and timer 2: mid-air. Above max on contact with
    //   {delay 3, since 4, presses 0, timer 0}, key held: timer 0 (0x4946ea); canJump fails (delay 3 != 0,
    //   presses 0), so the contact block runs: delay 3 - 1 = 2, since 0, presses 0 -> {2, 0, 0, 0}.
    //   Above max on contact with {0, 4, 0, 0}, key held: canJump passes (delay 0, since 4 < 8), so the
    //   jump is refused and the block is skipped: {0, 4, 0, 0} unchanged, not launched.
    {
        JumpState held_off = settled_on_ground(defaults);
        const JumpStep ground = step_jump(held_off, true, false, false, defaults);
        check(ground.launched && !ground.mid_air, "walk_off_with_key_held_takes_the_ground_branch");
        JumpState released = settled_on_ground(defaults);
        tick(released, false, false, defaults);
        const JumpStep air = step_jump(released, true, false, false, defaults);
        check(air.launched && air.mid_air, "after_a_release_the_jump_takes_the_mid_air_branch");
        const JumpStep blocked = step_jump(JumpState{3, 4, 0, 0}, true, true, true, defaults, true);
        check(!blocked.launched && blocked.state == JumpState{2, 0, 0, 0}, "above_max_without_canjump_runs_the_contact_block");
        const JumpStep refused = step_jump(JumpState{0, 4, 0, 0}, true, true, true, defaults, true);
        check(!refused.launched && refused.state == JumpState{0, 4, 0, 0}, "refused_jump_keeps_every_counter");
    }

    // Protects: prepare_motion() launches by the jump rule and returns the next
    // counters for the caller to carry; the old "rooted and not rising" gate
    // is gone. Truth: the held-on-ground count above (ticks 0 and 11) and
    // canJump (0x48a12f), which allows an airborne jump on tick 1 after leaving
    // the ground.
    {
        MovementState state;
        std::vector<int> jumps;
        for (int t = 0; t < 14; ++t) {
            const PreparedMotion motion = prepare_motion(state, {}, true, 0.032, true, true);
            if (motion.launched) jumps.push_back(t);
            state.jump = motion.jump;
        }
        check(jumps == std::vector<int>({1, 12}), "prepare_motion_carries_jump_delay");
        MovementState airborne;
        airborne.jump = JumpState{0, 0, 0, 0};  // just left the ground, not a new actor
        const PreparedMotion air = prepare_motion(airborne, {}, true, 0.032, false, false);
        check(air.launched && air.jump.since_contact == 8 && air.jump.delay == 10, "prepare_motion_edge_grace_jump");
    }

    // Protects: the grouped interaction step stores the jump counters in the
    // actor's next state. Truth: a ground jump sets delay 10, since_contact 8
    // and presses 1 (0x4959a5..0x4959cb).
    {
        OrderedWorkers pool(1);
        std::vector<InteractionActorInput> inputs(1);
        inputs[0].actor.id = "a";
        inputs[0].actor.jump = true;
        inputs[0].actor.state.jump = JumpState{0, 0, 0, 0};  // settled on the ground, not a new actor
        const auto results = advance_interaction_groups_ordered(inputs, 0.032, pool, {});
        check(results.size() == 1 && results[0].ok && results[0].state.jump == JumpState{10, 8, 1, 0} &&
                  inputs[0].actor.state.jump == JumpState{10, 8, 1, 0},
              "interaction_groups_carry_jump_state");
    }

    if (failures) return 1;
    std::printf("native jump timing checks passed\n");
    return 0;
}
