// UNB-014 parity table: the core ground run rule against a float32 model of
// the 2015 client's Player::updateMove on flat ground (speed 0x49437d..0x494552,
// target 0x494839..0x494a0f, clamp 0x494a11..0x494b2b, vel += acc 0x495bc5).
#include "native_core/motion_diagnostics.hpp"
#include "native_core/runtime.hpp"

#include <cassert>
#include <cmath>
#include <cstdio>
#include <limits>
#include <vector>

using namespace native_core;

namespace {

constexpr double tick = 0.032;
constexpr double tolerance = 0.001;
int failures = 0;

void check(bool condition, const char *label, double x, double y) {
    if (!condition) {
        ++failures;
        std::fprintf(stderr, "FAILED %s for move (%g, %g)\n", label, x, y);
    }
}

/// Planar velocity in Torque object axes (x right, y forward) at yaw 0.
struct Planar { float x{}; float y{}; };

/// One original tick on a flat run surface with contact normal +z, in the
/// binary's float32 arithmetic. Gravity is removed into the surface with its
/// 0.002 residual kept in acc.z (0x4946e6..0x4947d9) and vertical velocity is
/// held at zero by the flat contact, so the clamp sees that residual.
Planar original_tick(Planar velocity, float move_x, float move_y) {
    const float along = 0.0f < move_y ? 6.0f * move_y : 5.0f * std::fabs(move_y);
    const float side = 6.0f * std::fabs(move_x);
    const float move_speed = side < along ? along : side;
    float acc_z = static_cast<float>(1.0f * -20.0f * 0.03200000151991844);
    const float vd = -acc_z;
    if (vd > 0.0f) acc_z = static_cast<float>(acc_z + (vd + 0.0020000000949949026));
    if (std::fabs(acc_z) < 9.999999747378752e-05) acc_z = 0.0f;
    float pv_x = move_x, pv_y = move_y;
    const float pvl = std::sqrt(pv_x * pv_x + pv_y * pv_y);
    if (pvl != 0.0f) {
        pv_x *= move_speed / pvl;
        pv_y *= move_speed / pvl;
    }
    float run_x = pv_x - velocity.x, run_y = pv_y - velocity.y, run_z = -acc_z;
    const float run_speed = std::sqrt(run_x * run_x + run_y * run_y + run_z * run_z);
    const float max_acc = static_cast<float>(360.0f / 9.0f * 0.03200000151991844);
    if (max_acc < run_speed) {
        const float scale = max_acc / run_speed;
        run_x *= scale;
        run_y *= scale;
    }
    return {velocity.x + run_x, velocity.y + run_y};
}

/// One core tick of a rooted, statically grounded actor.
Vec3 core_tick(Vec3 velocity, double move_x, double move_y) {
    MovementState state;
    state.velocity = velocity;
    state.grounded = state.static_grounded = true;
    const RunTarget target = original_run_target(move_x, move_y, 0.0);
    const PreparedMotion motion = prepare_motion(state, target.velocity, false, tick, true, true);
    return {motion.velocity.x, 0.0, motion.velocity.z};
}

/// Godot world velocity at yaw 0 of a Torque planar velocity: (x, 0, -y).
Vec3 godot(Planar value) { return {value.x, 0.0, -static_cast<double>(value.y)}; }

bool near(Vec3 a, Vec3 b) { return length(a - b) <= tolerance; }

/// Compares per-tick velocity change of core and model for `ticks` ticks.
void compare_sequence(double x, double y, Vec3 start, int ticks, const char *label) {
    Vec3 core = start;
    Planar model{static_cast<float>(start.x), static_cast<float>(-start.z)};
    for (int i = 0; i < ticks; ++i) {
        const Vec3 next_core = core_tick(core, x, y);
        const Planar next_model = original_tick(model, static_cast<float>(x), static_cast<float>(y));
        check(near(next_core - core, godot(next_model) - godot(model)), label, x, y);
        check(length(next_core - core) <= 360.0 / 9.0 * tick + 1e-9, "per_tick_change_within_run_force_limit", x, y);
        core = next_core;
        model = next_model;
    }
    check(near(core, godot(model)), label, x, y);
}

struct Row {
    double x, y;
    double speed;
    RunSpeedAxis axis;
};

} // namespace

