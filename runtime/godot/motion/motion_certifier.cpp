#include "motion_certifier.hpp"
#include "motion_diagnostics.hpp"
#include "motion_support.hpp"
#include "player_contacts.hpp"

#include <godot_cpp/core/class_db.hpp>

#include <algorithm>
#include <cmath>
#include <vector>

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
    std::vector<Vector3> steps;  // origin, then the position after each accepted per-axis retry
    auto resolve = [&](const String &id, Vector3 origin, Vector3 displacement, bool grounded) -> Dictionary {
        steps.assign(1, origin);
        Dictionary direct = query(id, origin, displacement, grounded);
        if (bool(direct.get("ok", false)) || !can_slide(direct)) return direct;
        native_core::StaticCollision collision;
        if (diagnostics) { collision.origin = diagnostic_vector(origin); collision.requested = diagnostic_vector(displacement); record_query(collision, -1, origin, displacement, direct); }
        Vector3 position = origin; bool on_ground = grounded;
        for (int axis : {1, 0, 2}) {
            Vector3 component; component[axis] = displacement[axis];
            Dictionary part = query(id, position, component, on_ground);
            if (diagnostics) record_query(collision, axis, position, component, part);
            if (bool(part.get("ok", false))) { position = part.get("position", position); on_ground = part.get("grounded", false); steps.push_back(position); }
            else if (!can_slide(part)) return part;
        }
        if (diagnostics) {
            collision.resolved = diagnostic_vector(position - origin);
            auto &collisions = diagnostics->actor(diagnostic_string(id)).static_collisions;
            collisions.value.push_back(collision); collisions.present = true;
        }
        Dictionary result; result["ok"] = true; result["position"] = position; result["grounded"] = on_ground; return result;
    };
    // Time at which a falling actor meets the floor under its moving footprint.
    // The floor height along the path is not linear on a sloped mesh, so the
    // root of gap(t) = from.y + v.y t - floor(t) is bracketed between the start
    // (gap > 0) and the segment end (gap < 0) and refined by regula falsi; the
    // result leaves the actor within half a contact tolerance above the floor.
    // `velocity` carries the resolved planar motion, so a blocked component
    // does not reject the probes. An actor already resting on the floor at
    // `from` has no landing event.
    auto landing_time = [&](const String &id, Vector3 from, Vector3 velocity, double end_gap, double estimate, double tolerance) -> double {
        auto floor_gap = [&](Vector3 displacement, double &gap) {
            Dictionary at = query(id, from, displacement, false);
            if (!bool(at.get("ok", false)) || !at.has("floor_y")) return false;
            gap = double(from.y) + double(displacement.y) - double(at["floor_y"]);
            return std::isfinite(gap);
        };
        double lo = 0.0, gap_lo = 0.0, hi = duration, gap_hi = end_gap;
        if (!floor_gap(Vector3(), gap_lo)) return estimate;
        if (gap_lo <= tolerance) return duration;
        int side = 0;
        for (int iteration = 0; iteration < 8; ++iteration) {
            const double t = lo + gap_lo * (hi - lo) / (gap_lo - gap_hi);
            double gap = 0.0;
            if (!(t > lo && t < hi) || double(from.y) + double(velocity.y) * t < 0.0 || !floor_gap(velocity * t, gap)) break;
            if (gap >= 0.0) {
                lo = t; gap_lo = gap;
                if (gap <= tolerance * 0.5) return t;
                if (side > 0) gap_hi *= 0.5;
                side = 1;
            } else {
                hi = t; gap_hi = gap;
                if (side < 0) gap_lo *= 0.5;
                side = -1;
            }
        }
        return lo > 0.0 ? lo : estimate;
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
            static_event = std::min(static_event, landing_time(id, from, Vector3((target.x - from.x) / duration, velocity.y, (target.z - from.z) / duration),
                                                               double(from.y) + double(motion.y) - double(target.y),
                                                               (double(target.y) - from.y) / double(velocity.y), tolerance));
        if (target.distance_to(from + velocity * duration) > tolerance) {
            // The segment moves in a straight line, so the per-axis result must
            // be reachable directly. When it is not (the straight path clips a
            // corner the retries went around), the furthest earlier retry that
            // is reachable is approved instead, down to no motion at all.
            auto reachable = [&](Vector3 candidate) {
                if (candidate.distance_to(from) <= tolerance) return true;
                Dictionary direct = query(id, from, candidate - from, bool(static_ground.get(id, false)));
                return bool(direct.get("ok", false)) && Vector3(direct.get("position", from)).distance_to(candidate) <= tolerance;
            };
            bool found = reachable(target);
            for (int64_t k = int64_t(steps.size()) - 1; !found && k >= 0; --k) {
                if (steps[k].distance_to(target) <= tolerance) continue;
                if (reachable(steps[k])) { target = steps[k].distance_to(from) <= tolerance ? from : steps[k]; found = true; }
            }
            if (!found) return motion_error("static_segment_non_linear");
            approved[id] = (target - from) / duration;
        }
    }
    Dictionary result; result["ok"] = true;
    if (static_event < duration) { result["velocities"] = velocities; result["seconds"] = static_event; }
    else { result["velocities"] = approved; result["seconds"] = duration; }
    return result;
}

} // namespace godot
