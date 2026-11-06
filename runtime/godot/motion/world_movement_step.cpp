#include "world_movement_step.hpp"
#include "motion_certifier.hpp"
#include "motion_diagnostics.hpp"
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
/** A ground probe rejected because the body box already rests on a static
 * surface reports contact without support; any other rejection fails the tick. */
bool probe_failed(const Dictionary &probe) {
    return !bool(probe.get("ok", false)) && String(probe.get("error", "")) != "static_object_collision";
}
/** Reads a command's raw "move"/"yaw" input. Returns false when the input is
 * present but malformed or when "move" and "intent" are both given. */
bool raw_move(const Dictionary &command, bool &has_move, Vector2 &move, double &yaw) {
    has_move = command.has("move");
    if (!has_move) return true;
    if (command.has("intent") || command["move"].get_type() != Variant::VECTOR2) return false;
    move = command["move"];
    Variant raw_yaw = command.get("yaw", 0.0);
    if (raw_yaw.get_type() != Variant::FLOAT && raw_yaw.get_type() != Variant::INT) return false;
    yaw = raw_yaw;
    return move.is_finite() && std::isfinite(yaw);
}
}

void OVWorldMovementStep::_bind_methods() {
    ClassDB::bind_static_method("OVWorldMovementStep", D_METHOD("advance", "states", "commands", "queries", "seconds", "prepared", "event_limit", "record_diagnostics"), &OVWorldMovementStep::advance, DEFVAL(-1), DEFVAL(false));
    ClassDB::bind_static_method("OVWorldMovementStep", D_METHOD("run_target", "move", "yaw"), &OVWorldMovementStep::run_target, DEFVAL(0.0));
    ClassDB::bind_static_method("OVWorldMovementStep", D_METHOD("noclip_step", "position", "move", "yaw", "fly", "fly_speed", "seconds"), &OVWorldMovementStep::noclip_step);
}
Dictionary OVWorldMovementStep::noclip_step(Vector3 position, Vector2 move, double yaw, int64_t fly,
                                           double fly_speed, double seconds) {
    if (fly < -1 || fly > 1) return motion_error("noclip_input_invalid");
    const native_core::NoclipStep step = native_core::noclip_step(
        {position.x, position.y, position.z}, move.x, move.y, yaw, static_cast<int>(fly), fly_speed, seconds);
    if (!step.ok) return motion_error("noclip_input_invalid");
    Dictionary result;
    result["ok"] = true;
    result["position"] = Vector3(step.position.x, step.position.y, step.position.z);
    result["velocity"] = Vector3(step.velocity.x, step.velocity.y, step.velocity.z);
    return result;
}
Dictionary OVWorldMovementStep::run_target(Vector2 move, double yaw) {
    const native_core::RunTarget target = native_core::original_run_target(move.x, move.y, yaw);
    Dictionary result;
    result["velocity"] = Vector3(target.velocity.x, target.velocity.y, target.velocity.z);
    result["speed"] = target.speed;
    result["axis"] = String(native_core::run_speed_axis_name(target.axis));
    return result;
}
Dictionary OVWorldMovementStep::advance(const Dictionary &states, const Dictionary &commands,
                                        const Dictionary &queries, double seconds,
                                        const Dictionary &prepared, int64_t event_limit,
                                        bool record_diagnostics) {
    if (!record_diagnostics) return advance_recorded(states, commands, queries, seconds, prepared, event_limit, nullptr);
    native_core::MotionDiagnostics diagnostics;
    Dictionary result = advance_recorded(states, commands, queries, seconds, prepared, event_limit, &diagnostics);
    if (bool(result.get("ok", false))) result["diagnostics"] = motion_diagnostics_dictionary(diagnostics);
    return result;
}
Dictionary OVWorldMovementStep::advance_recorded(const Dictionary &states, const Dictionary &commands,
                                                 const Dictionary &queries, double seconds,
                                                 const Dictionary &prepared, int64_t event_limit,
                                                 native_core::MotionDiagnostics *diagnostics) {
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
        if (probe_failed(probe)) return probe;
        Vector3 probe_position = probe.get("position", position);
        static_ground[id] = bool(probe.get("grounded", false)) && std::abs(double(probe_position.y) - position.y) <= 0.002 && double(state.get("vertical_velocity", 0.0)) <= 0.0;
    }
    for (int i = 0; i < ids.size(); ++i) {
        Dictionary command = commands.get(ids[i], Dictionary()); bool has_move; Vector2 move; double yaw = 0.0;
        if (bool(command.get("interval_start", false)) && !raw_move(command, has_move, move, yaw)) return motion_error("movement_input_invalid");
    }
    Dictionary rooted = rooted_states(origins, static_ground);
    const native_core::MovementParameters p;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Dictionary state = state_values(states[id]); Dictionary command = commands.get(id, Dictionary());
        launched[id] = false;
        if (bool(command.get("interval_start", false))) {
            double duration = command.get("interval_seconds", seconds);
            bool has_move = false; Vector2 move; double yaw = 0.0;
            raw_move(command, has_move, move, yaw);
            native_core::ActorMotionDiagnostics *actor_diagnostics = diagnostics ? &diagnostics->actor(diagnostic_string(id)) : nullptr;
            Vector3 intent = command.get("intent", Vector3());
            if (has_move) {
                const native_core::Vec3 target = native_core::original_run_target_recorded(move.x, move.y, yaw, p, actor_diagnostics).velocity;
                intent = Vector3(target.x, target.y, target.z);
            }
            Vector3 velocity = state["velocity"], planar(velocity.x, 0.0, velocity.z);
            Vector3 acceleration(intent.x - planar.x, 0.0, intent.z - planar.z);
            const double demand = acceleration.length();
            double acceleration_limit = p.run_acceleration() * duration;
            if (!bool(rooted[id])) { acceleration *= p.air_control; acceleration_limit *= p.air_acceleration_scale; }
            Vector3 applied = acceleration.limit_length(acceleration_limit);
            planar += applied;
            Vector3 before_drag = planar;
            double horizontal_speed = planar.length();
            if (horizontal_speed > p.resist_speed) {
                double capped = std::min(horizontal_speed, p.max_resist_speed);
                planar *= (capped - p.resist_factor * duration * (capped - p.resist_speed)) / horizontal_speed;
            }
            double vy = state.get("vertical_velocity", 0.0);
            double gravity_change = 0.0;
            if (bool(command.get("jump", false)) && bool(rooted[id]) && vy <= 0.0) {
                vy = command.get("jump_velocity", p.jump_velocity); launched[id] = true; static_ground[id] = false;
            } else if (bool(static_ground[id])) vy = 0.0;
            else {
                double before_gravity = vy;
                vy = std::max(vy - double(command.get("gravity", p.gravity)) * duration, -double(command.get("max_fall_speed", INFINITY)));
                gravity_change = vy - before_gravity;
            }
            double before_resist = vy;
            if (vy > p.resist_speed) { vy = std::min(vy, p.max_resist_speed); vy -= p.resist_factor * duration * (vy - p.resist_speed); }
            cache[id] = Vector3(planar.x, vy, planar.z);
            if (actor_diagnostics) {
                auto &d = *actor_diagnostics;
                d.input_intent.record(diagnostic_vector(intent)); d.run_demand.record(demand);
                d.run_clamped.record(acceleration.length() > acceleration_limit); d.rooted.record(bool(rooted[id]));
                d.acceleration_limit.record(acceleration_limit); d.run_acceleration_limit.record(acceleration_limit / duration);
                d.run_acceleration.record(diagnostic_vector(applied) / duration);
                d.air_control.record(bool(rooted[id]) ? native_core::Vec3{} : diagnostic_vector(applied) / duration);
                d.planar_drag.record(diagnostic_vector(planar - before_drag) / duration);
                d.gravity.record(gravity_change / duration); d.vertical_drag.record((vy - before_resist) / duration);
                d.jump_launched.record(bool(launched[id])); d.prepared_velocity.record(diagnostic_vector(cache[id]));
            }
        }
        requests[id] = cache.get(id, Vector3());
    }
    Dictionary cert_data; cert_data["queries"] = queries; cert_data["static_ground"] = static_ground;
    Ref<OVMotionCertifier> cert; cert.instantiate(); cert->configure(cert_data); cert->set_diagnostics(diagnostics);
    Callable certify(cert.ptr(), "certify");
    Dictionary solved = OVPlayerContacts::advance_recorded(origins, requests, seconds, event_limit, certify, diagnostics);
    if (!bool(solved.get("ok", false))) return solved;
    Dictionary positions = solved["positions"], probe_normals;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Callable query; valid_callable(queries, id, query);
        Vector3 position = positions[id];
        Array args; args.push_back(position); args.push_back(Vector3(0, -std::min(0.001, std::max(0.0, double(position.y))), 0)); args.push_back(false);
        Variant raw = query.callv(args); if (raw.get_type() != Variant::DICTIONARY) return motion_error("static_query_invalid");
        Dictionary probe = raw; if (probe_failed(probe)) return probe;
        Vector3 probe_position = probe.get("position", position); Vector3 requested = requests[id], actual = Dictionary(solved["velocities"])[id];
        static_ground[id] = bool(probe.get("grounded", false)) && std::abs(double(probe_position.y) - position.y) <= 0.002 && (requested.y <= 0.0 || actual.y <= 0.0);
        if (diagnostics) {
            auto &d = diagnostics->actor(diagnostic_string(id));
            d.ground_probe_origin.record(diagnostic_vector(position)); d.ground_probe_end.record(diagnostic_vector(position + Vector3(args[1])));
            d.ground_probe_hit.record(diagnostic_vector(probe_position)); d.static_grounded.record(bool(static_ground[id]));
            if (probe.get("normal", Variant()).get_type() == Variant::VECTOR3) {
                probe_normals[id] = probe["normal"]; d.contact_normal.record(diagnostic_vector(probe["normal"]));
            }
            d.requested_motion.record(diagnostic_vector(requested * seconds));
            d.clipped_motion.record(diagnostic_vector(position - Vector3(origins[id])));
            d.static_collisions.present = true; d.player_contacts.present = true; d.segments.present = true;
        }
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
        if (diagnostics) {
            auto &d = diagnostics->actor(diagnostic_string(id));
            d.velocity.record(diagnostic_vector(next->get_velocity()));
            d.support_id.record(diagnostic_string(support_ids[id]));
            if (next->is_player_grounded()) d.support_normal.record({0.0, 1.0, 0.0});
            else if (next->is_static_grounded() && probe_normals.has(id)) d.support_normal.record(diagnostic_vector(probe_normals[id]));
        }
    }
    Dictionary result; result["ok"] = true; result["states"] = next_states; result["prepared"] = cache;
    result["support_ids"] = support_ids; result["launched"] = launched; result["events"] = solved["events"];
    result["impact_velocities"] = requests; return result;
}

} // namespace godot
