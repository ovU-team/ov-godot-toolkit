#include "movement_step.hpp"
#include "motion_diagnostics.hpp"
#include "motion_support.hpp"
#include "world_movement_step.hpp"

#include <godot_cpp/core/class_db.hpp>

#include <algorithm>

namespace godot {

void OVMovementStep::_bind_methods() {
    ClassDB::bind_method(D_METHOD("advance", "state", "intent", "jump", "seconds", "others", "query", "context", "peer_seconds"), &OVMovementStep::advance, DEFVAL(Array()), DEFVAL(INFINITY));
    ClassDB::bind_method(D_METHOD("advance_move", "state", "move", "yaw", "jump", "seconds", "others", "query", "context", "peer_seconds"), &OVMovementStep::advance_move, DEFVAL(Array()), DEFVAL(INFINITY));
    ClassDB::bind_method(D_METHOD("_frozen_query", "origin", "motion", "grounded"), &OVMovementStep::frozen_query);
    ClassDB::bind_method(D_METHOD("get_gravity"), &OVMovementStep::get_gravity);
    ClassDB::bind_method(D_METHOD("set_gravity", "value"), &OVMovementStep::set_gravity);
    ClassDB::bind_method(D_METHOD("get_jump_velocity"), &OVMovementStep::get_jump_velocity);
    ClassDB::bind_method(D_METHOD("set_jump_velocity", "value"), &OVMovementStep::set_jump_velocity);
    ClassDB::bind_method(D_METHOD("get_max_fall_speed"), &OVMovementStep::get_max_fall_speed);
    ClassDB::bind_method(D_METHOD("set_max_fall_speed", "value"), &OVMovementStep::set_max_fall_speed);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "gravity"), "set_gravity", "get_gravity");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "jump_velocity"), "set_jump_velocity", "get_jump_velocity");
    ClassDB::bind_method(D_METHOD("get_record_diagnostics"), &OVMovementStep::get_record_diagnostics);
    ClassDB::bind_method(D_METHOD("set_record_diagnostics", "value"), &OVMovementStep::set_record_diagnostics);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "max_fall_speed"), "set_max_fall_speed", "get_max_fall_speed");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "record_diagnostics"), "set_record_diagnostics", "get_record_diagnostics");
}
Dictionary OVMovementStep::frozen_query(Vector3 origin, Vector3, bool) const {
    Dictionary result; result["ok"] = true; result["position"] = origin; result["grounded"] = true;
    return result;
}
void OVMovementStep::freeze_peers(int64_t count, Dictionary &commands, Dictionary &queries, Dictionary &prepared) {
    for (int64_t i = 0; i < count; ++i) {
        String id = "peer:" + String::num_int64(i);
        Dictionary command; command["interval_start"] = false;
        commands[id] = command; prepared[id] = Vector3();
        queries[id] = Callable(this, "_frozen_query");
    }
}
Dictionary OVMovementStep::advance(const Ref<OVMotionState> &state, Vector3 intent, bool jump,
                                   double seconds, const Array &others, const Callable &query,
                                   const Array &context, double peer_seconds) {
    Dictionary input; input["intent"] = intent;
    return advance_input(state, input, Vector3(intent.x, 0, intent.z), jump, seconds, others, query, context, peer_seconds);
}
Dictionary OVMovementStep::advance_move(const Ref<OVMotionState> &state, Vector2 move, double yaw, bool jump,
                                        double seconds, const Array &others, const Callable &query,
                                        const Array &context, double peer_seconds) {
    if (!move.is_finite() || !std::isfinite(yaw)) return motion_error("movement_input_invalid");
    Dictionary input; input["move"] = move; input["yaw"] = yaw;
    Vector3 target = OVWorldMovementStep::run_target(move, yaw)["velocity"];
    return advance_input(state, input, target, jump, seconds, others, query, context, peer_seconds);
}
Dictionary OVMovementStep::advance_input(const Ref<OVMotionState> &state, const Dictionary &input,
                                         Vector3 intent_velocity, bool jump, double seconds,
                                         const Array &others, const Callable &query,
                                         const Array &context, double peer_seconds) {
    if (state.is_null()) return motion_error("movement_state_invalid");
    Dictionary states, commands, queries, prepared;
    states["local"] = state;
    Dictionary local_command = input.duplicate();
    local_command["interval_start"] = true; local_command["interval_seconds"] = seconds;
    local_command["jump"] = jump;
    local_command["gravity"] = gravity; local_command["jump_velocity"] = jump_velocity;
    local_command["max_fall_speed"] = max_fall_speed;
    commands["local"] = local_command; queries["local"] = query;
    for (int i = 0; i < others.size(); ++i) {
        String id = "peer:" + String::num_int64(i);
        Ref<OVMotionState> peer;
        if (i < context.size()) peer = context[i];
        else { peer.instantiate(); peer->set_position(others[i]); }
        if (peer.is_null()) return motion_error("movement_state_invalid");
        states[id] = peer;
        Dictionary command;
        command["interval_start"] = i < context.size();
        if (i < context.size()) {
            command["interval_seconds"] = seconds; command["jump"] = false;
            Vector3 velocity = peer->get_velocity();
            command["intent"] = Vector3(velocity.x, 0, velocity.z); queries[id] = query;
        } else {
            prepared[id] = Vector3(); queries[id] = Callable(this, "_frozen_query");
        }
        commands[id] = command;
    }
    double predicted = std::min(seconds, std::max(0.0, peer_seconds));
    for (int i = 0; i < std::min(context.size(), others.size()); ++i) {
        Dictionary command = commands["peer:" + String::num_int64(i)];
        command["interval_seconds"] = predicted;
    }
    if (predicted == 0.0) freeze_peers(others.size(), commands, queries, prepared);
    native_core::MotionDiagnostics diagnostics;
    native_core::MotionDiagnostics *recording = record_diagnostics ? &diagnostics : nullptr;
    Dictionary result = OVWorldMovementStep::advance_recorded(states, commands, queries, predicted > 0.0 ? predicted : seconds, prepared, -1, recording);
    if (!bool(result.get("ok", false))) return result;
    Dictionary launched = result["launched"], impacts = result["impact_velocities"];
    bool jumped = launched["local"]; double impact = Vector3(impacts["local"]).y;
    if (predicted > 0.0 && predicted < seconds) {
        prepared = result["prepared"];
        local_command["interval_start"] = false;
        freeze_peers(others.size(), commands, queries, prepared);
        result = OVWorldMovementStep::advance_recorded(result["states"], commands, queries, seconds - predicted, prepared, -1, recording);
        if (!bool(result.get("ok", false))) return result;
        Dictionary final_states = result["states"]; Ref<OVMotionState> local = final_states["local"];
        local->set_velocity((local->get_position() - state->get_position()) / seconds);
    }
    Dictionary final_states = result["states"]; Array peer_positions, peer_states;
    for (int i = 0; i < others.size(); ++i) {
        Ref<OVMotionState> peer = final_states["peer:" + String::num_int64(i)];
        peer_positions.push_back(peer->get_position()); peer_states.push_back(peer);
    }
    Dictionary output; output["ok"] = true; output["state"] = final_states["local"];
    output["jumped"] = jumped; output["impact_velocity"] = impact;
    output["peer_positions"] = peer_positions; output["peer_states"] = peer_states;
    output["seconds"] = seconds; output["intent_velocity"] = intent_velocity;
    output["was_grounded"] = state->is_grounded();
    if (recording) {
        Ref<OVMotionState> local = final_states["local"];
        auto &d = diagnostics.actor("local");
        d.requested_motion.record(diagnostic_vector(Vector3(Dictionary(result["prepared"]).get("local", Vector3())) * seconds));
        d.clipped_motion.record(diagnostic_vector(local->get_position() - state->get_position()));
        d.velocity.record(diagnostic_vector(local->get_velocity()));
        output["diagnostics"] = motion_diagnostics_dictionary(diagnostics);
    }
    return output;
}

} // namespace godot
