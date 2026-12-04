#include "native_core/ov_core_c.h"

#include "native_core/static_geometry.hpp"
#include "native_core/static_object_boxes.hpp"
#include "native_core/static_world_policy.hpp"
#include "native_core/terrain_samples.hpp"

#include <cmath>
#include <deque>
#include <new>
#include <string>
#include <unordered_map>
#include <vector>

using namespace native_core;

namespace {

/// SA error strings in OV_WORLD_* order; index is the code.
constexpr const char *kWorldErrors[] = {
    "",
    "collision_geometry_unavailable",
    "non_finite_motion",
    "unknown_world",
    "world_bounds_exceeded",
    "terrain_step_exceeded",
    "terrain_frame_unbound",
    "terrain_no_floor",
    "terrain_footprint_exceeded",
    "static_object_collision",
};
constexpr int kWorldErrorCount = static_cast<int>(sizeof(kWorldErrors) / sizeof(kWorldErrors[0]));
static_assert(kWorldErrorCount == OV_WORLD_STATIC_OBJECT_COLLISION + 1, "one string per OV_WORLD_* code");

int world_error_code(const std::string &error) {
    for (int code = 0; code < kWorldErrorCount; ++code)
        if (error == kWorldErrors[code]) return code;
    return -1;  // not produced by StaticWorldPolicy; the C test checks every string it returns
}

bool finite_all(const double *v, std::size_t n) {
    for (std::size_t i = 0; i < n; ++i)
        if (!std::isfinite(v[i])) return false;
    return true;
}
Vec3 vec(const double v[3]) { return {v[0], v[1], v[2]}; }
void put(double out[3], Vec3 v) { out[0] = v.x; out[1] = v.y; out[2] = v.z; }
bool finite(Vec3 v) { return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); }

/// Transform3D::xform order: each row's dot product, then the origin component.
Vec3 place(const double t[12], const double p[3]) {
    return {t[0] * p[0] + t[1] * p[1] + t[2] * p[2] + t[3],
            t[4] * p[0] + t[5] * p[1] + t[6] * p[2] + t[7],
            t[8] * p[0] + t[9] * p[1] + t[10] * p[2] + t[11]};
}

}  // namespace

/**
 * @brief The world behind ov_static_world: the three stores, the policy over them and the id
 * table. ids is a deque so its strings (and their c_str()) never move once added.
 */
struct ov_static_world {
    TerrainSamples terrain;
    StaticGeometry geometry;
    StaticObjectBoxes boxes;
    StaticWorldPolicy policy;
    bool finished = false;
    std::deque<std::string> ids;
    std::unordered_map<std::string, int> id_index;

    ov_static_world() {
        intern("terrain");
        intern(StaticWorldPolicy::unnamed_hull_id);
    }
    int intern(const std::string &id) {
        const auto found = id_index.find(id);
        if (found != id_index.end()) return found->second;
        const int index = static_cast<int>(ids.size());
        ids.push_back(id);
        id_index.emplace(id, index);
        return index;
    }
    int lookup(const std::string &id) const {
        if (id.empty()) return OV_WORLD_NO_ID;
        const auto found = id_index.find(id);
        return found != id_index.end() ? found->second : OV_WORLD_NO_ID;
    }
    void fill(const WorldAnswer &a, ov_world_answer *out) const {
        *out = ov_world_answer{};
        out->ok = a.ok ? 1 : 0;
        out->error = a.ok ? OV_WORLD_NONE : world_error_code(a.error);
        out->object_id = lookup(a.object_id);
        out->grounded = a.grounded ? 1 : 0;
        out->has_floor_y = a.has_floor_y ? 1 : 0;
        out->floor_y = a.has_floor_y ? a.floor_y : 0.0;
        out->floor_source = lookup(a.floor_source);
        out->has_floor_source = out->floor_source != OV_WORLD_NO_ID ? 1 : 0;
        out->has_normal = a.has_normal ? 1 : 0;
        if (a.has_normal) put(out->normal, a.normal);
        out->collider = lookup(a.collider);
        if (a.ok) put(out->position, a.position);
    }
};

