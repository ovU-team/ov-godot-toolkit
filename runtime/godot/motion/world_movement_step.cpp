#include "world_movement_step.hpp"
#include "motion_certifier.hpp"
#include "motion_state.hpp"
#include "motion_support.hpp"
#include "player_contacts.hpp"

#include <godot_cpp/core/class_db.hpp>

#include <algorithm>
#include <cmath>

namespace godot {
namespace {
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

void OVWorldMovementStep::_bind_methods() {
    ClassDB::bind_static_method("OVWorldMovementStep", D_METHOD("advance", "states", "commands", "queries", "seconds", "prepared", "event_limit"), &OVWorldMovementStep::advance, DEFVAL(-1));
}
Dictionary OVWorldMovementStep::advance(const Dictionary &states, const Dictionary &commands,
                                        const Dictionary &queries, double seconds,
                                        const Dictionary &prepared, int64_t event_limit) {
    if (!std::isfinite(seconds) || seconds <= 0.0) return motion_error("movement_seconds_invalid");
    Array ids = states.keys();
    Dictionary origins, static_ground, cache = prepared.duplicate(true), requests, launched;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Dictionary state = state_values(states[id]); Callable query;
        if (state.is_empty() || !state.has("position") || !state.has("velocity") || !valid_callable(queries, id, query)) return motion_error("movement_state_invalid");
        Vector3 position = state.get("position", Vector3()), velocity = state.get("velocity", Vector3());
        if (!position.is_finite() || !velocity.is_finite() || !std::isfinite(double(state.get("vertical_velocity", 0.0)))) return motion_error("movement_state_invalid");
        origins[id] = position;
        Array probe_args; probe_args.push_back(position); probe_args.push_back(Vector3(0, -std::min(0.001, std::max(0.0, double(position.y))), 0)); probe_args.push_back(false);
        Variant probe_value = query.callv(probe_args);
        if (probe_value.get_type() != Variant::DICTIONARY) return motion_error("static_query_invalid");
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
        Variant raw = query.callv(args); if (raw.get_type() != Variant::DICTIONARY) return motion_error("static_query_invalid");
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
            Variant raw = query.callv(args); if (raw.get_type() != Variant::DICTIONARY) return motion_error("static_query_invalid");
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

} // namespace godot
