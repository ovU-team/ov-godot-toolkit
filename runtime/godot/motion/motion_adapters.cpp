#include "motion_adapters.hpp"
#include "camera_rig.hpp"
#include "touch_input.hpp"
#include "control_admission.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/utility_functions.hpp>

#include <algorithm>
#include <cmath>

namespace godot {
namespace {
bool number(const Variant &value) {
    return value.get_type() == Variant::FLOAT || value.get_type() == Variant::INT;
}
bool finite_number(const Variant &value) {
    return number(value) && std::isfinite(static_cast<double>(value));
}
bool finite_vec(const Vector3 &value) { return value.is_finite(); }
bool finite_quat(const Quaternion &value) {
    return std::isfinite(value.x) && std::isfinite(value.y) &&
           std::isfinite(value.z) && std::isfinite(value.w);
}
Dictionary error(const String &code) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = code;
    return result;
}
Array identity_for(const Dictionary &snapshot) {
    Array value;
    for (const char *key : {"motion_revision", "session_epoch", "world_epoch", "world_id", "collision_revision"})
        value.push_back(snapshot.get(key, Variant()));
    return value;
}
Dictionary invoke_dict(Object *object, const StringName &method, const Array &args = {}) {
    if (!object || !object->has_method(method)) return error("motion_body_api_unavailable");
    Variant value = object->callv(method, args);
    return value.get_type() == Variant::DICTIONARY ? static_cast<Dictionary>(value) : error("motion_body_api_invalid");
}
bool valid_callable(const Dictionary &queries, const String &id, Callable &out) {
    Variant raw = queries.get(id, Variant());
    if (raw.get_type() != Variant::CALLABLE) return false;
    out = raw;
    return out.is_valid();
}
Dictionary state_values(const Variant &value) {
    if (value.get_type() == Variant::OBJECT) {
        OVMotionState *state = Object::cast_to<OVMotionState>(value);
        if (state) return state->snapshot();
    }
    if (value.get_type() == Variant::DICTIONARY) return Dictionary(value);
    return {};
}
Dictionary rooted_states(const Dictionary &positions, const Dictionary &static_ground) {
    Dictionary rooted = static_ground.duplicate(); Array ids = positions.keys();
    for (int pass = 0; pass < positions.size(); ++pass) {
        Dictionary prior = rooted.duplicate();
        for (int i = 0; i < ids.size(); ++i) {
            String id = ids[i]; if (bool(prior[id])) continue;
            Dictionary candidates;
            for (int j = 0; j < ids.size(); ++j) { String other = ids[j]; if (other != id && bool(prior[other])) candidates[other] = positions[other]; }
            rooted[id] = !OVPlayerContacts::select_support(positions[id], candidates, "").is_empty();
        }
        if (rooted == prior) break;
    }
    return rooted;
}
}

void OVMotionState::_bind_methods() {
    ClassDB::bind_method(D_METHOD("snapshot"), &OVMotionState::snapshot);
    ClassDB::bind_method(D_METHOD("restore", "values"), &OVMotionState::restore);
    ClassDB::bind_method(D_METHOD("get_position"), &OVMotionState::get_position);
    ClassDB::bind_method(D_METHOD("set_position", "value"), &OVMotionState::set_position);
    ClassDB::bind_method(D_METHOD("get_velocity"), &OVMotionState::get_velocity);
    ClassDB::bind_method(D_METHOD("set_velocity", "value"), &OVMotionState::set_velocity);
    ClassDB::bind_method(D_METHOD("get_vertical_velocity"), &OVMotionState::get_vertical_velocity);
    ClassDB::bind_method(D_METHOD("set_vertical_velocity", "value"), &OVMotionState::set_vertical_velocity);
    ClassDB::bind_method(D_METHOD("is_grounded"), &OVMotionState::is_grounded);
    ClassDB::bind_method(D_METHOD("set_grounded", "value"), &OVMotionState::set_grounded);
    ClassDB::bind_method(D_METHOD("is_static_grounded"), &OVMotionState::is_static_grounded);
    ClassDB::bind_method(D_METHOD("set_static_grounded", "value"), &OVMotionState::set_static_grounded);
    ClassDB::bind_method(D_METHOD("is_player_grounded"), &OVMotionState::is_player_grounded);
    ClassDB::bind_method(D_METHOD("set_player_grounded", "value"), &OVMotionState::set_player_grounded);
    ClassDB::bind_method(D_METHOD("is_ceiling"), &OVMotionState::is_ceiling);
    ClassDB::bind_method(D_METHOD("set_ceiling", "value"), &OVMotionState::set_ceiling);
    ClassDB::bind_method(D_METHOD("get_contact_time"), &OVMotionState::get_contact_time);
    ClassDB::bind_method(D_METHOD("set_contact_time", "value"), &OVMotionState::set_contact_time);
    ClassDB::bind_method(D_METHOD("get_support_session_id"), &OVMotionState::get_support_session_id);
    ClassDB::bind_method(D_METHOD("set_support_session_id", "value"), &OVMotionState::set_support_session_id);
    ADD_PROPERTY(PropertyInfo(Variant::VECTOR3, "position"), "set_position", "get_position");
    ADD_PROPERTY(PropertyInfo(Variant::VECTOR3, "velocity"), "set_velocity", "get_velocity");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "vertical_velocity"), "set_vertical_velocity", "get_vertical_velocity");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "grounded"), "set_grounded", "is_grounded");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "static_grounded"), "set_static_grounded", "is_static_grounded");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "player_grounded"), "set_player_grounded", "is_player_grounded");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "ceiling"), "set_ceiling", "is_ceiling");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "contact_time"), "set_contact_time", "get_contact_time");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "support_session_id"), "set_support_session_id", "get_support_session_id");
}
Dictionary OVMotionState::snapshot() const {
    Dictionary values;
    values["position"] = position; values["velocity"] = velocity;
    values["vertical_velocity"] = vertical_velocity; values["grounded"] = grounded;
    values["static_grounded"] = static_grounded; values["player_grounded"] = player_grounded;
    values["ceiling"] = ceiling;
    return values;
}
void OVMotionState::restore(const Dictionary &v) {
    position = v.get("position", Vector3()); velocity = v.get("velocity", Vector3());
    vertical_velocity = v.get("vertical_velocity", 0.0); grounded = v.get("grounded", false);
    static_grounded = v.get("static_grounded", false); player_grounded = v.get("player_grounded", false);
    ceiling = v.get("ceiling", false); contact_time = v.get("contact_time", 0.0);
    support_session_id = v.get("support_session_id", String());
}

