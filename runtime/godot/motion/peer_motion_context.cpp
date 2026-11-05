#include "peer_motion_context.hpp"
#include "motion_diagnostics.hpp"
#include "motion_state.hpp"

#include <godot_cpp/core/class_db.hpp>

#include <algorithm>

namespace godot {

void OVPeerMotionContext::_bind_methods() {
    ClassDB::bind_method(D_METHOD("remaining"), &OVPeerMotionContext::remaining);
    ClassDB::bind_method(D_METHOD("replace", "new_positions", "new_ids", "new_states", "tick"), &OVPeerMotionContext::replace);
    ClassDB::bind_method(D_METHOD("commit", "new_positions", "new_states", "duration"), &OVPeerMotionContext::commit);
    ClassDB::bind_method(D_METHOD("clear"), &OVPeerMotionContext::clear);
    ClassDB::bind_method(D_METHOD("snapshot"), &OVPeerMotionContext::snapshot);
    ClassDB::bind_method(D_METHOD("restore", "checkpoint"), &OVPeerMotionContext::restore);
    ClassDB::bind_method(D_METHOD("get_state_tick"), &OVPeerMotionContext::get_state_tick);
    ClassDB::bind_method(D_METHOD("set_positions", "value"), &OVPeerMotionContext::set_positions);
    ClassDB::bind_method(D_METHOD("set_ids", "value"), &OVPeerMotionContext::set_ids);
    ClassDB::bind_method(D_METHOD("set_states", "value"), &OVPeerMotionContext::set_states);
    ClassDB::bind_method(D_METHOD("get_positions"), &OVPeerMotionContext::get_positions);
    ClassDB::bind_method(D_METHOD("get_ids"), &OVPeerMotionContext::get_ids);
    ClassDB::bind_method(D_METHOD("get_states"), &OVPeerMotionContext::get_states);
    ClassDB::bind_method(D_METHOD("get_seconds"), &OVPeerMotionContext::get_seconds);
    ClassDB::bind_method(D_METHOD("get_diagnostics"), &OVPeerMotionContext::get_diagnostics);
    ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "positions"), "set_positions", "get_positions");
    ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "ids"), "set_ids", "get_ids");
    ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "states"), "set_states", "get_states");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "seconds"), "", "get_seconds");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "state_tick"), "", "get_state_tick");
}
double OVPeerMotionContext::remaining() const { return std::max(0.0, MAX_EXTRAPOLATION - seconds); }
void OVPeerMotionContext::replace(const Array &p, const Array &i, const Array &s, int64_t tick) {
    if (tick <= state_tick) return;
    positions = p.duplicate(); ids = i.duplicate(); states = s.duplicate(); seconds = 0.0; state_tick = tick;
    record_peers(true);
}
void OVPeerMotionContext::commit(const Array &p, const Array &s, double duration) {
    positions = p;
    if (!states.is_empty()) { states = s; seconds = std::min(MAX_EXTRAPOLATION, seconds + duration); }
    record_peers(false);
}
void OVPeerMotionContext::clear() { positions.clear(); ids.clear(); states.clear(); seconds = 0.0; state_tick = -1; diagnostics = {}; }
void OVPeerMotionContext::record_peers(bool received) {
    if (received) diagnostics = {};
    constexpr double period = native_core::TimingScheduler::simulation_period_us / 1'000'000.0;
    for (int i = 0; i < positions.size(); ++i) {
        String id = i < ids.size() ? String(ids[i]) : "peer:" + String::num_int64(i);
        auto &peer = diagnostics.peer(diagnostic_string(id));
        Vector3 position = positions[i];
        if (received) {
            peer.received_position.record(diagnostic_vector(position)); peer.received_tick.record(state_tick);
            OVMotionState *state = i < states.size() ? Object::cast_to<OVMotionState>(states[i]) : nullptr;
            if (state) peer.received_velocity.record(diagnostic_vector(state->get_velocity()));
        }
        peer.extrapolated_position.record(diagnostic_vector(position));
        peer.prediction_seconds.record(seconds); peer.prediction_ticks.record(seconds / period);
    }
}
Dictionary OVPeerMotionContext::get_diagnostics() const { return peer_diagnostics_dictionary(diagnostics); }
Dictionary OVPeerMotionContext::snapshot() const {
    Array values;
    for (int i = 0; i < states.size(); ++i) {
        Variant state = states[i];
        if (state.get_type() == Variant::OBJECT && Object::cast_to<OVMotionState>(state)) values.push_back(Object::cast_to<OVMotionState>(state)->snapshot());
        else if (state.get_type() == Variant::DICTIONARY) values.push_back(static_cast<Dictionary>(state).duplicate(true));
    }
    Dictionary result; result["positions"] = positions.duplicate(); result["ids"] = ids.duplicate(); result["states"] = values; result["seconds"] = seconds; result["state_tick"] = state_tick; return result;
}
Dictionary OVPeerMotionContext::restore(const Dictionary &checkpoint) {
    Array restored_states; Array saved = checkpoint.get("states", Array());
    for (int i = 0; i < saved.size(); ++i) {
        Ref<OVMotionState> state; state.instantiate();
        Dictionary result = state->restore(saved[i]);
        if (!bool(result.get("ok", false))) return result;
        restored_states.push_back(state);
    }
    positions = checkpoint.get("positions", Array()).operator Array().duplicate(); ids = checkpoint.get("ids", Array()).operator Array().duplicate();
    states = restored_states;
    seconds = checkpoint.get("seconds", 0.0); state_tick = checkpoint.get("state_tick", int64_t(-1));
    Dictionary ok; ok["ok"] = true; return ok;
}

} // namespace godot
