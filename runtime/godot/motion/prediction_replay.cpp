#include "prediction_replay.hpp"
#include "motion_diagnostics.hpp"
#include "motion_state.hpp"
#include "motion_support.hpp"

#include <godot_cpp/core/class_db.hpp>

#include <algorithm>

namespace godot {
namespace {
Array identity_for(const Dictionary &snapshot) {
    Array value;
    for (const char *key : {"motion_revision", "session_epoch", "world_epoch", "world_id", "collision_revision"})
        value.push_back(snapshot.get(key, Variant()));
    return value;
}
Dictionary invoke_dict(Object *object, const StringName &method, const Array &args = {}) {
    if (!object || !object->has_method(method)) return motion_error("motion_body_api_unavailable");
    Variant value = object->callv(method, args);
    return value.get_type() == Variant::DICTIONARY ? static_cast<Dictionary>(value) : motion_error("motion_body_api_invalid");
}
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
    ClassDB::bind_method(D_METHOD("get_reconciliation_diagnostics"), &OVPredictionReplay::get_reconciliation_diagnostics);
    ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "records"), "", "get_records");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "pending_snapshot"), "", "get_pending_snapshot");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "last_state_tick"), "", "get_last_state_tick");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "last_resolved_sequence"), "", "get_last_resolved_sequence");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "diagnostic"), "", "get_diagnostic");
}
Dictionary OVPredictionReplay::get_reconciliation_diagnostics() const {
    return reconciliation_diagnostics_dictionary(reconciliation);
}
void OVPredictionReplay::clear() {
    reconciliation = {};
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
    if (!body) return motion_error("motion_body_api_unavailable");
    // Object::call accepts the method name as the first variadic argument.
    if (!body->has_method("capture_motion_checkpoint")) return motion_error("motion_body_api_unavailable");
    Variant template_value = body->call("capture_motion_checkpoint");
    if (template_value.get_type() != Variant::DICTIONARY) return motion_error("motion_body_api_invalid");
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
    if (!identity.is_empty() && identity != candidate_identity) return motion_error("prediction_identity_mismatch");
    if (int64_t(parsed["state_tick"]) <= last_state_tick) { parsed["applied"] = false; return parsed; }
    if (int64_t(parsed["resolved_sequence"]) < last_resolved_sequence) return motion_error("stale_resolved_sequence");
    String cursor_issue = cursor_error(parsed["cursor"]);
    if (!cursor_issue.is_empty()) return motion_error(cursor_issue);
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
    if (!body) return motion_error("motion_body_api_unavailable");
    if (state_tick <= last_state_tick) { Dictionary result; result["ok"] = true; result["applied"] = false; result["replayed"] = 0; return result; }
    if (resolved_sequence < last_resolved_sequence) return motion_error("stale_resolved_sequence");
    String cursor_issue = cursor_error(cursor); if (!cursor_issue.is_empty()) return motion_error(cursor_issue);
    Variant static_query = body->get("static_query");
    if (static_query.get_type() != Variant::CALLABLE || !Callable(static_query).is_valid()) return motion_error("collision_geometry_unavailable");
    if (!body->has_method("capture_motion_checkpoint") || !body->has_method("restore_motion_checkpoint") || !body->has_method("replay_motion")) return motion_error("motion_body_api_unavailable");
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
    native_core::ReconciliationDiagnostics trace;
    trace.state_tick.record(state_tick);
    trace.predicted_position.record(diagnostic_vector(original.get("position", Vector3())));
    trace.authority_position.record(diagnostic_vector(baseline.get("position", body->get_global_position())));
    std::vector<native_core::Vec3> path{diagnostic_vector(body->get_global_position())};
    auto finish_trace = [&](int64_t replayed) {
        trace.corrected_position.record(diagnostic_vector(body->get_global_position()));
        trace.correction.record(diagnostic_vector(correction()));
        trace.replayed_ticks.record(replayed); trace.replay_path.record(path);
        reconciliation = trace;
    };
    if (!known || history_evicted || !compatible) {
        records.clear(); history_evicted = false;
        diagnostic = compatible ? "prediction_baseline_resynchronized" : "prediction_history_revision_changed";
        last_state_tick = state_tick; last_resolved_sequence = resolved_sequence; last_cursor = cursor.duplicate(true);
        finish_trace(0);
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
            path.resize(1); finish_trace(0);
            Dictionary result; result["ok"] = true; result["applied"] = true; result["replayed"] = 0; result["baseline"] = true; result["correction"] = correction(); return result;
        }
        frame["checkpoint"] = body->call("capture_motion_checkpoint"); pending.push_back(frame);
        path.push_back(diagnostic_vector(body->get_global_position()));
    }
    records = pending; diagnostic = ""; last_state_tick = state_tick;
    last_resolved_sequence = resolved_sequence; last_cursor = cursor.duplicate(true);
    finish_trace(pending.size());
    Dictionary result; result["ok"] = true; result["applied"] = true; result["replayed"] = pending.size(); result["baseline"] = false; result["correction"] = correction(); return result;
}

} // namespace godot
