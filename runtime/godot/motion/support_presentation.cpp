#include "support_presentation.hpp"
#include "peer_motion_context.hpp"
#include "motion_support.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <native_core/protocol_constants.hpp>
#include <godot_cpp/variant/quaternion.hpp>

#include <algorithm>
#include <cmath>

namespace godot {

void OVSupportPresentation::_bind_methods() {
    ClassDB::bind_static_method("OVSupportPresentation", D_METHOD("sample", "motion", "time", "delta", "previous"), &OVSupportPresentation::sample);
    ClassDB::bind_static_method("OVSupportPresentation", D_METHOD("connect_poses", "body", "local_id", "motions", "rendered"), &OVSupportPresentation::connect_poses);
}
Dictionary OVSupportPresentation::sample(Dictionary motion, double time, double delta, Vector3 previous) {
    Variant raw_samples = motion.get("samples", Variant());
    if (raw_samples.get_type() != Variant::ARRAY || Array(raw_samples).is_empty()) return motion_error("motion_samples_invalid");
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
    if (!body) return motion_error("motion_body_api_unavailable");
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
        if (std::abs(position.y - feet.y - native_core::protocol::player_contact_size_y) > 0.001 || std::abs(position.x - feet.x) >= native_core::protocol::player_contact_size_x || std::abs(position.z - feet.z) >= native_core::protocol::player_contact_size_z) continue;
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

} // namespace godot