int main() {
    const std::vector<Row> table{
        {0.0, 1.0, 6.0, RunSpeedAxis::Forward},
        {0.0, -1.0, 5.0, RunSpeedAxis::Backward},
        {1.0, 0.0, 6.0, RunSpeedAxis::Side},
        {-1.0, 0.0, 6.0, RunSpeedAxis::Side},
        {1.0, 1.0, 6.0, RunSpeedAxis::Side},     // forward 6 ties side 6; side kept
        {-1.0, 1.0, 6.0, RunSpeedAxis::Side},
        {1.0, -1.0, 6.0, RunSpeedAxis::Side},    // backward diagonal: max(5, 6)
        {-1.0, -1.0, 6.0, RunSpeedAxis::Side},
        {0.5, 0.5, 3.0, RunSpeedAxis::Side},     // analog half diagonal
        {0.25, 0.75, 4.5, RunSpeedAxis::Forward},
        {0.3, -0.6, 3.0, RunSpeedAxis::Backward},
        {0.0, 0.5, 3.0, RunSpeedAxis::Forward},
        {0.7, 0.0, 4.2, RunSpeedAxis::Side},
        {0.0, -0.4, 2.0, RunSpeedAxis::Backward},
    };
    for (const Row &row : table) {
        const RunTarget target = original_run_target(row.x, row.y, 0.0);
        check(std::abs(target.speed - row.speed) <= 1e-12, "target_speed", row.x, row.y);
        check(target.axis == row.axis, "winning_axis", row.x, row.y);
        const double magnitude = std::hypot(row.x, row.y);
        const Vec3 expected{row.x / magnitude * row.speed, 0.0, -row.y / magnitude * row.speed};
        check(length(target.velocity - expected) <= 1e-12, "target_direction_is_raw_input_normalized", row.x, row.y);

        // Steady state from rest, and against the model.
        Vec3 velocity{};
        Planar model{};
        for (int i = 0; i < 40; ++i) {
            velocity = core_tick(velocity, row.x, row.y);
            model = original_tick(model, static_cast<float>(row.x), static_cast<float>(row.y));
        }
        check(std::abs(length(velocity) - row.speed) <= tolerance, "steady_state_speed", row.x, row.y);
        check(near(velocity, godot(model)), "steady_state_matches_original", row.x, row.y);

        compare_sequence(row.x, row.y, {}, 12, "accelerating_from_rest_delta");
        // Reversing from the steady state of the opposite input.
        const Vec3 opposite = original_run_target(-row.x, -row.y, 0.0).velocity;
        compare_sequence(row.x, row.y, opposite, 16, "reversing_delta");
    }

    // Forward from rest: 1.28 m/s per 32 ms tick up to 6 m/s.
    const std::vector<double> forward{1.28, 2.56, 3.84, 5.12, 6.0, 6.0};
    Vec3 velocity{};
    for (double expected : forward) {
        velocity = core_tick(velocity, 0.0, 1.0);
        check(std::abs(-velocity.z - expected) <= tolerance && std::abs(velocity.x) <= 1e-12, "forward_from_rest_sequence", 0.0, 1.0);
    }
    // Reversing forward 6 m/s to backward: full 1.28 m/s steps until 5 m/s backward.
    velocity = {0.0, 0.0, -6.0};
    for (int i = 0; i < 8; ++i) {
        const Vec3 next = core_tick(velocity, 0.0, -1.0);
        check(std::abs((next.z - velocity.z) - 1.28) <= tolerance, "reverse_full_steps", 0.0, -1.0);
        velocity = next;
    }
    velocity = core_tick(velocity, 0.0, -1.0);
    check(std::abs(velocity.z - 5.0) <= tolerance, "reverse_reaches_backward_cap", 0.0, -1.0);

    // Yaw rotates the local target like a Godot node's rotation.y.
    const double quarter = std::acos(-1.0) / 2.0;
    check(length(original_run_target(0.0, 1.0, quarter).velocity - Vec3{-6.0, 0.0, 0.0}) <= 1e-12, "yaw_quarter_forward", 0.0, 1.0);
    check(length(original_run_target(1.0, 0.0, quarter).velocity - Vec3{0.0, 0.0, -6.0}) <= 1e-12, "yaw_quarter_side", 1.0, 0.0);

    // Out-of-range input clamps; zero and non-finite input stop.
    check(original_run_target(0.0, 3.0, 0.0).speed == 6.0, "input_clamped", 0.0, 3.0);
    const double nan = std::numeric_limits<double>::quiet_NaN();
    for (const RunTarget &target : {original_run_target(0.0, 0.0, 0.0), original_run_target(nan, 1.0, 0.0),
                                     original_run_target(0.0, 1.0, std::numeric_limits<double>::infinity())})
        check(target.speed == 0.0 && target.axis == RunSpeedAxis::None && target.velocity == Vec3{}, "no_input_no_target", 0.0, 0.0);

    // Parameters are the datablock defaults and drive the clamp.
    const MovementParameters p;
    check(p.run_force == 360.0 && p.mass == 9.0 && p.run_acceleration() == 40.0, "run_force_defaults", 0.0, 0.0);
    check(p.max_forward_speed == 6.0 && p.max_backward_speed == 5.0 && p.max_side_speed == 6.0, "speed_defaults", 0.0, 0.0);

    // Recorded rule inputs: raw move, both candidates, direction, pre-clamp demand and clamp flag.
    {
        ActorMotionDiagnostics d;
        const RunTarget t = original_run_target_recorded(1.0, -0.5, 0.0, {}, &d);
        check(d.run_move.present && d.run_move.value == Vec3{1.0, -0.5, 0.0}, "records_move", 1.0, -0.5);
        check(d.run_forward_speed.present && std::abs(d.run_forward_speed.value - 2.5) <= 1e-12, "records_backward_candidate", 1.0, -0.5);
        check(d.run_side_speed.present && std::abs(d.run_side_speed.value - 6.0) <= 1e-12, "records_side_candidate", 1.0, -0.5);
        check(std::abs(d.run_speed.value - t.speed) <= 1e-12 && std::abs(d.run_speed.value - std::max(d.run_forward_speed.value, d.run_side_speed.value)) <= 1e-12, "speed_is_max_of_candidates", 1.0, -0.5);
        check(length(d.run_direction.value - Vec3{1.0 / std::hypot(1.0, 0.5), -0.5 / std::hypot(1.0, 0.5), 0.0}) <= 1e-12, "records_direction", 1.0, -0.5);

        MovementState rest;
        rest.grounded = rest.static_grounded = true;
        ActorMotionDiagnostics from_rest;
        prepare_motion_recorded(rest, {0.0, 0.0, -6.0}, false, 0.032, true, true, {}, &from_rest);
        check(std::abs(from_rest.run_demand.value - 6.0) <= 1e-12 && from_rest.run_clamped.value &&
              std::abs(from_rest.acceleration_limit.value - 1.28) <= 1e-12, "demand_above_limit_is_clamped", 0.0, 0.0);
        ActorMotionDiagnostics near_target;
        rest.velocity = {0.0, 0.0, -5.5};
        prepare_motion_recorded(rest, {0.0, 0.0, -6.0}, false, 0.032, true, true, {}, &near_target);
        check(std::abs(near_target.run_demand.value - 0.5) <= 1e-12 && !near_target.run_clamped.value, "demand_below_limit_is_not_clamped", 0.0, 0.0);
    }

    if (failures) {
        std::fprintf(stderr, "%d run speed checks failed\n", failures);
        return 1;
    }
    std::puts("run speed parity checks passed");
    return 0;
}