void OVAuthoritativeCheckpoint::_bind_methods() {
    ClassDB::bind_static_method("OVAuthoritativeCheckpoint", D_METHOD("parse", "snapshot", "player", "template_checkpoint"), &OVAuthoritativeCheckpoint::parse);
    ClassDB::bind_static_method("OVAuthoritativeCheckpoint", D_METHOD("snapshot_identity_error", "snapshot"), &OVAuthoritativeCheckpoint::snapshot_identity_error);
    ClassDB::bind_static_method("OVAuthoritativeCheckpoint", D_METHOD("parse_vector3", "raw"), &OVAuthoritativeCheckpoint::parse_vector3);
    ClassDB::bind_static_method("OVAuthoritativeCheckpoint", D_METHOD("is_integer", "value"), &OVAuthoritativeCheckpoint::is_integer);
}
String OVAuthoritativeCheckpoint::snapshot_identity_error(const Dictionary &snapshot) {
    const Variant revision = snapshot.get("motion_revision", Variant());
    if (!finite_number(revision) || double(revision) != 1.0) return "motion_upgrade_required";
    if (snapshot.get("collision_revision", Variant()).get_type() != Variant::STRING || String(snapshot.get("collision_revision", "")).is_empty()) return "authoritative_collision_revision_missing";
    for (const char *field : {"state_tick", "world_epoch"}) if (!is_integer(snapshot.get(field, Variant()))) return "authoritative_snapshot_identity_invalid";
    for (const char *field : {"session_epoch", "world_id"}) if (snapshot.get(field, Variant()).get_type() != Variant::STRING || String(snapshot.get(field, "")).is_empty()) return "authoritative_snapshot_identity_invalid";
    return "";
}
Dictionary OVAuthoritativeCheckpoint::parse_vector3(const Variant &raw) {
    Dictionary result;
    if (raw.get_type() != Variant::ARRAY) { result["ok"] = false; return result; }
    Array values = raw;
    if (values.size() != 3 || !finite_number(values[0]) || !finite_number(values[1]) || !finite_number(values[2])) { result["ok"] = false; return result; }
    Vector3 vector(static_cast<double>(values[0]), static_cast<double>(values[1]), static_cast<double>(values[2]));
    result["ok"] = finite_vec(vector); result["value"] = vector; return result;
}
bool OVAuthoritativeCheckpoint::is_integer(const Variant &value) {
    if (!finite_number(value)) return false;
    double n = static_cast<double>(value);
    return n >= 0.0 && n < 9007199254740991.0 && std::floor(n) == n;
}
Dictionary OVAuthoritativeCheckpoint::parse(const Dictionary &snapshot, const Dictionary &player, const Dictionary &template_checkpoint) {
    String identity_error = snapshot_identity_error(snapshot);
    if (!identity_error.is_empty()) return error(identity_error);
    Dictionary checkpoint = template_checkpoint.duplicate(true);
    for (const char *field : {"position", "velocity"}) {
        Dictionary parsed = parse_vector3(player.get(field, Variant()));
        if (!bool(parsed.get("ok", false))) return error(String("authoritative_") + field + "_invalid");
        checkpoint[field] = parsed["value"];
    }
    Variant raw_rotation = player.get("rotation", Variant());
    if (raw_rotation.get_type() != Variant::ARRAY) return error("authoritative_rotation_invalid");
    Array rotation = raw_rotation;
    if (rotation.size() != 4) return error("authoritative_rotation_invalid");
    double norm = 0.0;
    for (int i = 0; i < 4; ++i) {
        if (!finite_number(rotation[i])) return error("authoritative_rotation_invalid");
        double component = static_cast<double>(rotation[i]); norm += component * component;
    }
    if (!std::isfinite(norm) || norm < 1.0e-12 || std::abs(norm - 1.0) > 0.001) return error("authoritative_rotation_invalid");
    Quaternion quaternion(static_cast<double>(rotation[0]), static_cast<double>(rotation[1]), static_cast<double>(rotation[2]), static_cast<double>(rotation[3]));
    if (!finite_quat(quaternion)) return error("authoritative_rotation_invalid");
    quaternion.normalize();
    if (!finite_quat(quaternion)) return error("authoritative_rotation_invalid");
    checkpoint["rotation"] = quaternion;
    Variant vertical = player.get("vertical_velocity", Variant());
    if (!finite_number(vertical) || player.get("grounded", Variant()).get_type() != Variant::BOOL) return error("authoritative_vertical_state_invalid");
    checkpoint["vertical_velocity"] = static_cast<double>(vertical); checkpoint["grounded"] = player["grounded"];
    Variant flags_value = player.get("contact_state", Variant());
    if (flags_value.get_type() != Variant::DICTIONARY) return error("authoritative_contact_state_invalid");
    Dictionary flags = flags_value;
    for (const char *field : {"static_grounded", "player_grounded", "ceiling"}) {
        if (flags.get(field, Variant()).get_type() != Variant::BOOL) return error("authoritative_contact_state_invalid");
        checkpoint[field] = flags[field];
    }
    if (flags.get("support_session_id", Variant()).get_type() != Variant::STRING) return error("authoritative_support_identity_invalid");
    checkpoint["support_session_id"] = flags["support_session_id"];
    checkpoint["collision_revision"] = snapshot["collision_revision"];
    checkpoint["contact_time"] = 0.0;
    Variant cursor_value = player.get("input_cursor", Variant());
    if (cursor_value.get_type() != Variant::DICTIONARY || !is_integer(player.get("sequence", Variant()))) return error("authoritative_input_cursor_invalid");
    Dictionary cursor = cursor_value;
    if (!is_integer(cursor.get("sequence", Variant())) || !is_integer(cursor.get("step_index", Variant())) || int64_t(cursor["step_index"]) >= 16 || cursor.get("complete", Variant()).get_type() != Variant::BOOL) return error("authoritative_input_cursor_invalid");
    Variant consumed = cursor.get("seconds", Variant());
    if (!finite_number(consumed) || static_cast<double>(consumed) < 0.0 || static_cast<double>(consumed) > 0.05) return error("authoritative_input_cursor_invalid");
    int64_t cursor_sequence = static_cast<int64_t>(cursor["sequence"]), resolved = static_cast<int64_t>(player["sequence"]);
    if (cursor_sequence < resolved || (bool(cursor["complete"]) && cursor_sequence != resolved)) return error("authoritative_input_cursor_invalid");
    Dictionary result; result["ok"] = true; result["checkpoint"] = checkpoint;
    result["state_tick"] = static_cast<int64_t>(snapshot["state_tick"]); result["resolved_sequence"] = resolved;
    result["cursor"] = cursor.duplicate(true); return result;
}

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
}
void OVPeerMotionContext::commit(const Array &p, const Array &s, double duration) {
    positions = p;
    if (!states.is_empty()) { states = s; seconds = std::min(MAX_EXTRAPOLATION, seconds + duration); }
}
void OVPeerMotionContext::clear() { positions.clear(); ids.clear(); states.clear(); seconds = 0.0; state_tick = -1; }
Dictionary OVPeerMotionContext::snapshot() const {
    Array values;
    for (int i = 0; i < states.size(); ++i) {
        Variant state = states[i];
        if (state.get_type() == Variant::OBJECT && Object::cast_to<OVMotionState>(state)) values.push_back(Object::cast_to<OVMotionState>(state)->snapshot());
        else if (state.get_type() == Variant::DICTIONARY) values.push_back(static_cast<Dictionary>(state).duplicate(true));
    }
    Dictionary result; result["positions"] = positions.duplicate(); result["ids"] = ids.duplicate(); result["states"] = values; result["seconds"] = seconds; result["state_tick"] = state_tick; return result;
}
void OVPeerMotionContext::restore(const Dictionary &checkpoint) {
    positions = checkpoint.get("positions", Array()).operator Array().duplicate(); ids = checkpoint.get("ids", Array()).operator Array().duplicate();
    states.clear(); Array saved = checkpoint.get("states", Array());
    for (int i = 0; i < saved.size(); ++i) { Ref<OVMotionState> state; state.instantiate(); state->restore(saved[i]); states.push_back(state); }
    seconds = checkpoint.get("seconds", 0.0); state_tick = checkpoint.get("state_tick", int64_t(-1));
}

