#include "player_contacts.hpp"
#include "motion_diagnostics.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <native_core/protocol_constants.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>

namespace godot {
namespace {
constexpr Vector3 box_size(native_core::protocol::player_contact_size_x, native_core::protocol::player_contact_size_y,
                           native_core::protocol::player_contact_size_z);
constexpr double epsilon = native_core::protocol::player_contact_epsilon;
struct Edge { String negative; String positive; int axis{}; };
struct ContactPair { String a; String b; int index{}; double tolerance{}; };
struct Hit { bool hit{}; bool overlap{}; double fraction{}; Array normals; };
bool same_edge(const Edge &a, const Edge &b) { return a.negative == b.negative && a.positive == b.positive && a.axis == b.axis; }
Array vector_components(Vector3 v) { Array out; out.push_back(double(v.x)); out.push_back(double(v.y)); out.push_back(double(v.z)); return out; }
Dictionary failure(const String &code) { Dictionary result; result["ok"] = false; result["error"] = code; return result; }
double max_abs_component(Vector3 a, Vector3 b) {
    Vector3 extent = a.abs().max(b.abs());
    return extent[extent.max_axis_index()];
}
bool overlap_components(const Array &a, const Array &b, double tolerance) {
    for (int axis = 0; axis < 3; ++axis)
        if (std::abs(double(a[axis]) - double(b[axis])) >= box_size[axis] - tolerance) return false;
    return true;
}
/** Appends the contact planes of one solver segment to both actors of each edge. */
void record_contacts(native_core::MotionDiagnostics &diagnostics, const Array &edges, const Dictionary &positions) {
    for (int e = 0; e < edges.size(); ++e) {
        Dictionary edge = edges[e]; String negative = edge["negative"], positive = edge["positive"]; int axis = edge["axis"];
        Array low = positions[negative], high = positions[positive];
        native_core::Vec3 point{(double(low[0]) + double(high[0])) / 2.0,
                                (double(low[1]) + double(high[1]) + box_size.y) / 2.0,
                                (double(low[2]) + double(high[2])) / 2.0};
        for (bool is_negative : {true, false}) {
            native_core::PlayerContactPlane plane;
            plane.other = diagnostic_string(is_negative ? positive : negative); plane.axis = axis; plane.point = point;
            plane.normal[axis] = is_negative ? -1.0 : 1.0;
            auto &contacts = diagnostics.actor(diagnostic_string(is_negative ? negative : positive)).player_contacts;
            contacts.value.push_back(plane); contacts.present = true;
        }
    }
}
Edge edge_for(const String &a, const String &b, int axis, bool a_negative) {
    return {a_negative ? a : b, a_negative ? b : a, axis};
}
Array touching(const Array &first, const Array &second, Vector3 relative, const ContactPair &pair) {
    Array result;
    for (int axis = 0; axis < 3; ++axis) {
        double delta = double(first[axis]) - double(second[axis]);
        if (std::abs(std::abs(delta) - box_size[axis]) > pair.tolerance) continue;
        bool footprint = true;
        for (int tangent = 0; tangent < 3; ++tangent) {
            if (tangent == axis) continue;
            double separation = double(first[tangent]) - double(second[tangent]);
            if (std::abs(separation) >= box_size[tangent] && separation * double(relative[tangent]) >= 0.0) footprint = false;
            if (std::abs(separation) > box_size[tangent] + pair.tolerance) footprint = false;
        }
        if (footprint) {
            Dictionary item;
            bool a_negative = delta <= 0.0;
            item["negative"] = a_negative ? pair.a : pair.b;
            item["positive"] = a_negative ? pair.b : pair.a;
            item["axis"] = axis; result.push_back(item);
        }
    }
    return result;
}
Dictionary clip(const Dictionary &requests, const Array &contacts) {
    Dictionary low, high;
    Array ids = requests.keys();
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Vector3 requested = requests[id];
        low[id] = requested.min(Vector3()); high[id] = requested.max(Vector3());
    }
    for (int pass = 0; pass < std::max<int64_t>(0, ids.size() - 1); ++pass) {
        Dictionary next_low = low.duplicate(), next_high = high.duplicate();
        for (int i = 0; i < contacts.size(); ++i) {
            Dictionary contact = contacts[i]; String negative = contact["negative"], positive = contact["positive"]; int axis = contact["axis"];
            Vector3 upper = next_high[negative], lower = next_low[positive];
            upper[axis] = std::min(upper[axis], Vector3(high[positive])[axis]);
            lower[axis] = std::max(lower[axis], Vector3(low[negative])[axis]);
            next_high[negative] = upper; next_low[positive] = lower;
        }
        low = next_low; high = next_high;
    }
    Dictionary result;
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Vector3 request = requests[id];
        Vector3 lower = low[id], upper = high[id]; result[id] = request.clamp(lower, upper);
    }
    return result;
}
Hit sweep_components(const Array &offset, const Array &motion, double tolerance) {
    bool initial_overlap = true;
    for (int axis = 0; axis < 3; ++axis) initial_overlap = initial_overlap && std::abs(double(offset[axis])) < box_size[axis] - tolerance;
    if (initial_overlap) return {false, true, 0.0, {}};
    double entry = -std::numeric_limits<double>::infinity(), exit = std::numeric_limits<double>::infinity();
    Array entries;
    for (int axis = 0; axis < 3; ++axis) {
        double travel = motion[axis], separation = offset[axis];
        if (travel == 0.0) { if (std::abs(separation) >= box_size[axis]) return {false, false, 0.0, {}}; continue; }
        double near = (-box_size[axis] - separation) / travel, far = (box_size[axis] - separation) / travel;
        if (near > far) std::swap(near, far);
        Dictionary item; item["axis"] = axis; item["near"] = near; entries.push_back(item);
        entry = std::max(entry, near); exit = std::min(exit, far);
    }
    if (entry >= exit || exit <= 0.0) return {false, false, 0.0, {}};
    if (entry > 1.0) for (int i = 0; i < entries.size(); ++i) {
        Dictionary face = entries[i]; int axis = face["axis"];
        if ((double(face["near"]) - 1.0) * std::abs(double(motion[axis])) > tolerance) return {false, false, 0.0, {}};
    }
    Array normals;
    for (int i = 0; i < entries.size(); ++i) {
        Dictionary face = entries[i]; int axis = face["axis"]; double near = face["near"], travel = motion[axis];
        if (std::abs((entry - near) * travel) > tolerance) continue;
        if (entry < 0.0 && std::abs(near * travel) > tolerance) continue;
        Vector3 normal; normal[axis] = travel > 0.0 ? -1.0 : 1.0; normals.push_back(normal);
    }
    if (normals.is_empty()) return {false, false, 0.0, {}};
    return {true, false, std::clamp(entry, 0.0, 1.0), normals};
}
struct BoxHit { bool hit{}; double fraction{}; Vector3 normal{}; };
BoxHit sweep_box(Vector3 origin, Vector3 motion, Vector3 lower, Vector3 upper) {
    double entry = -std::numeric_limits<double>::infinity(), exit = std::numeric_limits<double>::infinity();
    Vector3 normal;
    for (int axis = 0; axis < 3; ++axis) {
        if (std::abs(double(motion[axis])) < epsilon) {
            if (origin[axis] <= lower[axis] + epsilon || origin[axis] >= upper[axis] - epsilon) return {};
            continue;
        }
        double near = (double(lower[axis]) - origin[axis]) / motion[axis];
        double far = (double(upper[axis]) - origin[axis]) / motion[axis];
        if (near > far) std::swap(near, far);
        if (near > entry) { entry = near; normal = Vector3(); normal[axis] = motion[axis] > 0.0 ? -1.0 : 1.0; }
        exit = std::min(exit, far); if (entry > exit) return {};
    }
    if (entry < -epsilon || entry >= 1.0 || exit < 0.0) return {};
    return {true, std::max(0.0, entry), normal};
}
}

