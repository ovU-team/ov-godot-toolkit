#include "motion_diagnostics.hpp"

#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/variant.hpp>

namespace godot {
namespace {
Vector3 vector(native_core::Vec3 value) { return Vector3(value.x, value.y, value.z); }
Variant value_of(native_core::Vec3 value) { return vector(value); }
Variant value_of(double value) { return value; }
Variant value_of(bool value) { return value; }
Variant value_of(std::int64_t value) { return value; }
Variant value_of(const std::string &value) { return String::utf8(value.c_str()); }
Variant value_of(const std::vector<native_core::Vec3> &values) {
    Array out; for (const auto &value : values) out.push_back(vector(value)); return out;
}
Variant value_of(const std::vector<std::string> &values) {
    Array out; for (const auto &value : values) out.push_back(String::utf8(value.c_str())); return out;
}
Variant value_of(const std::vector<native_core::StaticCollision> &collisions) {
    Array out;
    for (const auto &collision : collisions) {
        Array queries;
        for (const auto &query : collision.queries) {
            Dictionary item; item["axis"] = query.axis; item["origin"] = vector(query.origin);
            item["displacement"] = vector(query.displacement); item["position"] = vector(query.position);
            item["blocked"] = query.blocked; item["error"] = String::utf8(query.error.c_str());
            item["collider"] = String::utf8(query.collider.c_str()); item["normal"] = vector(query.normal);
            queries.push_back(item);
        }
        Dictionary item; item["origin"] = vector(collision.origin); item["requested"] = vector(collision.requested);
        item["resolved"] = vector(collision.resolved); item["queries"] = queries; out.push_back(item);
    }
    return out;
}
Variant value_of(const std::vector<native_core::PlayerContactPlane> &contacts) {
    Array out;
    for (const auto &contact : contacts) {
        Dictionary item; item["other"] = String::utf8(contact.other.c_str()); item["axis"] = contact.axis;
        item["normal"] = vector(contact.normal); item["point"] = vector(contact.point); out.push_back(item);
    }
    return out;
}
Variant value_of(const std::vector<native_core::MotionSegment> &segments) {
    Array out;
    for (const auto &segment : segments) {
        Dictionary item; item["from"] = vector(segment.from); item["to"] = vector(segment.to);
        item["seconds"] = segment.seconds; item["event"] = segment.event; out.push_back(item);
    }
    return out;
}
template <class T>
void put(Dictionary &out, const char *key, const native_core::Recorded<T> &item) {
    Dictionary entry; entry["present"] = item.present; entry["value"] = item.present ? value_of(item.value) : Variant();
    out[key] = entry;
}
Dictionary actor_dictionary(const native_core::ActorMotionDiagnostics &d) {
    Dictionary out;
    put(out, "input_intent", d.input_intent); put(out, "run_speed", d.run_speed);
    put(out, "run_move", d.run_move); put(out, "run_forward_speed", d.run_forward_speed);
    put(out, "run_side_speed", d.run_side_speed); put(out, "run_direction", d.run_direction);
    put(out, "run_demand", d.run_demand); put(out, "run_clamped", d.run_clamped);
    put(out, "run_speed_axis", d.run_speed_axis); put(out, "run_acceleration", d.run_acceleration);
    put(out, "acceleration_limit", d.acceleration_limit); put(out, "run_acceleration_limit", d.run_acceleration_limit);
    put(out, "rooted", d.rooted);
    put(out, "air_control", d.air_control); put(out, "planar_drag", d.planar_drag);
    put(out, "vertical_drag", d.vertical_drag); put(out, "gravity", d.gravity);
    put(out, "jump_launched", d.jump_launched); put(out, "prepared_velocity", d.prepared_velocity);
    put(out, "velocity", d.velocity);
    put(out, "ground_probe_origin", d.ground_probe_origin); put(out, "ground_probe_end", d.ground_probe_end);
    put(out, "ground_probe_hit", d.ground_probe_hit); put(out, "static_grounded", d.static_grounded);
    put(out, "contact_normal", d.contact_normal); put(out, "support_normal", d.support_normal);
    put(out, "support_id", d.support_id);
    put(out, "step_up_probe", d.step_up_probe); put(out, "ledge_probe", d.ledge_probe);
    put(out, "static_collisions", d.static_collisions); put(out, "player_contacts", d.player_contacts);
    put(out, "requested_motion", d.requested_motion); put(out, "clipped_motion", d.clipped_motion);
    put(out, "segments", d.segments); put(out, "collision_notifications", d.collision_notifications);
    put(out, "jump_delay", d.jump_delay); put(out, "edge_grace", d.edge_grace);
    put(out, "landing_recover", d.landing_recover);
    return out;
}
} // namespace

native_core::Vec3 diagnostic_vector(Vector3 value) { return {value.x, value.y, value.z}; }
std::string diagnostic_string(const String &value) { return value.utf8().get_data(); }

Dictionary motion_diagnostics_dictionary(const native_core::MotionDiagnostics &diagnostics) {
    Dictionary actors;
    for (const auto &[id, actor] : diagnostics.actors) actors[String::utf8(id.c_str())] = actor_dictionary(actor);
    Dictionary out; out["actors"] = actors; return out;
}
Dictionary reconciliation_diagnostics_dictionary(const native_core::ReconciliationDiagnostics &d) {
    Dictionary out;
    put(out, "state_tick", d.state_tick); put(out, "predicted_position", d.predicted_position);
    put(out, "authority_position", d.authority_position); put(out, "corrected_position", d.corrected_position);
    put(out, "correction", d.correction); put(out, "replayed_ticks", d.replayed_ticks);
    put(out, "replay_path", d.replay_path);
    return out;
}
Dictionary peer_diagnostics_dictionary(const native_core::PeerContextDiagnostics &diagnostics) {
    Dictionary peers;
    for (const auto &[id, d] : diagnostics.peers) {
        Dictionary out;
        put(out, "received_position", d.received_position); put(out, "received_velocity", d.received_velocity);
        put(out, "received_tick", d.received_tick); put(out, "extrapolated_position", d.extrapolated_position);
        put(out, "prediction_seconds", d.prediction_seconds); put(out, "prediction_ticks", d.prediction_ticks);
        put(out, "warp_path", d.warp_path);
        peers[String::utf8(id.c_str())] = out;
    }
    Dictionary out; out["peers"] = peers; return out;
}

} // namespace godot