OVPredictionReplay::OVPredictionReplay() {
    last_cursor["sequence"] = 0; last_cursor["step_index"] = 0;
    last_cursor["seconds"] = 0.0; last_cursor["complete"] = true;
}
void OVPredictionReplay::_bind_methods() {
    ClassDB::bind_method(D_METHOD("clear"), &OVPredictionReplay::clear);
    ClassDB::bind_method(D_METHOD("record", "command", "checkpoint"), &OVPredictionReplay::record);
    ClassDB::bind_method(D_METHOD("accepts_identity", "snapshot"), &OVPredictionReplay::accepts_identity);
    ClassDB::bind_method(D_METHOD("require_baseline"), &OVPredictionReplay::require_baseline);
    ClassDB::bind_method(D_METHOD("validate_snapshot", "snapshot", "player", "body"), &OVPredictionReplay::validate_snapshot);
    ClassDB::bind_method(D_METHOD("apply_snapshot", "snapshot", "player", "body"), &OVPredictionReplay::apply_snapshot);
    ClassDB::bind_method(D_METHOD("retry_pending", "body"), &OVPredictionReplay::retry_pending);
    ClassDB::bind_method(D_METHOD("mark_sent", "sequence"), &OVPredictionReplay::mark_sent);
    ClassDB::bind_method(D_METHOD("reconcile", "body", "checkpoint", "state_tick", "resolved_sequence", "cursor"), &OVPredictionReplay::reconcile);
    ClassDB::bind_method(D_METHOD("get_records"), &OVPredictionReplay::get_records);
    ClassDB::bind_method(D_METHOD("get_pending_snapshot"), &OVPredictionReplay::get_pending_snapshot);
    ClassDB::bind_method(D_METHOD("get_last_state_tick"), &OVPredictionReplay::get_last_state_tick);
    ClassDB::bind_method(D_METHOD("get_last_resolved_sequence"), &OVPredictionReplay::get_last_resolved_sequence);
    ClassDB::bind_method(D_METHOD("get_diagnostic"), &OVPredictionReplay::get_diagnostic);
    ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "records"), "", "get_records");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "pending_snapshot"), "", "get_pending_snapshot");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "last_state_tick"), "", "get_last_state_tick");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "last_resolved_sequence"), "", "get_last_resolved_sequence");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "diagnostic"), "", "get_diagnostic");
}
void OVPredictionReplay::clear() {
    records.clear(); pending_snapshot.clear(); identity.clear(); last_state_tick = -1;
    last_resolved_sequence = -1; diagnostic = ""; history_evicted = false;
    last_cursor.clear(); last_cursor["sequence"] = 0; last_cursor["step_index"] = 0;
    last_cursor["seconds"] = 0.0; last_cursor["complete"] = true;
}
void OVPredictionReplay::record(const Dictionary &command, const Dictionary &checkpoint) {
    Dictionary frame; frame["sequence"] = 0; frame["step_index"] = 0;
    frame["command"] = command.duplicate(true); frame["checkpoint"] = checkpoint.duplicate(true);
    records.push_back(frame);
    if (records.size() > MAX_RECORDS) { records.pop_front(); history_evicted = true; }
}
bool OVPredictionReplay::accepts_identity(const Dictionary &snapshot) const {
    return identity.is_empty() || identity == identity_for(snapshot);
}
void OVPredictionReplay::require_baseline() { history_evicted = true; }
String OVPredictionReplay::cursor_error(const Dictionary &cursor) const {
    int64_t sequence = cursor.get("sequence", int64_t(0));
    int64_t step = cursor.get("step_index", int64_t(0));
    double seconds = cursor.get("seconds", 0.0);
    bool complete = cursor.get("complete", true);
    int64_t prior_sequence = last_cursor.get("sequence", int64_t(0));
    int64_t prior_step = last_cursor.get("step_index", int64_t(0));
    double prior_seconds = last_cursor.get("seconds", 0.0);
    bool prior_complete = last_cursor.get("complete", true);
    if (sequence < prior_sequence) return "stale_input_cursor";
    if (sequence == prior_sequence && !complete && (prior_complete || step < prior_step || (step == prior_step && seconds < prior_seconds))) return "stale_input_cursor";
    if (complete) return "";
    bool known_sequence = false;
    for (int i = 0; i < records.size(); ++i) {
        Dictionary frame = records[i];
        if (int64_t(frame.get("sequence", int64_t(0))) != sequence) continue;
        known_sequence = true;
        if (int64_t(frame.get("step_index", int64_t(0))) == step) {
            Dictionary command = frame.get("command", Dictionary());
            return seconds > double(command.get("seconds", 0.0)) ? "input_cursor_out_of_range" : "";
        }
    }
    if (known_sequence && !history_evicted && cursor != last_cursor) return "input_cursor_out_of_range";
    return "";
}
Dictionary OVPredictionReplay::validate_snapshot(const Dictionary &snapshot, const Dictionary &player, Node3D *body) const {
    if (!body) return error("motion_body_api_unavailable");
    // Object::call accepts the method name as the first variadic argument.
    if (!body->has_method("capture_motion_checkpoint")) return error("motion_body_api_unavailable");
    Variant template_value = body->call("capture_motion_checkpoint");
    if (template_value.get_type() != Variant::DICTIONARY) return error("motion_body_api_invalid");
    Dictionary parsed = OVAuthoritativeCheckpoint::parse(snapshot, player, template_value);
    if (!bool(parsed.get("ok", false))) return parsed;
    if (!pending_snapshot.is_empty()) {
        Dictionary pending_wire = pending_snapshot.get("snapshot", Dictionary());
        int64_t pending_tick = pending_wire.get("state_tick", int64_t(-1));
        int64_t new_tick = parsed.get("state_tick", int64_t(-1));
        if (new_tick < pending_tick || (new_tick == pending_tick && (snapshot != pending_wire || player != pending_snapshot.get("player", Dictionary())))) {
            Dictionary result; result["ok"] = true; result["applied"] = false; result["pending"] = true; return result;
        }
    }
    Array candidate_identity = identity_for(snapshot);
    if (!identity.is_empty() && identity != candidate_identity) return error("prediction_identity_mismatch");
    if (int64_t(parsed["state_tick"]) <= last_state_tick) { parsed["applied"] = false; return parsed; }
    if (int64_t(parsed["resolved_sequence"]) < last_resolved_sequence) return error("stale_resolved_sequence");
    String cursor_issue = cursor_error(parsed["cursor"]);
    if (!cursor_issue.is_empty()) return error(cursor_issue);
    parsed["applied"] = true; return parsed;
}
Dictionary OVPredictionReplay::apply_snapshot(const Dictionary &snapshot, const Dictionary &player, Node3D *body) {
    Dictionary parsed = validate_snapshot(snapshot, player, body);
    if (!bool(parsed.get("ok", false)) || !bool(parsed.get("applied", false))) return parsed;
    Dictionary result = reconcile(body, parsed["checkpoint"], parsed["state_tick"], parsed["resolved_sequence"], parsed["cursor"]);
    if (bool(result.get("ok", false)) && bool(result.get("applied", false))) {
        identity = identity_for(snapshot); pending_snapshot.clear();
    } else if (String(result.get("error", "")) == "motion_collision_revision_mismatch" || String(result.get("error", "")) == "collision_geometry_unavailable") {
        int64_t new_tick = snapshot.get("state_tick", int64_t(-1));
        int64_t old_tick = pending_snapshot.is_empty() ? -1 : int64_t(Dictionary(pending_snapshot.get("snapshot", Dictionary())).get("state_tick", int64_t(-1)));
        if (pending_snapshot.is_empty() || new_tick >= old_tick) {
            pending_snapshot["snapshot"] = snapshot.duplicate(true); pending_snapshot["player"] = player.duplicate(true);
        }
    }
    return result;
}
Dictionary OVPredictionReplay::retry_pending(Node3D *body) {
    if (pending_snapshot.is_empty()) { Dictionary result; result["ok"] = true; result["applied"] = false; return result; }
    return apply_snapshot(pending_snapshot["snapshot"], pending_snapshot["player"], body);
}
void OVPredictionReplay::mark_sent(int64_t sequence) {
    int64_t step = 0;
    for (int i = 0; i < records.size(); ++i) {
        Dictionary frame = records[i];
        if (int64_t(frame.get("sequence", int64_t(0))) != 0) continue;
        frame["sequence"] = sequence; frame["step_index"] = step++;
        records[i] = frame;
    }
}
Dictionary OVPredictionReplay::reconcile(Node3D *body, const Dictionary &checkpoint,
                                         int64_t state_tick, int64_t resolved_sequence,
                                         const Dictionary &cursor) {
    if (!body) return error("motion_body_api_unavailable");
    if (state_tick <= last_state_tick) { Dictionary result; result["ok"] = true; result["applied"] = false; result["replayed"] = 0; return result; }
    if (resolved_sequence < last_resolved_sequence) return error("stale_resolved_sequence");
    String cursor_issue = cursor_error(cursor); if (!cursor_issue.is_empty()) return error(cursor_issue);
    Variant static_query = body->get("static_query");
    if (static_query.get_type() != Variant::CALLABLE || !Callable(static_query).is_valid()) return error("collision_geometry_unavailable");
    if (!body->has_method("capture_motion_checkpoint") || !body->has_method("restore_motion_checkpoint") || !body->has_method("replay_motion")) return error("motion_body_api_unavailable");
    Dictionary original = body->call("capture_motion_checkpoint");
    Array restore_args; restore_args.push_back(checkpoint);
    Dictionary restored = invoke_dict(body, "restore_motion_checkpoint", restore_args);
    if (!bool(restored.get("ok", false))) return restored;
    Dictionary baseline = body->call("capture_motion_checkpoint");
    int64_t sequence = cursor.get("sequence", int64_t(0));
    bool known = sequence == 0 || sequence == int64_t(last_cursor.get("sequence", int64_t(0)));
    bool compatible = true;
    for (int i = 0; i < records.size(); ++i) {
        Dictionary frame = records[i], saved = frame.get("checkpoint", Dictionary());
        known = known || int64_t(frame.get("sequence", int64_t(0))) == sequence;
        compatible = compatible && saved.get("configuration", Variant()) == checkpoint.get("configuration", Variant()) && saved.get("collision_revision", Variant()) == checkpoint.get("collision_revision", Variant());
    }
    auto correction = [&]() -> Vector3 {
        Variant prior = original.get("position", Vector3());
        return body->get_global_position() - Vector3(prior);
    };
    if (!known || history_evicted || !compatible) {
        records.clear(); history_evicted = false;
        diagnostic = compatible ? "prediction_baseline_resynchronized" : "prediction_history_revision_changed";
        last_state_tick = state_tick; last_resolved_sequence = resolved_sequence; last_cursor = cursor.duplicate(true);
        Dictionary result; result["ok"] = true; result["applied"] = true; result["replayed"] = 0; result["baseline"] = true; result["correction"] = correction(); return result;
    }
    Array pending;
    for (int i = 0; i < records.size(); ++i) {
        Dictionary frame = records[i]; int64_t frame_sequence = frame.get("sequence", int64_t(0));
        int64_t step_index = frame.get("step_index", int64_t(0));
        if (frame_sequence != 0 && frame_sequence < sequence) continue;
        Dictionary command = Dictionary(frame.get("command", Dictionary())).duplicate(true);
        if (frame_sequence == sequence && frame_sequence != 0) {
            if (bool(cursor.get("complete", true)) || step_index < int64_t(cursor.get("step_index", int64_t(0)))) continue;
            if (step_index == int64_t(cursor.get("step_index", int64_t(0)))) {
                double consumed = cursor.get("seconds", 0.0);
                if (consumed >= double(command.get("seconds", 0.0))) continue;
                command["seconds"] = double(command["seconds"]) - consumed;
                if (consumed > 0.0) command["jump"] = false;
            }
        }
        Array replay_args; replay_args.push_back(command);
        Dictionary replayed = invoke_dict(body, "replay_motion", replay_args);
        if (!bool(replayed.get("ok", false))) {
            Array rollback_args; rollback_args.push_back(baseline); body->callv("restore_motion_checkpoint", rollback_args);
            records.clear(); diagnostic = String("prediction_replay_rejected:") + String(replayed.get("error", "unknown"));
            last_state_tick = state_tick; last_resolved_sequence = resolved_sequence; last_cursor = cursor.duplicate(true);
            Dictionary result; result["ok"] = true; result["applied"] = true; result["replayed"] = 0; result["baseline"] = true; result["correction"] = correction(); return result;
        }
        frame["checkpoint"] = body->call("capture_motion_checkpoint"); pending.push_back(frame);
    }
    records = pending; diagnostic = ""; last_state_tick = state_tick;
    last_resolved_sequence = resolved_sequence; last_cursor = cursor.duplicate(true);
    Dictionary result; result["ok"] = true; result["applied"] = true; result["replayed"] = pending.size(); result["baseline"] = false; result["correction"] = correction(); return result;
}

