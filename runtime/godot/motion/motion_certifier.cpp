#include "motion_certifier.hpp"
#include "motion_diagnostics.hpp"
#include "motion_support.hpp"

#include <native_core/static_certifier.hpp>

#include <godot_cpp/core/class_db.hpp>

#include <vector>

namespace godot {
namespace {
native_core::Vec3 core(Vector3 v) { return {v.x, v.y, v.z}; }
Vector3 godot_vector(native_core::Vec3 v) { return Vector3(v.x, v.y, v.z); }
}

void OVMotionCertifier::_bind_methods() {
    ClassDB::bind_method(D_METHOD("certify", "positions", "velocities", "duration"), &OVMotionCertifier::certify);
}
void OVMotionCertifier::configure(const Dictionary &value) {
    queries = value.get("queries", Dictionary()); static_ground = value.get("static_ground", Dictionary());
}
Dictionary OVMotionCertifier::certify(const Dictionary &positions, const Dictionary &velocities, double duration) {
    Array ids = positions.keys();
    std::vector<native_core::CertifyActor> actors;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i];
        native_core::CertifyActor actor;
        actor.id = diagnostic_string(id); actor.from = core(positions[id]); actor.velocity = core(velocities[id]);
        actor.static_ground = bool(static_ground.get(id, false));
        Variant raw = queries.get(id, Variant());
        actor.query = [raw](native_core::Vec3 origin, native_core::Vec3 displacement, bool grounded) {
            native_core::QueryResult out;
            if (raw.get_type() != Variant::CALLABLE || !Callable(raw).is_valid()) { out.error = "collision_geometry_unavailable"; return out; }
            Array args; args.push_back(godot_vector(origin)); args.push_back(godot_vector(displacement)); args.push_back(grounded);
            Variant result = Callable(raw).callv(args);
            if (result.get_type() != Variant::DICTIONARY) { out.error = "static_query_invalid"; return out; }
            Dictionary d = result;
            out.ok = bool(d.get("ok", false));
            out.error = diagnostic_string(d.get("error", String()));
            out.position = out.ok || d.has("position") ? core(d.get("position", godot_vector(origin))) : origin;
            out.grounded = bool(d.get("grounded", false));
            out.collider = diagnostic_string(String(d.get("collider", String())));
            if (d.get("normal", Variant()).get_type() == Variant::VECTOR3) { out.has_normal = true; out.normal = core(d["normal"]); }
            if (d.has("floor_y")) { out.has_floor = true; out.floor_y = double(d["floor_y"]); }
            return out;
        };
        actors.push_back(std::move(actor));
    }
    const native_core::CertifyResult certified = native_core::certify_static_motion(actors, duration, diagnostics);
    if (!certified.ok) return motion_error(String::utf8(certified.error.c_str()));
    Dictionary approved = velocities.duplicate();
    if (!certified.event)
        for (int i = 0; i < ids.size(); ++i) approved[ids[i]] = godot_vector(certified.velocities[i]);
    Dictionary result; result["ok"] = true;
    result["velocities"] = certified.event ? velocities : approved; result["seconds"] = certified.seconds;
    return result;
}

} // namespace godot
