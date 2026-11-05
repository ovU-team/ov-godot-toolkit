#include "motion_certifier.hpp"
#include "motion_diagnostics.hpp"
#include "motion_support.hpp"
#include "player_contacts.hpp"

#include <godot_cpp/core/class_db.hpp>

#include <algorithm>

namespace godot {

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
        if (raw.get_type() != Variant::CALLABLE || !Callable(raw).is_valid()) return motion_error("collision_geometry_unavailable");
        Array args; args.push_back(origin); args.push_back(displacement); args.push_back(grounded);
        Variant result = Callable(raw).callv(args);
        return result.get_type() == Variant::DICTIONARY ? Dictionary(result) : motion_error("static_query_invalid");
    };
    auto can_slide = [](const Dictionary &result) {
        String problem = result.get("error", String()); return problem == "static_object_collision" || problem == "terrain_step_exceeded";
    };
    auto record_query = [](native_core::StaticCollision &collision, int axis, Vector3 origin, Vector3 displacement, const Dictionary &result) {
        native_core::StaticQueryRecord item;
        item.axis = axis; item.origin = diagnostic_vector(origin); item.displacement = diagnostic_vector(displacement);
        item.blocked = !bool(result.get("ok", false));
        item.position = diagnostic_vector(item.blocked ? origin : Vector3(result.get("position", origin)));
        item.error = diagnostic_string(result.get("error", String()));
        item.collider = diagnostic_string(String(result.get("collider", String())));
        if (result.get("normal", Variant()).get_type() == Variant::VECTOR3) item.normal = diagnostic_vector(result["normal"]);
        collision.queries.push_back(item);
    };
    auto resolve = [&](const String &id, Vector3 origin, Vector3 displacement, bool grounded) -> Dictionary {
        Dictionary direct = query(id, origin, displacement, grounded);
        if (bool(direct.get("ok", false)) || !can_slide(direct)) return direct;
        native_core::StaticCollision collision;
        if (diagnostics) { collision.origin = diagnostic_vector(origin); collision.requested = diagnostic_vector(displacement); record_query(collision, -1, origin, displacement, direct); }
        Vector3 position = origin; bool on_ground = grounded;
        for (int axis : {1, 0, 2}) {
            Vector3 component; component[axis] = displacement[axis];
            Dictionary part = query(id, position, component, on_ground);
            if (diagnostics) record_query(collision, axis, position, component, part);
            if (bool(part.get("ok", false))) { position = part.get("position", position); on_ground = part.get("grounded", false); }
            else if (!can_slide(part)) return part;
        }
        if (diagnostics) {
            collision.resolved = diagnostic_vector(position - origin);
            auto &collisions = diagnostics->actor(diagnostic_string(id)).static_collisions;
            collisions.value.push_back(collision); collisions.present = true;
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
            if (!bool(direct.get("ok", false)) || Vector3(direct.get("position", from)).distance_to(target) > tolerance) return motion_error("static_segment_non_linear");
            approved[id] = (target - from) / duration;
        }
    }
    Dictionary result; result["ok"] = true;
    if (static_event < duration) { result["velocities"] = velocities; result["seconds"] = static_event; }
    else { result["velocities"] = approved; result["seconds"] = duration; }
    return result;
}

} // namespace godot