void OVSupportPresentation::_bind_methods() {
    ClassDB::bind_static_method("OVSupportPresentation", D_METHOD("sample", "motion", "time", "delta", "previous"), &OVSupportPresentation::sample);
    ClassDB::bind_static_method("OVSupportPresentation", D_METHOD("connect_poses", "body", "local_id", "motions", "rendered"), &OVSupportPresentation::connect_poses);
}
Dictionary OVSupportPresentation::sample(Dictionary motion, double time, double delta, Vector3 previous) {
    Variant raw_samples = motion.get("samples", Variant());
    if (raw_samples.get_type() != Variant::ARRAY || Array(raw_samples).is_empty()) return error("motion_samples_invalid");
    Array samples = raw_samples;
    while (samples.size() > 2 && double(Dictionary(samples[1]).get("time", 0.0)) <= time) samples.pop_front();
    Dictionary first = samples[0], last = samples[samples.size() - 1];
    Vector3 position = last.get("position", Vector3());
    Quaternion facing = last.get("rotation", Quaternion());
    Vector3 velocity = last.get("velocity", Vector3());
    double first_time = first.get("time", 0.0), last_time = last.get("time", 0.0);
    if (time < first_time) { position = first.get("position", Vector3()); facing = first.get("rotation", Quaternion()); velocity = Vector3(); }
    else if (time <= last_time && samples.size() > 1) {
        double span = last_time - first_time;
        double weight = std::clamp((time - first_time) / span, 0.0, 1.0);
        Vector3 start = first.get("position", Vector3()), end = last.get("position", Vector3());
        position = start.lerp(end, weight);
        Quaternion start_rotation = first.get("rotation", Quaternion()), end_rotation = last.get("rotation", Quaternion());
        facing = start_rotation.slerp(end_rotation, weight);
        velocity = (end - start) / span;
    } else {
        double gap = std::clamp(time - last_time, 0.0, OVPeerMotionContext::MAX_EXTRAPOLATION);
        position += velocity * gap;
        if (gap >= OVPeerMotionContext::MAX_EXTRAPOLATION) velocity = Vector3();
    }
    Vector3 visual_error = motion.get("error", Vector3());
    if (bool(motion.get("rebase", false))) {
        visual_error = (previous - position).limit_length(4.0);
        motion["rebase"] = false;
    }
    visual_error *= std::exp(-12.0 * delta);
    motion["error"] = visual_error;
    Dictionary result; result["position"] = position + visual_error; result["rotation"] = facing; result["velocity"] = velocity; return result;
}
Dictionary OVSupportPresentation::connect_poses(Node3D *body, const String &local_id,
                                                const Dictionary &motions,
                                                const Dictionary &rendered) {
    if (!body) return error("motion_body_api_unavailable");
    Dictionary physical, supports;
    physical[local_id] = body->get_global_position();
    supports[local_id] = body->get("support_session_id");
    Variant contact_positions_value = body->get("player_contacts"), contact_ids_value = body->get("player_contact_ids");
    if (contact_positions_value.get_type() == Variant::ARRAY && contact_ids_value.get_type() == Variant::ARRAY) {
        Array contact_positions = contact_positions_value, contact_ids = contact_ids_value;
        int count = std::min(contact_positions.size(), contact_ids.size());
        for (int i = 0; i < count; ++i) {
            String id = contact_ids[i]; physical[id] = contact_positions[i];
            Dictionary motion = motions.get(id, Dictionary()); Array samples = motion.get("samples", Array());
            supports[id] = samples.is_empty() ? String() : String(Dictionary(samples[samples.size() - 1]).get("support", ""));
        }
    }
    Dictionary edges;
    Array physical_ids = physical.keys();
    for (int i = 0; i < physical_ids.size(); ++i) edges[physical_ids[i]] = Array();
    for (int i = 0; i < physical_ids.size(); ++i) {
        String id = physical_ids[i], support = supports.get(id, String());
        if (support.is_empty() || !physical.has(support) || !rendered.has(id) || !rendered.has(support)) continue;
        Vector3 position = physical[id], feet = physical[support];
        if (std::abs(position.y - feet.y - 1.8) > 0.001 || std::abs(position.x - feet.x) >= 0.42 || std::abs(position.z - feet.z) >= 0.42) continue;
        Array own = edges[id], theirs = edges[support]; own.push_back(support); theirs.push_back(id); edges[id] = own; edges[support] = theirs;
    }
    Dictionary result = rendered.duplicate(); Dictionary visited;
    for (int i = 0; i < physical_ids.size(); ++i) {
        String id = physical_ids[i]; Array adjacent = edges[id];
        if (visited.has(id) || adjacent.is_empty()) continue;
        Array component; component.push_back(id); visited[id] = true; int cursor = 0; String anchor = id;
        while (cursor < component.size()) {
            String member = component[cursor++];
            if (Vector3(physical[member]).y < Vector3(physical[anchor]).y) anchor = member;
            Array neighbors = edges[member];
            for (int i = 0; i < neighbors.size(); ++i) { String neighbor = neighbors[i]; if (!visited.has(neighbor)) { visited[neighbor] = true; component.push_back(neighbor); } }
        }
        if (component.has(local_id)) anchor = local_id;
        Vector3 offset = Vector3(rendered[anchor]) - Vector3(physical[anchor]);
        for (int i = 0; i < component.size(); ++i) { String member = component[i]; result[member] = Vector3(physical[member]) + offset; }
    }
    return result;
}

