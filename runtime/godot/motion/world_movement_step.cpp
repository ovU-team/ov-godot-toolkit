#include "world_movement_step.hpp"
#include "motion_certifier.hpp"
#include "motion_diagnostics.hpp"
#include "motion_state.hpp"
#include "motion_support.hpp"
#include "player_contacts.hpp"

#include <native_core/post_solve.hpp>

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
    Dictionary jump_normals, origins, static_ground, cache = prepared.duplicate(true), requests, launched, jump_states;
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
        // The jump surface normal is the ground probe's, when it reports one that points up.
        if (probe.get("normal", Variant()).get_type() == Variant::VECTOR3 && bool(probe.get("grounded", false))) { const Vector3 n = probe["normal"]; if (n.y > 0.0) jump_normals[id] = n; }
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
            // Debug overrides (client console 'gravity') live here only; the core sees plain parameters.
            native_core::MovementParameters actor_p = p;
            actor_p.gravity = command.get("gravity", p.gravity);
            actor_p.jump_force = command.get("jump_force", p.jump_force);
            actor_p.min_jump_speed = command.get("min_jump_speed", p.min_jump_speed);
            actor_p.max_jump_speed = command.get("max_jump_speed", p.max_jump_speed);
            actor_p.jump_force_mod = command.get("jump_force_mod", p.jump_force_mod);
            actor_p.scale_z = command.get("scale_z", p.scale_z);
            actor_p.max_fall_speed = command.get("max_fall_speed", INFINITY);
            // Jump timing parameters (ticks of 32 ms); the defaults are the original's PlayerData values.
            actor_p.jump_delay_ticks = int(int64_t(command.get("jump_delay_ticks", int64_t(p.jump_delay_ticks))));
            actor_p.jump_skip_contacts_max = int(int64_t(command.get("jump_skip_contacts_max", int64_t(p.jump_skip_contacts_max))));
            actor_p.jump_count = int(int64_t(command.get("jump_count", int64_t(p.jump_count))));
            const Vector3 velocity = state["velocity"];
            native_core::MovementState core_state;
            core_state.velocity = {velocity.x, velocity.y, velocity.z};
            core_state.vertical_velocity = state.get("vertical_velocity", 0.0);
            if (jump_normals.has(id)) { const Vector3 n = jump_normals[id]; core_state.jump_normal = {n.x, n.y, n.z}; }
            core_state.jump = {int(int64_t(state.get("jump_delay", 0))), int(int64_t(state.get("jump_since_contact", int64_t(native_core::kJumpInitialSinceContact)))),
                               int(int64_t(state.get("jump_presses", 0))), int(int64_t(state.get("jump_contact_timer", 0)))};
            const native_core::PreparedMotion prepared_motion = native_core::prepare_motion_recorded(
                core_state, {intent.x, intent.y, intent.z}, bool(command.get("jump", false)), duration,
                bool(rooted[id]), bool(static_ground[id]), actor_p, actor_diagnostics);
            launched[id] = prepared_motion.launched;
            jump_states[id] = Array::make(prepared_motion.jump.delay, prepared_motion.jump.since_contact,
                                          prepared_motion.jump.presses, prepared_motion.jump.contact_timer);
            if (prepared_motion.launched) static_ground[id] = false;
            cache[id] = Vector3(prepared_motion.velocity.x, prepared_motion.velocity.y, prepared_motion.velocity.z);
        }
        requests[id] = cache.get(id, Vector3());
    }
    Dictionary cert_data; cert_data["queries"] = queries; cert_data["static_ground"] = static_ground;
    Ref<OVMotionCertifier> cert; cert.instantiate(); cert->configure(cert_data); cert->set_diagnostics(diagnostics);
    Callable certify(cert.ptr(), "certify");
    Dictionary solved = OVPlayerContacts::advance_recorded(origins, requests, seconds, event_limit, certify, diagnostics);
    if (!bool(solved.get("ok", false))) return solved;
    Dictionary positions = solved["positions"], probe_normals, velocities = solved["velocities"], ascent_blocked = solved.get("ascent_blocked", Dictionary());
    Dictionary last_query; bool last_invalid = false;
    std::vector<native_core::PostSolveActor> actors;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Callable query; valid_callable(queries, id, query);
        native_core::PostSolveActor actor;
        actor.id = diagnostic_string(id);
        const Vector3 position = positions[id], requested = requests[id], actual = velocities[id];
        actor.position = {position.x, position.y, position.z};
        actor.requested = {requested.x, requested.y, requested.z};
        actor.actual = {actual.x, actual.y, actual.z};
        actor.ascent_blocked = ascent_blocked.has(id);
        Dictionary command = commands.get(id, Dictionary());
        actor.prior_support = diagnostic_string(String(command.get("prior_support", Variant(""))));
        actor.query = [query, &last_query, &last_invalid](native_core::Vec3 origin, native_core::Vec3 displacement, bool grounded) {
            Array args; args.push_back(Vector3(origin.x, origin.y, origin.z)); args.push_back(Vector3(displacement.x, displacement.y, displacement.z)); args.push_back(grounded);
            Variant raw = query.callv(args);
            native_core::QueryResult out;
            last_invalid = raw.get_type() != Variant::DICTIONARY;
            if (last_invalid) { out.error = "static_query_invalid"; return out; }
            Dictionary probe = raw; last_query = probe;
            out.ok = bool(probe.get("ok", false)); out.error = diagnostic_string(String(probe.get("error", "")));
            const Vector3 hit = probe.get("position", Vector3(origin.x, origin.y, origin.z));
            out.position = {hit.x, hit.y, hit.z}; out.grounded = bool(probe.get("grounded", false));
            if (probe.get("normal", Variant()).get_type() == Variant::VECTOR3) { const Vector3 n = probe["normal"]; out.has_normal = true; out.normal = {n.x, n.y, n.z}; }
            return out;
        };
        actors.push_back(std::move(actor));
    }
    const native_core::PostSolveResult post = native_core::post_solve(actors);
    if (!post.ok) return last_invalid ? motion_error("static_query_invalid") : last_query;
    Dictionary next_states, support_ids;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Dictionary old = state_values(states[id]);
        const native_core::PostSolveActorResult &r = post.actors[i];
        const Vector3 position = positions[id], requested = requests[id];
        static_ground[id] = r.static_grounded;
        const String support = String::utf8(r.support.c_str());
        Ref<OVMotionState> next; next.instantiate(); next->set_position(position);
        next->set_velocity((position - Vector3(origins[id])) / seconds);
        next->set_static_grounded(r.static_grounded); next->set_player_grounded(r.player_grounded);
        next->set_grounded(r.grounded); next->set_ceiling(r.ceiling); next->set_vertical_velocity(r.vertical_velocity);
        if (r.ascent_cancelled) { Vector3 launch_velocity = cache[id]; launch_velocity.y = 0.0; cache[id] = launch_velocity; }
        if (diagnostics) {
            auto &d = diagnostics->actor(diagnostic_string(id));
            d.ground_probe_origin.record(diagnostic_vector(position)); d.ground_probe_end.record({r.probe_end.x, r.probe_end.y, r.probe_end.z});
            d.ground_probe_hit.record({r.probe_hit.x, r.probe_hit.y, r.probe_hit.z}); d.static_grounded.record(r.static_grounded);
            if (r.has_normal) { probe_normals[id] = Vector3(r.normal.x, r.normal.y, r.normal.z); d.contact_normal.record({r.normal.x, r.normal.y, r.normal.z}); }
            d.requested_motion.record(diagnostic_vector(requested * seconds));
            d.clipped_motion.record(diagnostic_vector(position - Vector3(origins[id])));
            d.static_collisions.present = true; d.player_contacts.present = true; d.segments.present = true;
        }
        if (jump_states.has(id)) {
            const Array jump = jump_states[id];
            next->set_jump_delay(jump[0]); next->set_jump_since_contact(jump[1]);
            next->set_jump_presses(jump[2]); next->set_jump_contact_timer(jump[3]);
        } else {
            next->set_jump_delay(old.get("jump_delay", 0)); next->set_jump_since_contact(old.get("jump_since_contact", int64_t(native_core::kJumpInitialSinceContact)));
            next->set_jump_presses(old.get("jump_presses", 0)); next->set_jump_contact_timer(old.get("jump_contact_timer", 0));
        }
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
