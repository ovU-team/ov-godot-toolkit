#include "native_core/motion_diagnostics.hpp"
#include "native_core/runtime.hpp"

#include <cassert>
#include <cstring>
#include <iostream>
#include <vector>

using namespace native_core;

namespace {
struct Tick { Vec3 intent; bool jump; };

// Scripted walk, jump, airborne steering and an over-speed run that engages drag.
std::vector<Tick> script() {
    std::vector<Tick> ticks;
    for (int i = 0; i < 300; ++i) {
        Vec3 intent{i < 120 ? 6.0 : (i < 200 ? -4.0 : 60.0), 0.0, i % 50 < 25 ? 2.0 : -3.0};
        ticks.push_back({intent, i == 40 || i == 150});
    }
    return ticks;
}

std::vector<MovementState> simulate(bool record, std::vector<ActorMotionDiagnostics> *out) {
    constexpr double seconds = 0.032;
    MovementState state;
    state.grounded = state.static_grounded = true;
    std::vector<MovementState> trace;
    for (const Tick &tick : script()) {
        ActorMotionDiagnostics diagnostics;
        const PreparedMotion motion = prepare_motion_recorded(state, tick.intent, tick.jump, seconds,
                                                              state.grounded, state.static_grounded, {},
                                                              record ? &diagnostics : nullptr);
        Vec3 next = state.position + motion.velocity * seconds;
        const bool landed = next.y <= 0.0;
        if (landed) next.y = 0.0;
        state.velocity = (next - state.position) / seconds;
        state.vertical_velocity = landed ? 0.0 : motion.velocity.y;
        state.position = next;
        state.grounded = state.static_grounded = landed;
        state.jump = motion.jump;
        trace.push_back(state);
        if (out) out->push_back(diagnostics);
    }
    return trace;
}

bool bitwise_equal(const std::vector<MovementState> &a, const std::vector<MovementState> &b) {
    if (a.size() != b.size()) return false;
    for (std::size_t i = 0; i < a.size(); ++i) {
        const double left[] = {a[i].position.x, a[i].position.y, a[i].position.z, a[i].velocity.x,
                               a[i].velocity.y, a[i].velocity.z, a[i].vertical_velocity};
        const double right[] = {b[i].position.x, b[i].position.y, b[i].position.z, b[i].velocity.x,
                                b[i].velocity.y, b[i].velocity.z, b[i].vertical_velocity};
        if (std::memcmp(left, right, sizeof(left)) != 0 || a[i].grounded != b[i].grounded) return false;
    }
    return true;
}
} // namespace

int main() {
    std::vector<ActorMotionDiagnostics> recorded;
    const auto plain = simulate(false, nullptr);
    const auto traced = simulate(true, &recorded);
    assert(bitwise_equal(plain, traced));

    // prepare_motion() and the recording variant return identical motion.
    MovementState airborne;
    airborne.velocity = {50.0, 0.0, 0.0};
    airborne.vertical_velocity = 3.0;
    const PreparedMotion direct = prepare_motion(airborne, {6.0, 0.0, 0.0}, false, 0.032, false, false);
    ActorMotionDiagnostics sample;
    const PreparedMotion traced_motion = prepare_motion_recorded(airborne, {6.0, 0.0, 0.0}, false, 0.032, false, false, {}, &sample);
    assert(direct.velocity == traced_motion.velocity && direct.launched == traced_motion.launched);
    assert(sample.air_control.present && sample.air_control.value.x < 0.0);
    assert(sample.planar_drag.present && sample.planar_drag.value.x < 0.0);
    assert(sample.gravity.present && sample.gravity.value < 0.0);

    bool launched = false, dragged = false, ran = false;
    for (const auto &tick : recorded) {
        assert(tick.input_intent.present && tick.prepared_velocity.present);
        assert(!tick.step_up_probe.present);  // not computed yet
        assert(tick.jump_delay.present && tick.edge_grace.present);
        launched = launched || tick.jump_launched.value;
        dragged = dragged || tick.planar_drag.value.x < 0.0;
        ran = ran || (tick.rooted.value && length(tick.run_acceleration.value) > 0.0);
    }
    assert(launched && dragged && ran);

    // Protects: jump_delay and edge_grace report the jump counters after the tick.
    // Truth: the ground jump on tick 40 sets delay 10 and since_contact 8
    // (0x4959a5..0x4959cb); the next, airborne tick adds 1 to since_contact
    // (0x495b28) and leaves delay at 10.
    assert(recorded[40].jump_launched.value);
    assert(recorded[40].jump_delay.value == 10.0 && recorded[40].edge_grace.value == 8.0);
    assert(recorded[41].jump_delay.value == 10.0 && recorded[41].edge_grace.value == 9.0);

    MotionDiagnostics tick;
    tick.actor("a").velocity.record({1.0, 0.0, 0.0});
    tick.actor("b");
    assert(tick.actors.size() == 2 && tick.actor("a").velocity.present && !tick.actor("b").velocity.present);
    std::cout << "motion diagnostics checks passed\n";
}