void OVWorldMovementStep::_bind_methods() {
    ClassDB::bind_static_method("OVWorldMovementStep", D_METHOD("advance", "states", "commands", "queries", "seconds", "prepared", "event_limit"), &OVWorldMovementStep::advance, DEFVAL(-1));
}
Dictionary OVWorldMovementStep::advance(const Dictionary &states, const Dictionary &commands,
                                        const Dictionary &queries, double seconds,
                                        const Dictionary &prepared, int64_t event_limit) {
    if (!std::isfinite(seconds) || seconds <= 0.0) return error("movement_seconds_invalid");
    Array ids = states.keys();
    Dictionary origins, static_ground, cache = prepared.duplicate(true), requests, launched;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Dictionary state = state_values(states[id]); Callable query;
        if (state.is_empty() || !state.has("position") || !state.has("velocity") || !valid_callable(queries, id, query)) return error("movement_state_invalid");
        Vector3 position = state.get("position", Vector3()), velocity = state.get("velocity", Vector3());
        if (!position.is_finite() || !velocity.is_finite() || !std::isfinite(double(state.get("vertical_velocity", 0.0)))) return error("movement_state_invalid");
        origins[id] = position;
        Array probe_args; probe_args.push_back(position); probe_args.push_back(Vector3(0, -std::min(0.001, std::max(0.0, double(position.y))), 0)); probe_args.push_back(false);
        Variant probe_value = query.callv(probe_args);
        if (probe_value.get_type() != Variant::DICTIONARY) return error("static_query_invalid");
        Dictionary probe = probe_value;
        if (!bool(probe.get("ok", false))) return probe;
        Vector3 probe_position = probe.get("position", position);
        static_ground[id] = bool(probe.get("grounded", false)) && std::abs(double(probe_position.y) - position.y) <= 0.002 && double(state.get("vertical_velocity", 0.0)) <= 0.0;
    }
    Dictionary rooted = rooted_states(origins, static_ground);
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Dictionary state = state_values(states[id]); Dictionary command = commands.get(id, Dictionary());
        launched[id] = false;
        if (bool(command.get("interval_start", false))) {
            double duration = command.get("interval_seconds", seconds);
            Vector3 velocity = state["velocity"], planar(velocity.x, 0.0, velocity.z);
            Vector3 intent = command.get("intent", Vector3()), acceleration(intent.x - planar.x, 0.0, intent.z - planar.z);
            double acceleration_limit = (360.0 / 9.0) * duration;
            if (!bool(rooted[id])) { acceleration *= 0.1; acceleration_limit *= 0.3; }
            planar += acceleration.limit_length(acceleration_limit);
            double horizontal_speed = planar.length();
            if (horizontal_speed > 38.0) {
                double capped = std::min(horizontal_speed, 80.0);
                planar *= (capped - duration * (capped - 38.0)) / horizontal_speed;
            }
            double vy = state.get("vertical_velocity", 0.0);
            if (bool(command.get("jump", false)) && bool(rooted[id]) && vy <= 0.0) {
                vy = command.get("jump_velocity", 85.0 / 9.0); launched[id] = true; static_ground[id] = false;
            } else if (bool(static_ground[id])) vy = 0.0;
            else vy = std::max(vy - double(command.get("gravity", 20.0)) * duration, -double(command.get("max_fall_speed", INFINITY)));
            if (vy > 38.0) { vy = std::min(vy, 80.0); vy -= duration * (vy - 38.0); }
            cache[id] = Vector3(planar.x, vy, planar.z);
        }
        requests[id] = cache.get(id, Vector3());
    }
    Dictionary cert_data; cert_data["queries"] = queries; cert_data["static_ground"] = static_ground;
    Ref<OVMotionCertifier> cert; cert.instantiate(); cert->configure(cert_data);
    Callable certify(cert.ptr(), "certify");
    Dictionary solved = OVPlayerContacts::advance(origins, requests, seconds, event_limit, certify);
    if (!bool(solved.get("ok", false))) return solved;
    Dictionary positions = solved["positions"];
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Callable query; valid_callable(queries, id, query);
        Vector3 position = positions[id];
        Array args; args.push_back(position); args.push_back(Vector3(0, -std::min(0.001, std::max(0.0, double(position.y))), 0)); args.push_back(false);
        Variant raw = query.callv(args); if (raw.get_type() != Variant::DICTIONARY) return error("static_query_invalid");
        Dictionary probe = raw; if (!bool(probe.get("ok", false))) return probe;
        Vector3 probe_position = probe.get("position", position); Vector3 requested = requests[id], actual = Dictionary(solved["velocities"])[id];
        static_ground[id] = bool(probe.get("grounded", false)) && std::abs(double(probe_position.y) - position.y) <= 0.002 && (requested.y <= 0.0 || actual.y <= 0.0);
    }
    rooted = rooted_states(positions, static_ground);
    Dictionary next_states, support_ids;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Dictionary old = state_values(states[id]);
        Ref<OVMotionState> next; next.instantiate(); next->set_position(positions[id]);
        next->set_velocity((Vector3(next->get_position()) - Vector3(origins[id])) / seconds);
        next->set_static_grounded(static_ground[id]);
        Dictionary candidates;
        for (int j = 0; j < ids.size(); ++j) { String other = ids[j]; if (other != id && bool(rooted[other])) candidates[other] = positions[other]; }
        Dictionary command = commands.get(id, Dictionary());
        String support = OVPlayerContacts::select_support(next->get_position(), candidates, command.get("prior_support", Variant("")));
        Vector3 requested = requests[id], actual = Dictionary(solved["velocities"])[id];
        next->set_player_grounded(!support.is_empty() && actual.y <= 0.0);
        next->set_grounded(next->is_static_grounded() || next->is_player_grounded());
        bool ascent_cancelled = Dictionary(solved.get("ascent_blocked", Dictionary())).has(id) || (requested.y > 0.0 && actual.y < requested.y);
        if (ascent_cancelled) {
            for (int j = 0; j < ids.size(); ++j) {
                String other = ids[j]; if (other == id) continue;
                Dictionary local_candidate; local_candidate[id] = next->get_position();
                if (!OVPlayerContacts::select_support(positions[other], local_candidate, "").is_empty()) next->set_ceiling(true);
            }
            Callable query; valid_callable(queries, id, query);
            Array args; args.push_back(next->get_position()); args.push_back(Vector3(0, 0.001, 0)); args.push_back(false);
            Variant raw = query.callv(args); if (raw.get_type() != Variant::DICTIONARY) return error("static_query_invalid");
            Dictionary head = raw;
            if (!bool(head.get("ok", false))) {
                if (String(head.get("error", "")) != "static_object_collision") return head;
                next->set_ceiling(true);
            } else next->set_ceiling(next->is_ceiling() || Vector3(head.get("position", next->get_position())).y < next->get_position().y + 0.001 - 0.00001);
        }
        next->set_vertical_velocity(next->is_grounded() || next->is_ceiling() ? 0.0 : actual.y);
        if (ascent_cancelled) { Vector3 launch_velocity = cache[id]; launch_velocity.y = 0.0; cache[id] = launch_velocity; }
        next->set_contact_time(old.get("contact_time", 0.0)); next->set_support_session_id(next->is_player_grounded() ? support : String());
        next_states[id] = next; support_ids[id] = next->is_player_grounded() ? support : String();
    }
    Dictionary result; result["ok"] = true; result["states"] = next_states; result["prepared"] = cache;
    result["support_ids"] = support_ids; result["launched"] = launched; result["events"] = solved["events"];
    result["impact_velocities"] = requests; return result;
}