void OVPlayerContacts::_bind_methods() {
    ClassDB::bind_static_method("OVPlayerContacts", D_METHOD("get_size"), &OVPlayerContacts::get_size);
    ClassDB::bind_static_method("OVPlayerContacts", D_METHOD("contact_tolerance", "first", "second"), &OVPlayerContacts::contact_tolerance);
    ClassDB::bind_static_method("OVPlayerContacts", D_METHOD("move_box", "origin", "displacement", "others"), &OVPlayerContacts::move_box);
    ClassDB::bind_static_method("OVPlayerContacts", D_METHOD("sweep_relative", "first", "first_motion", "second", "second_motion", "distance_tolerance"), &OVPlayerContacts::sweep_relative, DEFVAL(0.0));
    ClassDB::bind_static_method("OVPlayerContacts", D_METHOD("sweep_relative_components", "offset", "motion", "tolerance"), &OVPlayerContacts::sweep_relative_components);
    ClassDB::bind_static_method("OVPlayerContacts", D_METHOD("clip_contact_motion", "requests", "contacts"), &OVPlayerContacts::clip_contact_motion);
    ClassDB::bind_static_method("OVPlayerContacts", D_METHOD("select_support", "position", "candidates", "prior"), &OVPlayerContacts::select_support);
    ClassDB::bind_static_method("OVPlayerContacts", D_METHOD("advance", "origins", "requests", "seconds", "event_limit", "certify"), &OVPlayerContacts::advance, DEFVAL(-1), DEFVAL(Callable()));
}
Vector3 OVPlayerContacts::get_size() { return box_size; }
double OVPlayerContacts::contact_tolerance(Vector3 a, Vector3 b) { return std::max(epsilon, max_abs_component(a, b) * 0.00000011920928955078125); }
Dictionary OVPlayerContacts::move_box(Vector3 origin, Vector3 displacement, const Array &others) {
    Vector3 position = origin, remaining = displacement; bool grounded = false, ceiling = false;
    for (int plane = 0; plane < 4; ++plane) {
        double fraction = 1.0; Vector3 normal;
        for (int i = 0; i < others.size(); ++i) {
            Vector3 feet = others[i]; Vector3 lower = feet - box_size; lower.y = feet.y - box_size.y; Vector3 upper = feet + box_size;
            BoxHit hit = sweep_box(position, remaining, lower, upper);
            if (hit.hit && hit.fraction < fraction) { fraction = hit.fraction; normal = hit.normal; }
        }
        position += remaining * fraction;
        if (normal == Vector3()) break;
        grounded = grounded || normal.y > 0.7; ceiling = ceiling || normal.y < -0.7;
        position += normal * epsilon; remaining = (remaining * (1.0 - fraction)).slide(normal);
    }
    Dictionary result; result["position"] = position; result["grounded"] = grounded; result["ceiling"] = ceiling; return result;
}
Dictionary OVPlayerContacts::sweep_relative(Vector3 a, Vector3 a_motion, Vector3 b, Vector3 b_motion, double distance_tolerance) {
    Array offset = vector_components(a - b), motion = vector_components(a_motion - b_motion);
    return sweep_relative_components(offset, motion, std::max(distance_tolerance, contact_tolerance(a, b)));
}
Dictionary OVPlayerContacts::sweep_relative_components(const Array &offset, const Array &motion, double tolerance) {
    if (offset.size() != 3 || motion.size() != 3) return failure("contact_components_invalid");
    Hit hit = sweep_components(offset, motion, tolerance); Dictionary result;
    result["hit"] = hit.hit; result["initial_overlap"] = hit.overlap;
    if (hit.hit) { result["fraction"] = hit.fraction; result["normals"] = hit.normals; }
    return result;
}
Dictionary OVPlayerContacts::clip_contact_motion(const Dictionary &requests, const Array &contacts) { return clip(requests, contacts); }
String OVPlayerContacts::select_support(Vector3 position, const Dictionary &candidates, const String &prior) {
    String selected; Array ids = candidates.keys();
    for (int i = 0; i < ids.size(); ++i) {
        String id = ids[i]; Vector3 feet = candidates[id];
        if (std::abs(double(position.y) - feet.y - box_size.y) > 0.001 || std::abs(double(position.x) - feet.x) >= box_size.x || std::abs(double(position.z) - feet.z) >= box_size.z) continue;
        if (id == prior) return id;
        if (selected.is_empty() || id < selected) selected = id;
    }
    return selected;
}
Dictionary OVPlayerContacts::advance(const Dictionary &origins, const Dictionary &initial_requests,
                                     double seconds, int64_t event_limit, const Callable &certify) {
    return advance_recorded(origins, initial_requests, seconds, event_limit, certify, nullptr);
}
Dictionary OVPlayerContacts::advance_recorded(const Dictionary &origins, const Dictionary &initial_requests,
                                              double seconds, int64_t event_limit, const Callable &certify,
                                              native_core::MotionDiagnostics *diagnostics) {
    Array ids = origins.keys(); ids.sort();
    Dictionary requests = initial_requests.duplicate(true), positions;
    Array pairs; Dictionary escaping;
    for (int i = 0; i < ids.size(); ++i) positions[ids[i]] = vector_components(origins[ids[i]]);
    for (int i = 0; i < ids.size(); ++i) for (int j = i + 1; j < ids.size(); ++j) {
        String a = ids[i], b = ids[j];
        ContactPair pair{a, b, static_cast<int>(pairs.size()), contact_tolerance(origins[a], origins[b])};
        Dictionary item; item["a"] = a; item["b"] = b; item["key"] = pair.index; item["tolerance"] = pair.tolerance; pairs.push_back(item);
        Array a_position = positions[a], b_position = positions[b];
        if (!overlap_components(a_position, b_position, pair.tolerance)) continue;
        int axis = 0;
        for (int component = 1; component < 3; ++component)
            if (std::abs(double(a_position[component]) - double(b_position[component])) / box_size[component] > std::abs(double(a_position[axis]) - double(b_position[axis])) / box_size[axis]) axis = component;
        Dictionary edge; bool a_negative = double(a_position[axis]) <= double(b_position[axis]);
        edge["negative"] = a_negative ? a : b; edge["positive"] = a_negative ? b : a; edge["axis"] = axis; escaping[pair.index] = edge;
    }
    double remaining = seconds; int64_t events = 0;
    int64_t budget = event_limit < 0 ? 16 + 4 * ids.size() : event_limit;
    Dictionary velocities = requests.duplicate(true), ascent_blocked;
    int64_t static_rebuilds = 0;
    auto result_for = [&](bool ok, const String &problem, double elapsed) {
        Dictionary world_positions;
        for (int k = 0; k < ids.size(); ++k) { String id = ids[k]; Array p = positions[id]; world_positions[id] = Vector3(double(p[0]), double(p[1]), double(p[2])); }
        Dictionary result; result["ok"] = ok; result["error"] = problem; result["positions"] = world_positions;
        result["velocities"] = velocities; result["elapsed"] = elapsed; result["events"] = events; return result;
    };
    while (remaining > 0.0) {
        Array edges;
        for (int p = 0; p < pairs.size(); ++p) {
            Dictionary pair_dict = pairs[p]; String a = pair_dict["a"], b = pair_dict["b"]; int key = pair_dict["key"];
            ContactPair pair{a, b, key, pair_dict["tolerance"]};
            if (escaping.has(key)) {
                if (overlap_components(positions[a], positions[b], pair.tolerance)) { edges.push_back(escaping[key]); continue; }
                escaping.erase(key);
            }
            Array found = touching(positions[a], positions[b], Vector3(requests[a]) - Vector3(requests[b]), pair);
            for (int n = 0; n < found.size(); ++n) edges.push_back(found[n]);
        }
        velocities = clip(requests, edges);
        for (int closure = 0; closure < 3 * pairs.size() + ids.size() + 1; ++closure) {
            bool changed = false;
            for (int i = 0; i < ids.size(); ++i) {
                String id = ids[i]; Vector3 requested = requests[id], resolved = velocities[id];
                if (requested.y > 0.0 && resolved.y < requested.y) { requested.y = 0.0; requests[id] = requested; ascent_blocked[id] = true; changed = true; }
            }
            velocities = clip(requests, edges);
            for (int p = 0; p < pairs.size(); ++p) {
                Dictionary pair_dict = pairs[p]; int key = pair_dict["key"]; if (escaping.has(key)) continue;
                String a = pair_dict["a"], b = pair_dict["b"];
                ContactPair pair{a, b, key, pair_dict["tolerance"]};
                Array found = touching(positions[a], positions[b], Vector3(velocities[a]) - Vector3(velocities[b]), pair);
                for (int n = 0; n < found.size(); ++n) {
                    Dictionary candidate = found[n]; bool exists = false;
                    for (int e = 0; e < edges.size(); ++e) { Dictionary current = edges[e]; if (current["negative"] == candidate["negative"] && current["positive"] == candidate["positive"] && current["axis"] == candidate["axis"]) { exists = true; break; } }
                    if (!exists) { edges.push_back(candidate); changed = true; }
                }
            }
            if (!changed) break;
            velocities = clip(requests, edges);
        }
        double duration = remaining; bool has_event = false;
        for (int e = 0; e < edges.size(); ++e) {
            Dictionary edge = edges[e]; String a = edge["negative"], b = edge["positive"]; int face_axis = edge["axis"];
            for (int axis = 0; axis < 3; ++axis) {
                if (axis == face_axis) continue;
                double delta = double(Array(positions[a])[axis]) - double(Array(positions[b])[axis]);
                double speed = Vector3(velocities[a])[axis] - Vector3(velocities[b])[axis];
                if (speed == 0.0) continue;
                double release = (std::copysign(1.0, speed) * box_size[axis] - delta) / speed;
                if (release > 0.0 && release < duration) { duration = release; has_event = true; }
            }
        }
        for (int p = 0; p < pairs.size(); ++p) {
            Dictionary pair = pairs[p]; int key = pair["key"]; if (escaping.has(key)) continue;
            String a = pair["a"], b = pair["b"];
            Array a_pos = positions[a], b_pos = positions[b];
            Array offset, motion;
            for (int axis = 0; axis < 3; ++axis) { offset.push_back(double(a_pos[axis]) - double(b_pos[axis])); motion.push_back((Vector3(velocities[a])[axis] - Vector3(velocities[b])[axis]) * remaining); }
            Hit hit = sweep_components(offset, motion, double(pair["tolerance"]));
            if (hit.hit) { double contact_time = hit.fraction * remaining; if (contact_time < duration) { duration = contact_time; has_event = true; } }
        }
        if (has_event && events >= budget) return result_for(false, "player_contact_events_exhausted", seconds - remaining);
        if (duration <= 0.0) return result_for(false, "player_contact_nonprogress", seconds - remaining);
        if (certify.is_valid()) {
            Dictionary checkpoint = result_for(true, "", seconds - remaining);
            Array cert_args; cert_args.push_back(checkpoint["positions"]); cert_args.push_back(velocities); cert_args.push_back(duration);
            Dictionary certificate = certify.callv(cert_args); int static_pass = 0;
            for (; static_pass < 4; ++static_pass) {
                if (!bool(certificate.get("ok", false)) || double(certificate.get("seconds", duration)) >= duration) break;
                duration = certificate["seconds"]; has_event = true;
                if (duration <= 0.0) return result_for(false, "static_segment_nonprogress", seconds - remaining);
                cert_args[2] = duration; certificate = certify.callv(cert_args);
            }
            if (bool(certificate.get("ok", false)) && double(certificate.get("seconds", duration)) < duration) return result_for(false, "static_segment_events_exhausted", seconds - remaining);
            if (!bool(certificate.get("ok", false))) return result_for(false, certificate.get("error", String("static_segment_rejected")), seconds - remaining);
            Dictionary approved = certificate["velocities"];
            if (approved != velocities) {
                if (static_rebuilds >= 4) return result_for(false, "player_static_rebuilds_exhausted", seconds - remaining);
                for (int i = 0; i < ids.size(); ++i) {
                    String id = ids[i]; Vector3 resolved = velocities[id], target = approved[id];
                    if (target == resolved) continue;
                    Vector3 requested = requests[id];
                    for (int axis = 0; axis < 3; ++axis) if (target[axis] != resolved[axis]) requested[axis] = target[axis];
                    requests[id] = requested;
                }
                static_rebuilds++; continue;
            }
        }
        static_rebuilds = 0;
        if (has_event && events >= budget) return result_for(false, "player_contact_events_exhausted", seconds - remaining);
        if (diagnostics) record_contacts(*diagnostics, edges, positions);
        for (int i = 0; i < ids.size(); ++i) {
            String id = ids[i]; Array p = positions[id]; Vector3 velocity = velocities[id];
            native_core::MotionSegment segment;
            if (diagnostics) segment.from = {double(p[0]), double(p[1]), double(p[2])};
            for (int axis = 0; axis < 3; ++axis) p[axis] = double(p[axis]) + double(velocity[axis]) * duration;
            positions[id] = p;
            if (diagnostics) {
                segment.to = {double(p[0]), double(p[1]), double(p[2])}; segment.seconds = duration; segment.event = has_event;
                auto &segments = diagnostics->actor(diagnostic_string(id)).segments;
                segments.value.push_back(segment); segments.present = true;
            }
        }
        remaining = std::max(0.0, remaining - duration);
        if (has_event) events++;
    }
    Dictionary result = result_for(true, "", seconds); result["ascent_blocked"] = ascent_blocked; return result;
}
} // namespace godot
