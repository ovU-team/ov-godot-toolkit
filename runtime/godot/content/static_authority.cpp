#include "static_authority.hpp"

#include "source_terrain_samples.hpp"

#include <godot_cpp/classes/engine.hpp>
#include <godot_cpp/classes/object.hpp>
#include <godot_cpp/classes/physics_direct_space_state3d.hpp>
#include <godot_cpp/classes/physics_server3d.hpp>
#include <godot_cpp/classes/physics_ray_query_parameters3d.hpp>
#include <godot_cpp/classes/physics_shape_query_parameters3d.hpp>
#include <godot_cpp/classes/box_shape3d.hpp>
#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/resource.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/basis.hpp>
#include <godot_cpp/variant/packed_float32_array.hpp>
#include <godot_cpp/variant/utility_functions.hpp>

#include <algorithm>
#include <cmath>
#include <limits>
#include <initializer_list>
#include <utility>

namespace godot {
namespace {
constexpr double EPSILON_SCALE = 1e-6;
constexpr double FLOOR_RAY_LIFT = 0.1;
constexpr int64_t FLOOR_RAY_MAX_RECASTS = 8;
constexpr double CONTACT_PROBE_DISTANCE = 0.0001;
constexpr double FLOOR_MIN_Y = 0.0;

Dictionary make_dictionary(std::initializer_list<std::pair<String, Variant>> entries) {
    Dictionary result;
    for (const auto &entry : entries) result[entry.first] = entry.second;
    return result;
}

bool finite_number_value(const Variant &value) {
    return (value.get_type() == Variant::INT || value.get_type() == Variant::FLOAT) && std::isfinite(static_cast<double>(value));
}

Vector3 bounds_min(const Dictionary &d) { return d["world_min"]; }
Vector3 bounds_max(const Dictionary &d) { return d["world_max"]; }

/** Separating-axis test of a triangle against an axis-aligned box given by its
 * centre and half extents (touching counts as overlap). */
bool triangle_overlaps_box(Vector3 a, Vector3 b, Vector3 c, const Vector3 &centre, const Vector3 &half) {
    a -= centre; b -= centre; c -= centre;
    for (int axis = 0; axis < 3; ++axis) {
        if (std::min({a[axis], b[axis], c[axis]}) > half[axis] || std::max({a[axis], b[axis], c[axis]}) < -half[axis]) return false;
    }
    const Vector3 edges[3] = {b - a, c - b, a - c};
    for (const Vector3 &edge : edges) {
        for (int axis = 0; axis < 3; ++axis) {
            Vector3 unit; unit[axis] = 1.0;
            const Vector3 test = unit.cross(edge);
            if (test.length_squared() < 1e-18) continue;
            const double pa = a.dot(test), pb = b.dot(test), pc = c.dot(test);
            const double radius = half.x * std::abs(test.x) + half.y * std::abs(test.y) + half.z * std::abs(test.z);
            if (std::min({pa, pb, pc}) > radius || std::max({pa, pb, pc}) < -radius) return false;
        }
    }
    const Vector3 normal = (b - a).cross(c - a);
    const double radius = half.x * std::abs(normal.x) + half.y * std::abs(normal.y) + half.z * std::abs(normal.z);
    return std::abs(normal.dot(a)) <= radius;
}

/** True when `normal` from `object` should replace the current best contact. */
bool better_contact(const Vector3 &normal, const String &object, bool found, const Vector3 &best, const String &best_object) {
    if (!found || normal.y > best.y) return true;
    if (normal.y < best.y) return false;
    return object < best_object;
}

struct Vec3d {
    double x = 0.0, y = 0.0, z = 0.0;
    Vec3d() = default;
    Vec3d(double p_x, double p_y, double p_z) : x(p_x), y(p_y), z(p_z) {}
    explicit Vec3d(const Vector3 &v) : x(v.x), y(v.y), z(v.z) {}
    Vec3d operator-(const Vec3d &o) const { return {x - o.x, y - o.y, z - o.z}; }
    double dot(const Vec3d &o) const { return x * o.x + y * o.y + z * o.z; }
    Vec3d cross(const Vec3d &o) const { return {y * o.z - z * o.y, z * o.x - x * o.z, x * o.y - y * o.x}; }
    double length() const { return std::sqrt(dot(*this)); }
};

/** First time t in [0, 1] at which an axis-aligned box (half extents `half`,
 * centre at the origin at t = 0) moving by `path` overlaps triangle a, b, c by
 * more than `skin` on every separating axis; 0 when it already does, and a
 * negative value when it never does. Separating-axis test over the box axes,
 * the triangle normal and the nine edge cross products. */
double first_overlap_time(const Vec3d &a, const Vec3d &b, const Vec3d &c, const Vec3d &half, const Vec3d &path, double skin) {
    const Vec3d edges[3] = {b - a, c - b, a - c};
    Vec3d axes[13];
    int count = 0;
    axes[count++] = {1.0, 0.0, 0.0};
    axes[count++] = {0.0, 1.0, 0.0};
    axes[count++] = {0.0, 0.0, 1.0};
    axes[count++] = edges[0].cross(edges[1]);
    for (const Vec3d &edge : edges) {
        axes[count++] = Vec3d(1.0, 0.0, 0.0).cross(edge);
        axes[count++] = Vec3d(0.0, 1.0, 0.0).cross(edge);
        axes[count++] = Vec3d(0.0, 0.0, 1.0).cross(edge);
    }
    double enter = -INFINITY, leave = INFINITY;
    for (int i = 0; i < count; ++i) {
        const Vec3d &axis = axes[i];
        const double length = axis.length();
        if (length < 1e-12) continue;
        const double pa = a.dot(axis), pb = b.dot(axis), pc = c.dot(axis);
        const double margin = skin * length;
        const double reach = half.x * std::abs(axis.x) + half.y * std::abs(axis.y) + half.z * std::abs(axis.z) - margin;
        const double low = std::min({pa, pb, pc}) - reach, high = std::max({pa, pb, pc}) + reach;
        const double speed = path.dot(axis);
        if (std::abs(speed) < 1e-12 * length) {
            if (low >= 0.0 || high <= 0.0) return -1.0;
            continue;
        }
        double t0 = low / speed, t1 = high / speed;
        if (t0 > t1) std::swap(t0, t1);
        enter = std::max(enter, t0);
        leave = std::min(leave, t1);
        if (enter >= leave) return -1.0;
    }
    if (leave <= 0.0 || enter > 1.0) return -1.0;
    return std::max(enter, 0.0);
}
} // namespace

Dictionary OVStaticHullQueries::constants() {
    return make_dictionary({{"BODY_BOTTOM", BODY_BOTTOM}, {"BODY_TOP", BODY_TOP}, {"BODY_RADIUS", BODY_RADIUS}});
}

void OVStaticHullQueries::_bind_methods() {
    ClassDB::bind_static_method("OVStaticHullQueries", D_METHOD("constants"), &OVStaticHullQueries::constants);
    ClassDB::bind_method(D_METHOD("configure", "space", "body_objects", "collision_mask"), &OVStaticHullQueries::configure, DEFVAL(0xffffffffU));
    ClassDB::bind_method(D_METHOD("top_below", "x", "z", "y_max"), &OVStaticHullQueries::top_below);
    ClassDB::bind_method(D_METHOD("penetration", "feet"), &OVStaticHullQueries::penetration);
    ClassDB::bind_method(D_METHOD("sweep", "from_feet", "to_feet"), &OVStaticHullQueries::sweep);
    ClassDB::bind_method(D_METHOD("contact", "feet"), &OVStaticHullQueries::contact);
}

bool OVStaticHullQueries::configure(const RID &p_space, const Dictionary &p_body_objects, int64_t p_collision_mask) {
    space = p_space;
    body_objects = p_body_objects;
    collision_mask = static_cast<uint32_t>(p_collision_mask);
    concave_faces.clear();
    if (ray_query.is_null()) ray_query.instantiate();
    if (body_query.is_null()) body_query.instantiate();
    if (box_shape.is_null()) box_shape.instantiate();
    if (contact_query.is_null()) contact_query.instantiate();
    if (contact_shape.is_null()) contact_shape.instantiate();
    if (reach_query.is_null()) reach_query.instantiate();
    if (reach_shape.is_null()) reach_shape.instantiate();
    mesh_triangles.clear();
    if (ray_query.is_null() || body_query.is_null() || box_shape.is_null() || contact_query.is_null() || contact_shape.is_null() ||
            reach_query.is_null() || reach_shape.is_null()) return false;
    ray_query->set_collision_mask(collision_mask);
    ray_query->set_collide_with_bodies(true);
    ray_query->set_collide_with_areas(false);
    ray_query->set_hit_from_inside(false);
    ray_query->set_hit_back_faces(true);
    box_shape->set_size(Vector3(BODY_RADIUS * 2.0, BODY_TOP - BODY_BOTTOM, BODY_RADIUS * 2.0));
    body_query->set_shape(Ref<Resource>(box_shape));
    body_query->set_collision_mask(collision_mask);
    body_query->set_collide_with_bodies(true);
    body_query->set_collide_with_areas(false);
    body_query->set_margin(0.0f);
    contact_shape->set_size(Vector3(BODY_RADIUS * 2.0, BODY_TOP - BODY_BOTTOM + CONTACT_DISTANCE, BODY_RADIUS * 2.0));
    contact_query->set_shape(Ref<Resource>(contact_shape));
    contact_query->set_collision_mask(collision_mask);
    contact_query->set_collide_with_bodies(true);
    contact_query->set_collide_with_areas(false);
    contact_query->set_margin(0.0f);
    reach_query->set_shape(Ref<Resource>(reach_shape));
    reach_query->set_collision_mask(collision_mask);
    reach_query->set_collide_with_bodies(true);
    reach_query->set_collide_with_areas(false);
    reach_query->set_margin(0.0f);
    return space.is_valid();
}

PhysicsDirectSpaceState3D *OVStaticHullQueries::direct_state() const {
    if (!space.is_valid()) return nullptr;
    PhysicsServer3D *server = PhysicsServer3D::get_singleton();
    return server == nullptr ? nullptr : server->space_get_direct_state(space);
}

String OVStaticHullQueries::object_id(const RID &body) const {
    const String id = String(body_objects.get(body, String()));
    return id.is_empty() ? String("interior_hull") : id;
}

Transform3D OVStaticHullQueries::body_origin(const Vector3 &feet) {
    return Transform3D(Basis(), feet + Vector3(0.0, (BODY_BOTTOM + BODY_TOP) * 0.5, 0.0));
}

Dictionary OVStaticHullQueries::top_below(double x, double z, double y_max) {
    PhysicsDirectSpaceState3D *state_object = direct_state();
    if (state_object == nullptr || ray_query.is_null()) return {};
    double start = y_max + FLOOR_RAY_LIFT;
    for (int64_t i = 0; i < FLOOR_RAY_MAX_RECASTS; ++i) {
        ray_query->set_from(Vector3(x, start, z));
        ray_query->set_to(Vector3(x, FLOOR_MIN_Y - 1.0, z));
        const Dictionary hit = state_object->intersect_ray(ray_query);
        if (hit.is_empty()) return {};
        const double y = static_cast<Vector3>(hit["position"]).y;
        if (y <= y_max) return make_dictionary({{"y", y}, {"object_id", object_id(static_cast<godot::RID>(hit["rid"]))}});
        start = y - 0.0005;
    }
    return {};
}

String OVStaticHullQueries::penetration(const Vector3 &feet) {
    PhysicsDirectSpaceState3D *state = direct_state();
    if (state == nullptr || body_query.is_null()) return "";
    body_query->set_transform(body_origin(feet));
    body_query->set_motion(Vector3());
    const TypedArray<Dictionary> hits = state->intersect_shape(body_query, 1);
    if (hits.is_empty()) return "";
    const Dictionary hit = hits[0];
    const Variant hit_rid = hit.get("rid", Variant());
    const RID body = static_cast<godot::RID>(hit_rid);
    return object_id(body);
}

String OVStaticHullQueries::sweep(const Vector3 &from_feet, const Vector3 &to_feet) {
    Vector3 contact_feet;
    return sweep_to_contact(from_feet, to_feet, contact_feet);
}

String OVStaticHullQueries::hull_sweep(PhysicsDirectSpaceState3D *state, const Vector3 &from_feet, const Vector3 &path, double &contact_t) {
    contact_t = 0.0;
    const Vector3 to_feet = from_feet + path;
    if (!penetration(from_feet).is_empty()) {
        const String endpoint = penetration(to_feet);
        if (!endpoint.is_empty()) return endpoint;
    }
    body_query->set_transform(body_origin(from_feet));
    body_query->set_motion(path);
    const PackedFloat32Array fractions = state->cast_motion(body_query);
    body_query->set_motion(Vector3());
    if (fractions.size() == 2 && fractions[1] >= 1.0f) return "";
    const double contact = fractions.size() == 2 ? fractions[1] : 1.0;
    contact_t = fractions.size() == 2 ? double(fractions[0]) : 0.0;
    const double probe_t = std::min(1.0, contact + CONTACT_PROBE_DISTANCE / path.length());
    String blocker = penetration(from_feet + path * probe_t);
    if (blocker.is_empty()) blocker = penetration(to_feet);
    return blocker.is_empty() ? String("interior_hull") : blocker;
}

const OVStaticHullQueries::MeshTriangles &OVStaticHullQueries::world_triangles(PhysicsServer3D *server, const RID &body, int32_t index) {
    auto &shapes = mesh_triangles[body.get_id()];
    auto found = shapes.find(index);
    if (found != shapes.end()) return found->second;
    MeshTriangles &mesh = shapes[index];
    mesh.object = object_id(body);
    const RID shape = server->body_get_shape(body, index);
    const Variant data = server->shape_get_data(shape);
    const PackedVector3Array faces = data.get_type() == Variant::DICTIONARY ? PackedVector3Array(Dictionary(data).get("faces", PackedVector3Array())) : PackedVector3Array();
    const Transform3D xform = Transform3D(server->body_get_state(body, PhysicsServer3D::BODY_STATE_TRANSFORM)) * server->body_get_shape_transform(body, index);
    const Vector3 *points = faces.ptr();
    mesh.triangles.reserve(faces.size() / 3);
    for (int64_t f = 0; f + 2 < faces.size(); f += 3) {
        MeshTriangle triangle;
        triangle.a = xform.xform(points[f]);
        triangle.b = xform.xform(points[f + 1]);
        triangle.c = xform.xform(points[f + 2]);
        if ((triangle.b - triangle.a).cross(triangle.c - triangle.a).length_squared() < 1e-18) continue;
        triangle.normal = Plane(triangle.a, triangle.b, triangle.c).normal;
        triangle.min = triangle.a.min(triangle.b).min(triangle.c);
        triangle.max = triangle.a.max(triangle.b).max(triangle.c);
        mesh.triangles.push_back(triangle);
    }
    return mesh;
}

String OVStaticHullQueries::sweep_to_contact(const Vector3 &from_feet, const Vector3 &to_feet, Vector3 &contact_feet) {
    contact_feet = from_feet;
    PhysicsDirectSpaceState3D *state = direct_state();
    PhysicsServer3D *server = PhysicsServer3D::get_singleton();
    if (state == nullptr || server == nullptr || body_query.is_null() || reach_query.is_null()) return "";
    const Vector3 path = to_feet - from_feet;
    if (path.length_squared() < 1e-12) {
        // Mesh polygons are culled against the motion (0x40fa50); a body
        // that does not move meets none, so only a hull can hold it.
        body_query->set_transform(body_origin(to_feet));
        const TypedArray<Dictionary> overlaps = state->intersect_shape(body_query, 32);
        for (int64_t i = 0; i < overlaps.size(); ++i) {
            const Dictionary hit = overlaps[i];
            const RID body = hit.get("rid", RID());
            if (server->shape_get_type(server->body_get_shape(body, int32_t(hit.get("shape", 0)))) != PhysicsServer3D::SHAPE_CONCAVE_POLYGON)
                return object_id(body);
        }
        return "";
    }
    // Everything the swept body box can reach: an empty result clears the path
    // without a swept query.
    const Vector3 start = body_origin(from_feet).origin;
    const Vector3 half(BODY_RADIUS, (BODY_TOP - BODY_BOTTOM) * 0.5, BODY_RADIUS);
    const Vector3 reach_margin(0.01, 0.01, 0.01);
    const Vector3 low = start.min(start + path) - half - reach_margin;
    const Vector3 high = start.max(start + path) + half + reach_margin;
    reach_shape->set_size(high - low);
    reach_query->set_transform(Transform3D(Basis(), (low + high) * 0.5));
    int32_t limit = 64;
    TypedArray<Dictionary> hits = state->intersect_shape(reach_query, limit);
    if (hits.size() >= limit) hits = state->intersect_shape(reach_query, limit = 1024);
    if (hits.is_empty()) return "";
    TypedArray<RID> meshes;
    std::vector<std::pair<RID, int32_t>> mesh_shapes;
    bool hulls = false;
    for (int64_t i = 0; i < hits.size(); ++i) {
        const Dictionary hit = hits[i];
        const RID body = hit.get("rid", RID());
        const int32_t index = int32_t(hit.get("shape", 0));
        if (server->shape_get_type(server->body_get_shape(body, index)) != PhysicsServer3D::SHAPE_CONCAVE_POLYGON) { hulls = true; continue; }
        mesh_shapes.emplace_back(body, index);
        if (!meshes.has(body)) meshes.push_back(body);
    }
    double best = INFINITY;
    String blocker;
    if (hulls) {
        double hull_t = 0.0;
        if (!meshes.is_empty()) body_query->set_exclude(meshes);
        const String hull = hull_sweep(state, from_feet, path, hull_t);
        if (!meshes.is_empty()) body_query->set_exclude(TypedArray<RID>());
        if (!hull.is_empty()) { best = hull_t; blocker = hull; contact_feet = from_feet + path * hull_t; }
    }
    // Mesh triangles, one-sided against the motion (ExtrudedPolyList::end 0x40fa50).
    const Vec3d origin(start), extents(half), motion(path);
    double mesh_t = INFINITY;
    String mesh_blocker;
    for (const auto &entry : mesh_shapes) {
        const MeshTriangles &mesh = world_triangles(server, entry.first, entry.second);
        for (const MeshTriangle &triangle : mesh.triangles) {
            if (triangle.max.x < low.x || triangle.max.y < low.y || triangle.max.z < low.z ||
                    triangle.min.x > high.x || triangle.min.y > high.y || triangle.min.z > high.z) continue;
            if (triangle.normal.dot(path) > 0.0f) continue;
            const double t = first_overlap_time(Vec3d(triangle.a) - origin, Vec3d(triangle.b) - origin, Vec3d(triangle.c) - origin,
                                                extents, motion, CONTACT_SKIN);
            if (t < 0.0) continue;
            if (t < mesh_t || (t == mesh_t && mesh.object < mesh_blocker)) { mesh_t = t; mesh_blocker = mesh.object; }
        }
    }
    if (!mesh_blocker.is_empty()) {
        const double safe_t = std::max(0.0, mesh_t - CONTACT_SKIN / path.length());
        if (blocker.is_empty() || safe_t < best) { blocker = mesh_blocker; contact_feet = from_feet + path * safe_t; }
    }
    return blocker;
}

Dictionary OVStaticHullQueries::contact(const Vector3 &feet) {
    Vector3 normal;
    String object;
    if (!find_contact(feet, normal, object)) return {};
    return make_dictionary({{"object_id", object}, {"normal", normal}});
}

bool OVStaticHullQueries::find_contact(const Vector3 &feet, Vector3 &normal, String &object) {
    PhysicsDirectSpaceState3D *state = direct_state();
    PhysicsServer3D *server = PhysicsServer3D::get_singleton();
    if (state == nullptr || server == nullptr || contact_query.is_null()) return false;
    const double bottom = feet.y + BODY_BOTTOM - CONTACT_DISTANCE;
    const Vector3 centre(feet.x, (bottom + feet.y + BODY_TOP) * 0.5, feet.z);
    const Vector3 half(BODY_RADIUS, (feet.y + BODY_TOP - bottom) * 0.5, BODY_RADIUS);
    contact_query->set_transform(Transform3D(Basis(), centre));
    const TypedArray<Dictionary> hits = state->intersect_shape(contact_query, 32);
    bool found = false;
    bool convex = false;
    for (int64_t i = 0; i < hits.size(); ++i) {
        const Dictionary hit = hits[i];
        const RID body = hit.get("rid", RID());
        const int32_t index = int32_t(hit.get("shape", 0));
        const RID shape = server->body_get_shape(body, index);
        if (server->shape_get_type(shape) != PhysicsServer3D::SHAPE_CONCAVE_POLYGON) { convex = true; continue; }
        auto cached = concave_faces.find(shape.get_id());
        if (cached == concave_faces.end()) {
            const Variant data = server->shape_get_data(shape);
            const PackedVector3Array faces = data.get_type() == Variant::DICTIONARY ? PackedVector3Array(Dictionary(data).get("faces", PackedVector3Array())) : PackedVector3Array();
            cached = concave_faces.emplace(shape.get_id(), faces).first;
        }
        const PackedVector3Array &faces = cached->second;
        const Transform3D xform = Transform3D(server->body_get_state(body, PhysicsServer3D::BODY_STATE_TRANSFORM)) * server->body_get_shape_transform(body, index);
        const String id = object_id(body);
        const Vector3 *points = faces.ptr();
        for (int64_t f = 0; f + 2 < faces.size(); f += 3) {
            const Vector3 a = xform.xform(points[f]), b = xform.xform(points[f + 1]), c = xform.xform(points[f + 2]);
            if (!triangle_overlaps_box(a, b, c, centre, half)) continue;
            Vector3 face = (b - a).cross(c - a);
            if (face.length_squared() < 1e-18) continue;
            face.normalize();
            if (face.dot(centre - a) < 0.0) face = -face;
            if (better_contact(face, id, found, normal, object)) { normal = face; object = id; found = true; }
        }
    }
    if (convex) {
        const Dictionary rest = state->get_rest_info(contact_query);
        if (!rest.is_empty()) {
            const RID body = rest.get("rid", RID());
            const int32_t index = int32_t(rest.get("shape", 0));
            if (server->shape_get_type(server->body_get_shape(body, index)) != PhysicsServer3D::SHAPE_CONCAVE_POLYGON) {
                Vector3 face = rest.get("normal", Vector3());
                const String id = object_id(body);
                if (face.length_squared() > 1e-12) {
                    face.normalize();
                    if (better_contact(face, id, found, normal, object)) { normal = face; object = id; found = true; }
                }
            }
        }
    }
    return found;
}

bool OVStaticObjectBoxes::finite_number(const Variant &value) { return finite_number_value(value); }

bool OVStaticObjectBoxes::finite_array3(const Variant &value) {
    if (value.get_type() != Variant::ARRAY) return false;
    const Array a = value;
    if (a.size() != 3) return false;
    for (int64_t i = 0; i < 3; ++i) if (!finite_number(a[i])) return false;
    return true;
}

Vector3 OVStaticObjectBoxes::array_to_vec3(const Array &value) {
    return Vector3(static_cast<double>(value[0]), static_cast<double>(value[1]), static_cast<double>(value[2]));
}

void OVStaticObjectBoxes::_bind_methods() {
    ClassDB::bind_method(D_METHOD("configure", "world_doc", "legacy_visual_boxes"), &OVStaticObjectBoxes::configure, DEFVAL(false));
    ClassDB::bind_method(D_METHOD("is_legacy_visual_boxes"), &OVStaticObjectBoxes::is_legacy_visual_boxes);
    ClassDB::bind_method(D_METHOD("collision_at", "point"), &OVStaticObjectBoxes::collision_at);
    ClassDB::bind_method(D_METHOD("get_colliders"), &OVStaticObjectBoxes::get_colliders);
    ClassDB::bind_method(D_METHOD("get_stats"), &OVStaticObjectBoxes::get_stats);
    ClassDB::bind_method(D_METHOD("get_grid"), &OVStaticObjectBoxes::get_grid);
}

bool OVStaticObjectBoxes::configure(const Dictionary &world_doc, bool legacy_visual_boxes) {
    Array output;
    legacy = legacy_visual_boxes;
    stats = make_dictionary({{"blocking", 0}, {"rotated", 0}, {"skipped_degenerate_scale", 0}, {"zero_axis_identity", 0},
        {"dts_profiles_excluded", 0}, {"legacy_visual_boxes", legacy_visual_boxes}});
    grid.clear();
    const Variant raw_objects = world_doc.get("objects", Dictionary());
    Array object_values;
    if (raw_objects.get_type() == Variant::DICTIONARY) object_values = Dictionary(raw_objects).values();
    else if (raw_objects.get_type() == Variant::ARRAY) object_values = raw_objects;
    const Dictionary assets = world_doc.get("assets", Dictionary());
    const Array interior_classes = {"ClientEditInteriorInstance", "InteriorInstance"};
    for (int64_t i = 0; i < object_values.size(); ++i) {
        if (object_values[i].get_type() != Variant::DICTIONARY) continue;
        const Dictionary obj = object_values[i];
        const String profile = obj.get("collision_profile", "none");
        if (profile == "none") continue;
        const String asset_id = String(obj.get("asset_id", ""));
        const Variant asset_value = assets.get(asset_id, Variant());
        const bool interior_asset = asset_value.get_type() == Variant::DICTIONARY && String(Dictionary(asset_value).get("kind", "")) == "interior";
        if (interior_classes.has(String(obj.get("class", ""))) || interior_asset) {
            stats["interiors_excluded"] = int64_t(stats.get("interiors_excluded", 0)) + 1;
            continue;
        }
        if (!legacy_visual_boxes && (profile == "source" || profile == "unknown" || profile == "blocked")) {
            stats["dts_profiles_excluded"] = int64_t(stats["dts_profiles_excluded"]) + 1;
            continue;
        }
        if (obj.get("bounds", Variant()).get_type() != Variant::DICTIONARY || obj.get("transform", Variant()).get_type() != Variant::DICTIONARY) continue;
        const Dictionary bounds = obj["bounds"];
        const Dictionary tr = obj["transform"];
        if (String(bounds.get("space", "")) != "asset_local" || !finite_array3(bounds.get("godot_min", Variant())) ||
            !finite_array3(bounds.get("godot_max", Variant())) || !finite_array3(tr.get("position", Variant()))) continue;
        const Variant raw_scale = tr.get("scale", Variant());
        const Vector3 scale = finite_array3(raw_scale) ? array_to_vec3(raw_scale) : Vector3(1, 1, 1);
        if (std::abs(scale.x) < EPSILON_SCALE || std::abs(scale.y) < EPSILON_SCALE || std::abs(scale.z) < EPSILON_SCALE) {
            stats["skipped_degenerate_scale"] = int64_t(stats["skipped_degenerate_scale"]) + 1;
            continue;
        }
        Basis basis;
        const Variant raw_rotation = tr.get("rotation", Variant());
        if (raw_rotation.get_type() == Variant::ARRAY) {
            const Array rotation = raw_rotation;
            if (rotation.size() == 4 && finite_number(rotation[0]) && finite_number(rotation[1]) && finite_number(rotation[2]) && finite_number(rotation[3])) {
                const Vector3 axis(static_cast<double>(rotation[0]), static_cast<double>(rotation[1]), static_cast<double>(rotation[2]));
                const double angle = rotation[3];
                if (axis.length() > EPSILON_SCALE) {
                    basis = Basis(axis.normalized(), angle);
                    if (std::abs(angle) > EPSILON_SCALE) stats["rotated"] = int64_t(stats["rotated"]) + 1;
                } else if (std::abs(angle) > EPSILON_SCALE) stats["zero_axis_identity"] = int64_t(stats["zero_axis_identity"]) + 1;
            }
        }
        const Transform3D xform(basis * Basis::from_scale(scale), array_to_vec3(tr["position"]));
        const Vector3 a = array_to_vec3(bounds["godot_min"]), b = array_to_vec3(bounds["godot_max"]);
        const Vector3 local_min(std::min(a.x,b.x),std::min(a.y,b.y),std::min(a.z,b.z));
        const Vector3 local_max(std::max(a.x,b.x),std::max(a.y,b.y),std::max(a.z,b.z));
        Vector3 world_min(INFINITY, INFINITY, INFINITY), world_max(-INFINITY, -INFINITY, -INFINITY);
        for (int corner_index = 0; corner_index < 8; ++corner_index) {
            const Vector3 corner(corner_index & 1 ? local_max.x : local_min.x, corner_index & 2 ? local_max.y : local_min.y,
                                 corner_index & 4 ? local_max.z : local_min.z);
            const Vector3 p = xform.basis.xform(corner) + xform.origin;
            world_min = world_min.min(p);
            world_max = world_max.max(p);
        }
        output.append(make_dictionary({{"object_id", String(obj.get("object_id", ""))}, {"inverse", xform.affine_inverse()},
            {"local_min", local_min}, {"local_max", local_max}, {"world_min", world_min}, {"world_max", world_max}}));
    }
    colliders = output;
    stats["blocking"] = output.size();
    for (int64_t index = 0; index < output.size(); ++index) {
        const Dictionary collider = output[index];
        const Vector3 wmin = collider["world_min"], wmax = collider["world_max"];
        for (int64_t cx = Math::floor(wmin.x / STATIC_GRID_CELL); cx <= Math::floor(wmax.x / STATIC_GRID_CELL); ++cx) {
            for (int64_t cz = Math::floor(wmin.z / STATIC_GRID_CELL); cz <= Math::floor(wmax.z / STATIC_GRID_CELL); ++cz) {
                const Vector2i key(cx, cz);
                Array cell = grid.get(key, Array());
                cell.append(index);
                grid[key] = cell;
            }
        }
    }
    Dictionary packed_grid;
    Array keys = grid.keys();
    for (int64_t i = 0; i < keys.size(); ++i) {
        const Vector2i key = keys[i];
        const Array cell = grid[key];
        PackedInt32Array packed;
        for (int64_t j = 0; j < cell.size(); ++j) packed.append(int32_t(cell[j]));
        packed_grid[key] = packed;
    }
    grid = packed_grid;
    stats["grid_cells"] = packed_grid.size();
    return true;
}

String OVStaticObjectBoxes::collision_at(const Vector3 &point) const {
    const double e = COLLISION_EPSILON;
    const Vector2i key(int64_t(std::floor(point.x / STATIC_GRID_CELL)), int64_t(std::floor(point.z / STATIC_GRID_CELL)));
    const PackedInt32Array cell = grid.get(key, PackedInt32Array());
    for (int64_t i = 0; i < cell.size(); ++i) {
        const Dictionary c = colliders[cell[i]];
        const Vector3 wmin = bounds_min(c), wmax = bounds_max(c);
        if (point.x < wmin.x - e || point.y < wmin.y - e || point.z < wmin.z - e || point.x > wmax.x + e || point.y > wmax.y + e || point.z > wmax.z + e) continue;
        const Transform3D inverse = c["inverse"].operator Transform3D();
        const Vector3 local = inverse.basis.xform(point) + inverse.origin;
        const Vector3 lmin = c["local_min"], lmax = c["local_max"];
        if (local.x >= lmin.x-e && local.x <= lmax.x+e && local.y >= lmin.y-e && local.y <= lmax.y+e && local.z >= lmin.z-e && local.z <= lmax.z+e) return c["object_id"];
    }
    return "";
}

Dictionary OVStaticWorldPolicy::constants() {
    return make_dictionary({{"WORLD_HORIZONTAL_LIMIT", WORLD_HORIZONTAL_LIMIT}, {"WORLD_MIN_Y", WORLD_MIN_Y}, {"WORLD_MAX_Y", WORLD_MAX_Y},
        {"MAX_STEP_HEIGHT", MAX_STEP_HEIGHT}, {"MAX_WALKABLE_SLOPE_DEGREES", MAX_WALKABLE_SLOPE_DEGREES},
        {"GROUND_SNAP_DISTANCE", GROUND_SNAP_DISTANCE}, {"SPAWN_SETTLE_HEADROOM", SPAWN_SETTLE_HEADROOM}});
}

void OVStaticWorldPolicy::_bind_methods() {
    ClassDB::bind_static_method("OVStaticWorldPolicy", D_METHOD("constants"), &OVStaticWorldPolicy::constants);
    ClassDB::bind_method(D_METHOD("configure", "terrain"), &OVStaticWorldPolicy::configure);
    ClassDB::bind_method(D_METHOD("bind_hulls", "hulls"), &OVStaticWorldPolicy::bind_hulls);
    ClassDB::bind_method(D_METHOD("bind_boxes", "boxes"), &OVStaticWorldPolicy::bind_boxes);
    ClassDB::bind_method(D_METHOD("within_bounds", "value"), &OVStaticWorldPolicy::within_bounds);
    ClassDB::bind_method(D_METHOD("validate_motion", "origin", "displacement", "grounded"), &OVStaticWorldPolicy::validate_motion, DEFVAL(true));
    ClassDB::bind_method(D_METHOD("floor_at", "x", "z", "probe_top", "hull_top", "terrain_blocks"), &OVStaticWorldPolicy::floor_at);
    ClassDB::bind_method(D_METHOD("settle_spawn", "position"), &OVStaticWorldPolicy::settle_spawn);
}

bool OVStaticWorldPolicy::finite_vector(const Vector3 &value) { return value.is_finite(); }
bool OVStaticWorldPolicy::within_bounds(const Vector3 &value) const {
    return finite_vector(value) && std::abs(value.x) <= WORLD_HORIZONTAL_LIMIT && std::abs(value.z) <= WORLD_HORIZONTAL_LIMIT && value.y >= WORLD_MIN_Y && value.y <= WORLD_MAX_Y;
}
bool OVStaticWorldPolicy::configure(const Ref<OVSourceTerrainSamples> &p_terrain) {
    if (p_terrain.is_null() || !p_terrain->is_bound()) return false;
    terrain = p_terrain; return true;
}

Dictionary OVStaticWorldPolicy::floor_at(double x, double z, double probe_top, double hull_top, bool terrain_blocks) const {
    const double terrain_y = terrain->height_at(x,z);
    double best = -INFINITY; String source;
    if (std::isfinite(terrain_y) && terrain_y <= probe_top) { best = terrain_y; source = "terrain"; }
    else if (std::isfinite(terrain_y) && terrain_blocks) return make_dictionary({{"ok",false},{"error","terrain_step_exceeded"},{"floor_y",terrain_y}});
    const Dictionary top = hulls.is_valid() ? hulls->top_below(x,z,hull_top) : Dictionary();
    if (!top.is_empty() && double(top["y"]) > best) { best = top["y"]; source = top["object_id"]; }
    if (source.is_empty()) {
        if (std::isfinite(terrain_y)) return make_dictionary({{"ok",false},{"error","terrain_step_exceeded"},{"floor_y",terrain_y}});
        return make_dictionary({{"ok",false},{"error",terrain->missing_floor_error(x,z)}});
    }
    return make_dictionary({{"ok",true},{"y",best},{"source",source},{"terrain_y",terrain_y}});
}

Dictionary OVStaticWorldPolicy::validate_motion(const Vector3 &origin, const Vector3 &displacement, bool grounded) const {
    if (hulls.is_null() || boxes.is_null()) return make_dictionary({{"ok",false},{"error","collision_geometry_unavailable"}});
    if (!finite_vector(origin) || !finite_vector(displacement)) return make_dictionary({{"ok",false},{"error","non_finite_motion"}});
    const Vector3 candidate = origin + displacement;
    if (!within_bounds(candidate)) return make_dictionary({{"ok",false},{"error","world_bounds_exceeded"}});
    const double horizontal = Vector2(displacement.x, displacement.z).length();
    const double slope_allowance = horizontal * std::tan(Math::deg_to_rad(MAX_WALKABLE_SLOPE_DEGREES));
    const double climb_allowance = MAX_STEP_HEIGHT + slope_allowance;
    const double probe_top = std::max(origin.y,candidate.y) + climb_allowance;
    const double hull_top = std::max(origin.y,candidate.y) + MAX_STEP_HEIGHT;
    const double from_terrain = terrain->height_at(origin.x,origin.z);
    const bool terrain_blocks = !std::isfinite(from_terrain) || origin.y >= from_terrain - 0.05;
    const Dictionary surface = floor_at(candidate.x,candidate.z,probe_top,hull_top,terrain_blocks);
    if (!bool(surface.get("ok",false))) {
        Dictionary rejected = make_dictionary({{"ok",false},{"error",String(surface.get("error","terrain_footprint_exceeded"))}});
        if (surface.has("floor_y")) rejected["floor_y"] = surface["floor_y"];
        return rejected;
    }
    const double floor_y = surface["y"];
    Vector3 settled = candidate; bool on_ground = false;
    if (candidate.y <= floor_y) {
        if (floor_y - origin.y > climb_allowance) return make_dictionary({{"ok",false},{"error","terrain_step_exceeded"},{"floor_y",floor_y}});
        settled.y = floor_y; on_ground = true;
    } else if (grounded && candidate.y - floor_y <= GROUND_SNAP_DISTANCE + slope_allowance) { settled.y = floor_y; on_ground = true; }
    Vector3 contact_feet;
    String wall = hulls->sweep_to_contact(origin,settled,contact_feet);
    const bool hull_wall = !wall.is_empty();
    if (wall.is_empty()) wall = boxes->collision_at(settled);
    if (!wall.is_empty()) {
        Dictionary rejected = make_dictionary({{"ok",false},{"error","static_object_collision"},{"object_id",wall}});
        // An unsupported body whose fall is stopped by its box resting on a
        // surface is not held there: the fall is projected onto the contact
        // plane so the box slides off. Only a purely vertical fall is
        // redirected, so mixed displacements keep the caller's per-axis retries.
        Vector3 normal; String touched;
        if (hull_wall && !on_ground && displacement.x == 0.0 && displacement.z == 0.0 && displacement.y < 0.0 &&
                hulls->find_contact(contact_feet,normal,touched)) {
            rejected["normal"] = normal;
            const Vector3 fall(0.0,displacement.y,0.0);
            const Vector3 slide = fall - normal * fall.dot(normal);
            if (slide.x != 0.0 || slide.z != 0.0) {
                Dictionary slid = validate_motion(origin,slide,grounded);
                if (bool(slid.get("ok",false))) { slid["normal"] = normal; slid["collider"] = touched; return slid; }
            }
        }
        return rejected;
    }
    return make_dictionary({{"ok",true},{"position",settled},{"grounded",on_ground},{"floor_y",floor_y},{"floor_source",surface["source"]}});
}

Dictionary OVStaticWorldPolicy::settle_spawn(const Vector3 &position) const {
    if (hulls.is_null() || boxes.is_null()) return make_dictionary({{"ok",false},{"error","collision_geometry_unavailable"}});
    if (!finite_vector(position)) return make_dictionary({{"ok",false},{"error","unknown_world"}});
    const double ceiling = position.y + SPAWN_SETTLE_HEADROOM;
    const Dictionary surface = floor_at(position.x,position.z,ceiling,ceiling,false);
    if (!bool(surface.get("ok",false))) return make_dictionary({{"ok",false},{"error",String(surface.get("error","spawn_floor_unavailable"))}});
    const Vector3 settled(position.x,double(surface["y"]),position.z);
    String hit = hulls->penetration(settled);
    if (hit.is_empty()) hit = boxes->collision_at(settled);
    if (!hit.is_empty()) return make_dictionary({{"ok",false},{"error","static_object_collision"},{"object_id",hit}});
    return make_dictionary({{"ok",true},{"position",settled},{"grounded",true},{"floor_y",settled.y},{"floor_source",surface["source"]}});
}
} // namespace godot