void OVMotionCertifier::_bind_methods() {
    ClassDB::bind_method(D_METHOD("certify", "positions", "velocities", "duration"), &OVMotionCertifier::certify);
}
void OVMotionCertifier::configure(const Dictionary &value) {
    queries = value.get("queries", Dictionary()); static_ground = value.get("static_ground", Dictionary());
}
Dictionary OVMotionCertifier::certify(const Dictionary &positions, const Dictionary &velocities, double duration) {
    Dictionary approved = velocities.duplicate(); double static_event = duration; Array ids = positions.keys();
    auto query = [&](const String &id, Vector3 origin, Vector3 displacement, bool grounded) -> Dictionary {
        Variant raw = queries.get(id, Variant());
        if (raw.get_type() != Variant::CALLABLE || !Callable(raw).is_valid()) return error("collision_geometry_unavailable");
        Array args; args.push_back(origin); args.push_back(displacement); args.push_back(grounded);
        Variant result = Callable(raw).callv(args);
        return result.get_type() == Variant::DICTIONARY ? Dictionary(result) : error("static_query_invalid");
    };
    auto can_slide = [](const Dictionary &result) {
        String problem = result.get("error", String()); return problem == "static_object_collision" || problem == "terrain_step_exceeded";
    };
    auto resolve = [&](const String &id, Vector3 origin, Vector3 displacement, bool grounded) -> Dictionary {
        Dictionary direct = query(id, origin, displacement, grounded);
        if (bool(direct.get("ok", false)) || !can_slide(direct)) return direct;
        Vector3 position = origin; bool on_ground = grounded;
        for (int axis : {1, 0, 2}) {
            Vector3 component; component[axis] = displacement[axis];
            Dictionary part = query(id, position, component, on_ground);
            if (bool(part.get("ok", false))) { position = part.get("position", position); on_ground = part.get("grounded", false); }
            else if (!can_slide(part)) return part;
        }
        Dictionary result; result["ok"] = true; result["position"] = position; result["grounded"] = on_ground; return result;
    };
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Vector3 from = positions[id], velocity = velocities[id], motion = velocity * duration;
        if (from.y + motion.y < 0.0) {
            if (from.y > 0.0) static_event = std::min(static_event, -double(from.y) / double(velocity.y));
            motion.y = -from.y;
        }
        Dictionary result = resolve(id, from, motion, bool(static_ground.get(id, false)));
        if (!bool(result.get("ok", false))) return result;
        Vector3 target = result.get("position", from); double tolerance = OVPlayerContacts::contact_tolerance(from, target);
        if (bool(result.get("grounded", false)) && !bool(static_ground.get(id, false)) && motion.y < 0.0 && target.y > from.y + motion.y + tolerance && from.y > target.y + tolerance)
            static_event = std::min(static_event, (double(target.y) - from.y) / double(velocity.y));
        if (target.distance_to(from + velocity * duration) > tolerance) {
            Dictionary direct = query(id, from, target - from, bool(static_ground.get(id, false)));
            if (!bool(direct.get("ok", false)) || Vector3(direct.get("position", from)).distance_to(target) > tolerance) return error("static_segment_non_linear");
            approved[id] = (target - from) / duration;
        }
    }
    Dictionary result; result["ok"] = true;
    if (static_event < duration) { result["velocities"] = velocities; result["seconds"] = static_event; }
    else { result["velocities"] = approved; result["seconds"] = duration; }
    return result;
}

