#include "native_core/static_certifier.hpp"

#include <algorithm>
#include <cmath>

namespace native_core {
namespace {

bool slidable(const std::string &error) {
    return error == "static_object_collision" || error == "terrain_step_exceeded";
}

double distance(Vec3 a, Vec3 b) { return length(a - b); }

void record_query(StaticCollision &collision, int axis, Vec3 origin, Vec3 displacement, const QueryResult &result) {
    StaticQueryRecord item;
    item.axis = axis; item.origin = origin; item.displacement = displacement;
    item.blocked = !result.ok;
    item.position = item.blocked ? origin : result.position;
    item.error = result.error;
    item.collider = result.collider;
    if (result.has_normal) item.normal = result.normal;
    collision.queries.push_back(item);
}

struct Resolved {
    QueryResult result;
    std::vector<Vec3> steps; // origin, then the position after each accepted per-axis retry
};

Resolved resolve(const CertifyActor &actor, Vec3 origin, Vec3 displacement, bool grounded, MotionDiagnostics *diagnostics) {
    Resolved out;
    out.steps.assign(1, origin);
    QueryResult direct = actor.query(origin, displacement, grounded);
    if (direct.ok || !slidable(direct.error)) { out.result = direct; return out; }
    StaticCollision collision;
    if (diagnostics) { collision.origin = origin; collision.requested = displacement; record_query(collision, -1, origin, displacement, direct); }
    Vec3 position = origin; bool on_ground = grounded;
    for (std::size_t axis : {1U, 0U, 2U}) {
        Vec3 component{}; component[axis] = displacement[axis];
        QueryResult part = actor.query(position, component, on_ground);
        if (diagnostics) record_query(collision, int(axis), position, component, part);
        if (part.ok) { position = part.position; on_ground = part.grounded; out.steps.push_back(position); }
        else if (!slidable(part.error)) { out.result = part; return out; }
    }
    if (diagnostics) {
        collision.resolved = position - origin;
        auto &collisions = diagnostics->actor(actor.id).static_collisions;
        collisions.value.push_back(collision); collisions.present = true;
    }
    out.result.ok = true; out.result.position = position; out.result.grounded = on_ground;
    return out;
}

// Time at which a falling actor meets the floor under its moving footprint.
// The floor height along the path is not linear on a sloped mesh, so the root of
// gap(t) = from.y + v.y t - floor(t) is bracketed between the start (gap > 0) and
// the segment end (gap < 0) and refined by regula falsi. `velocity` carries the
// resolved planar motion, so a blocked component does not reject the probes. An
// actor already resting on the floor at `from` has no landing event.
double landing_time(const CertifyActor &actor, double duration, Vec3 from, Vec3 velocity, double end_gap,
                    double estimate, double tolerance) {
    auto floor_gap = [&](Vec3 displacement, double &gap) {
        QueryResult at = actor.query(from, displacement, false);
        if (!at.ok || !at.has_floor) return false;
        gap = from.y + displacement.y - at.floor_y;
        return std::isfinite(gap);
    };
    double lo = 0.0, gap_lo = 0.0, hi = duration, gap_hi = end_gap;
    if (!floor_gap(Vec3(), gap_lo)) return estimate;
    if (gap_lo <= tolerance) return duration;
    int side = 0;
    for (int iteration = 0; iteration < 8; ++iteration) {
        const double t = lo + gap_lo * (hi - lo) / (gap_lo - gap_hi);
        double gap = 0.0;
        if (!(t > lo && t < hi) || from.y + velocity.y * t < 0.0 || !floor_gap(velocity * t, gap)) break;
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
}

} // namespace

CertifyResult certify_static_motion(const std::vector<CertifyActor> &actors, double duration, MotionDiagnostics *diagnostics) {
    CertifyResult out;
    double static_event = duration;
    out.velocities.reserve(actors.size());
    for (const CertifyActor &a : actors) out.velocities.push_back(a.velocity);
    std::vector<Vec3> approved = out.velocities;
    for (const CertifyActor &a : actors) out.targets.push_back(a.from);
    auto fail = [&](const std::string &error) { out.ok = false; out.error = error; return out; };
    for (std::size_t i = 0; i < actors.size(); ++i) {
        const CertifyActor &actor = actors[i];
        const Vec3 from = actor.from, velocity = actor.velocity;
        Vec3 motion = velocity * duration;
        if (from.y + motion.y < 0.0) {
            if (from.y > 0.0) static_event = std::min(static_event, -from.y / velocity.y);
            motion.y = -from.y;
        }
        Resolved resolved = resolve(actor, from, motion, actor.static_ground, diagnostics);
        if (!resolved.result.ok) return fail(resolved.result.error);
        Vec3 target = resolved.result.position;
        const double tolerance = contact_tolerance(from, target);
        if (resolved.result.grounded && !actor.static_ground && motion.y < 0.0 && target.y > from.y + motion.y + tolerance && from.y > target.y + tolerance)
            static_event = std::min(static_event, landing_time(actor, duration, from,
                                                               Vec3{(target.x - from.x) / duration, velocity.y, (target.z - from.z) / duration},
                                                               from.y + motion.y - target.y, (target.y - from.y) / velocity.y, tolerance));
        out.targets[i] = target;
        if (distance(target, from + velocity * duration) > tolerance) {
            // The segment moves in a straight line, so the per-axis result must be
            // reachable directly. When it is not (the straight path clips a corner
            // the retries went around), the furthest earlier retry that is reachable
            // is approved instead, down to no motion at all.
            auto reachable = [&](Vec3 candidate) {
                if (distance(candidate, from) <= tolerance) return true;
                QueryResult direct = actor.query(from, candidate - from, actor.static_ground);
                return direct.ok && distance(direct.position, candidate) <= tolerance;
            };
            bool found = reachable(target);
            for (std::int64_t k = std::int64_t(resolved.steps.size()) - 1; !found && k >= 0; --k) {
                if (distance(resolved.steps[k], target) <= tolerance) continue;
                if (reachable(resolved.steps[k])) { target = distance(resolved.steps[k], from) <= tolerance ? from : resolved.steps[k]; found = true; }
            }
            if (!found) return fail("static_segment_non_linear");
            approved[i] = (target - from) / duration;
            out.targets[i] = target;
        }
    }
    out.ok = true;
    out.event = static_event < duration;
    if (out.event) out.seconds = static_event;
    else { out.velocities = approved; out.seconds = duration; }
    return out;
}

} // namespace native_core