extern "C" {

size_t ov_world_answer_size(void) { return sizeof(ov_world_answer); }
size_t ov_floor_answer_size(void) { return sizeof(ov_floor_answer); }

const char *ov_world_error_string(int code) {
    return code >= 0 && code < kWorldErrorCount ? kWorldErrors[code] : nullptr;
}

ov_static_world *ov_static_world_new(void) {
    try {
        return new ov_static_world();
    } catch (...) {
        return nullptr;
    }
}

void ov_static_world_free(ov_static_world *world) { delete world; }

int ov_static_world_add_hull(ov_static_world *world, const char *object_id, const double *points,
                             size_t count, const double transform[12], int *out_id) {
    if (!world || !object_id || !points || !transform || count == 0) return OV_ERR_ARGUMENT;
    if (world->finished) return OV_ERR_WORLD_PHASE;
    if (!finite_all(transform, 12) || !finite_all(points, 3 * count)) return OV_ERR_ARGUMENT;
    try {
        std::vector<Vec3> placed;
        placed.reserve(count);
        for (size_t i = 0; i < count; ++i) {
            placed.push_back(place(transform, points + 3 * i));
            if (!finite(placed.back())) return OV_ERR_ARGUMENT;
        }
        const std::string id(object_id);
        const int index = world->intern(id.empty() ? std::string(StaticWorldPolicy::unnamed_hull_id) : id);
        const std::int32_t object = world->geometry.add_object(id);
        if (object == StaticGeometry::no_object || !world->geometry.add_hull(object, placed)) return OV_ERR_ARGUMENT;
        if (out_id) *out_id = index;
        return OV_OK;
    } catch (const std::bad_alloc &) {
        return OV_ERR_MEMORY;
    }
}

int ov_static_world_add_mesh(ov_static_world *world, const char *object_id, const double *triangles,
                             size_t count, const double transform[12], int backface_collision,
                             int *out_id) {
    if (!world || !object_id || !triangles || !transform || count == 0) return OV_ERR_ARGUMENT;
    if (world->finished) return OV_ERR_WORLD_PHASE;
    if (!finite_all(transform, 12) || !finite_all(triangles, 9 * count)) return OV_ERR_ARGUMENT;
    try {
        std::vector<Vec3> placed;
        placed.reserve(3 * count);
        for (size_t i = 0; i < 3 * count; ++i) {
            placed.push_back(place(transform, triangles + 3 * i));
            if (!finite(placed.back())) return OV_ERR_ARGUMENT;
        }
        const std::string id(object_id);
        const int index = world->intern(id.empty() ? std::string(StaticWorldPolicy::unnamed_hull_id) : id);
        const std::int32_t object = world->geometry.add_object(id);
        if (object == StaticGeometry::no_object) return OV_ERR_ARGUMENT;
        // With finite input add_triangle refuses only degenerate triangles, which SA drops too.
        for (size_t i = 0; i < count; ++i)
            world->geometry.add_triangle(object, placed[3 * i], placed[3 * i + 1], placed[3 * i + 2],
                                         backface_collision != 0);
        if (out_id) *out_id = index;
        return OV_OK;
    } catch (const std::bad_alloc &) {
        return OV_ERR_MEMORY;
    }
}

int ov_static_world_add_box(ov_static_world *world, const char *object_id, const double position[3],
                            const double axis[3], double angle, const double scale[3],
                            const double local_a[3], const double local_b[3], int *out_id) {
    if (!world || !object_id || !position || !axis || !scale || !local_a || !local_b) return OV_ERR_ARGUMENT;
    if (world->finished) return OV_ERR_WORLD_PHASE;
    try {
        const std::string id(object_id);
        if (world->boxes.add(id, vec(position), vec(axis), angle, vec(scale), vec(local_a), vec(local_b)) ==
            StaticObjectBoxes::no_box)
            return OV_ERR_ARGUMENT;
        const int index = id.empty() ? OV_WORLD_NO_ID : world->intern(id);
        if (out_id) *out_id = index;
        return OV_OK;
    } catch (const std::bad_alloc &) {
        return OV_ERR_MEMORY;
    }
}

int ov_static_world_bind_terrain(ov_static_world *world, const float *heights, int width, int height,
                                 double origin_x, double origin_y, double spacing,
                                 const unsigned char *flags, int tiled) {
    if (!world || !heights || !flags || width < 2 || height < 2) return OV_ERR_ARGUMENT;
    if (world->finished) return OV_ERR_WORLD_PHASE;
    try {
        const size_t w = static_cast<size_t>(width), h = static_cast<size_t>(height);
        const std::vector<float> hs(heights, heights + w * h);
        const std::vector<uint8_t> fs(flags, flags + (w - 1) * (h - 1));
        return world->terrain.bind(hs, width, height, origin_x, origin_y, spacing, fs, tiled != 0)
                   ? OV_OK : OV_ERR_ARGUMENT;
    } catch (const std::bad_alloc &) {
        return OV_ERR_MEMORY;
    }
}

int ov_static_world_finish(ov_static_world *world) {
    if (!world) return OV_ERR_ARGUMENT;
    if (world->finished) return OV_ERR_WORLD_PHASE;
    try {
        world->geometry.build();
    } catch (const std::bad_alloc &) {
        return OV_ERR_MEMORY;
    }
    world->policy.configure(&world->terrain);  // binds nothing when no terrain was bound
    world->policy.bind_geometry(&world->geometry);
    world->policy.bind_boxes(&world->boxes);
    world->finished = true;
    return OV_OK;
}

int ov_static_world_validate_motion(const ov_static_world *world, const double origin[3],
                                    const double displacement[3], int grounded, ov_world_answer *out) {
    if (!world || !origin || !displacement || !out) return OV_ERR_ARGUMENT;
    try {
        world->fill(world->policy.validate_motion(vec(origin), vec(displacement), grounded != 0), out);
        return OV_OK;
    } catch (const std::bad_alloc &) {
        return OV_ERR_MEMORY;
    }
}

int ov_static_world_floor_at(const ov_static_world *world, double x, double z, double probe_top,
                             double hull_top, int terrain_blocks, ov_floor_answer *out) {
    if (!world || !out) return OV_ERR_ARGUMENT;
    try {
        const FloorAnswer a = world->policy.floor_at(x, z, probe_top, hull_top, terrain_blocks != 0);
        *out = ov_floor_answer{};
        out->ok = a.ok ? 1 : 0;
        out->error = a.ok ? OV_WORLD_NONE : world_error_code(a.error);
        out->has_y = a.has_floor_y ? 1 : 0;
        out->y = a.has_floor_y ? a.y : 0.0;
        out->source = world->lookup(a.source);
        out->has_source = out->source != OV_WORLD_NO_ID ? 1 : 0;
        out->has_terrain_y = a.ok && std::isfinite(a.terrain_y) ? 1 : 0;
        out->terrain_y = out->has_terrain_y ? a.terrain_y : 0.0;
        return OV_OK;
    } catch (const std::bad_alloc &) {
        return OV_ERR_MEMORY;
    }
}

int ov_static_world_settle_spawn(const ov_static_world *world, const double position[3],
                                 ov_world_answer *out) {
    if (!world || !position || !out) return OV_ERR_ARGUMENT;
    try {
        world->fill(world->policy.settle_spawn(vec(position)), out);
        return OV_OK;
    } catch (const std::bad_alloc &) {
        return OV_ERR_MEMORY;
    }
}

int ov_static_world_query(void *user, const double origin[3], const double displacement[3],
                          int grounded, ov_query_result *out) {
    const ov_static_world *world = static_cast<const ov_static_world *>(user);
    ov_world_answer a;
    if (!out || ov_static_world_validate_motion(world, origin, displacement, grounded, &a) != OV_OK) return 1;
    *out = ov_query_result{};
    out->ok = a.ok;
    out->error = a.ok ? OV_QUERY_NONE
               : a.error == OV_WORLD_STATIC_OBJECT_COLLISION ? OV_QUERY_STATIC_OBJECT_COLLISION
               : a.error == OV_WORLD_TERRAIN_STEP_EXCEEDED ? OV_QUERY_TERRAIN_STEP_EXCEEDED
               : OV_QUERY_INVALID;
    for (int i = 0; i < 3; ++i) out->position[i] = a.ok ? a.position[i] : origin[i];
    out->grounded = a.grounded;
    out->has_normal = a.has_normal;
    for (int i = 0; i < 3; ++i) out->normal[i] = a.normal[i];
    out->has_floor = a.has_floor_y;
    out->floor_y = a.floor_y;
    return 0;
}

const char *ov_static_world_id(const ov_static_world *world, int id) {
    if (!world || id < 0 || static_cast<size_t>(id) >= world->ids.size()) return nullptr;
    return world->ids[static_cast<size_t>(id)].c_str();
}

int ov_static_world_id_count(const ov_static_world *world) {
    return world ? static_cast<int>(world->ids.size()) : 0;
}

}  // extern "C"