void OVMovementStep::_bind_methods() {
    ClassDB::bind_method(D_METHOD("advance", "state", "intent", "jump", "seconds", "others", "query", "context", "peer_seconds"), &OVMovementStep::advance, DEFVAL(Array()), DEFVAL(INFINITY));
    ClassDB::bind_method(D_METHOD("_frozen_query", "origin", "motion", "grounded"), &OVMovementStep::frozen_query);
    ClassDB::bind_method(D_METHOD("get_gravity"), &OVMovementStep::get_gravity);
    ClassDB::bind_method(D_METHOD("set_gravity", "value"), &OVMovementStep::set_gravity);
    ClassDB::bind_method(D_METHOD("get_jump_velocity"), &OVMovementStep::get_jump_velocity);
    ClassDB::bind_method(D_METHOD("set_jump_velocity", "value"), &OVMovementStep::set_jump_velocity);
    ClassDB::bind_method(D_METHOD("get_max_fall_speed"), &OVMovementStep::get_max_fall_speed);
    ClassDB::bind_method(D_METHOD("set_max_fall_speed", "value"), &OVMovementStep::set_max_fall_speed);
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "gravity"), "set_gravity", "get_gravity");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "jump_velocity"), "set_jump_velocity", "get_jump_velocity");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "max_fall_speed"), "set_max_fall_speed", "get_max_fall_speed");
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
    if (state.is_null()) return error("movement_state_invalid");
    Dictionary states, commands, queries, prepared;
    states["local"] = state;
    Dictionary local_command;
    local_command["interval_start"] = true; local_command["interval_seconds"] = seconds;
    local_command["intent"] = intent; local_command["jump"] = jump;
    local_command["gravity"] = gravity; local_command["jump_velocity"] = jump_velocity;
    local_command["max_fall_speed"] = max_fall_speed;
    commands["local"] = local_command; queries["local"] = query;
    for (int i = 0; i < others.size(); ++i) {
        String id = "peer:" + String::num_int64(i);
        Ref<OVMotionState> peer;
        if (i < context.size()) peer = context[i];
        else { peer.instantiate(); peer->set_position(others[i]); }
        if (peer.is_null()) return error("movement_state_invalid");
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
    Dictionary result = OVWorldMovementStep::advance(states, commands, queries, predicted > 0.0 ? predicted : seconds, prepared);
    if (!bool(result.get("ok", false))) return result;
    Dictionary launched = result["launched"], impacts = result["impact_velocities"];
    bool jumped = launched["local"]; double impact = Vector3(impacts["local"]).y;
    if (predicted > 0.0 && predicted < seconds) {
        prepared = result["prepared"];
        local_command["interval_start"] = false;
        freeze_peers(others.size(), commands, queries, prepared);
        result = OVWorldMovementStep::advance(result["states"], commands, queries, seconds - predicted, prepared);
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
    output["seconds"] = seconds; output["intent_velocity"] = Vector3(intent.x, 0, intent.z);
    output["was_grounded"] = state->is_grounded(); return output;
}

} // namespace godot

void register_motion() {
    register_control_admission();
    godot::ClassDB::register_class<godot::OVTouchInput>();
    godot::ClassDB::register_class<godot::OVMotionState>();
    godot::ClassDB::register_class<godot::OVAuthoritativeCheckpoint>();
    godot::ClassDB::register_class<godot::OVPredictionReplay>();
    godot::ClassDB::register_class<godot::OVPeerMotionContext>();
    godot::ClassDB::register_class<godot::OVSupportPresentation>();
    godot::ClassDB::register_class<godot::OVPlayerContacts>();
    godot::ClassDB::register_class<godot::OVWorldMovementStep>();
    godot::ClassDB::register_class<godot::OVMovementStep>();
    godot::ClassDB::register_class<godot::OVMotionCertifier>();
    godot::ClassDB::register_class<godot::OVCameraRig>();
}
