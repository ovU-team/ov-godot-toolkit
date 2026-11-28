#include "native_core/static_world_policy.hpp"

#include <algorithm>
#include <cmath>
#include <limits>

namespace native_core {
namespace {

constexpr double pi = 3.14159265358979323846;

bool finite(Vec3 v) { return std::isfinite(v.x) && std::isfinite(v.y) && std::isfinite(v.z); }

const ActorBox &body_box() {
    static const ActorBox box = ActorBox::from_body(StaticGeometry::body_bottom, StaticGeometry::body_top, StaticGeometry::body_radius);
    return box;
}

WorldAnswer rejected(const char *error) {
    WorldAnswer answer;
    answer.error = error;
    return answer;
}

}  // namespace

bool StaticWorldPolicy::configure(const TerrainSamples *terrain) {
    if (terrain == nullptr || !terrain->is_bound()) return false;
    terrain_ = terrain;
    return true;
}

double StaticWorldPolicy::terrain_height(double x, double z) const {
    return terrain_ != nullptr ? terrain_->height_at(x, z) : std::numeric_limits<double>::quiet_NaN();
}

std::string StaticWorldPolicy::terrain_missing_error(double x, double z) const {
    return terrain_ != nullptr ? terrain_->missing_floor_error(x, z) : std::string("terrain_frame_unbound");
}

std::string StaticWorldPolicy::geometry_id(std::int32_t object) const {
    const std::string &id = geometry_ != nullptr ? geometry_->object_id(object) : std::string();
    return id.empty() ? std::string(unnamed_hull_id) : id;
}

bool StaticWorldPolicy::within_bounds(Vec3 value) {
    return finite(value) && std::abs(value.x) <= world_horizontal_limit && std::abs(value.z) <= world_horizontal_limit &&
           value.y >= world_min_y && value.y <= world_max_y;
}

FloorAnswer StaticWorldPolicy::floor_at(double x, double z, double probe_top, double hull_top, bool terrain_blocks) const {
    FloorAnswer answer;
    const double terrain_y = terrain_height(x, z);
    double best = -std::numeric_limits<double>::infinity();
    if (std::isfinite(terrain_y) && terrain_y <= probe_top) {
        best = terrain_y;
        answer.source = "terrain";
    } else if (std::isfinite(terrain_y) && terrain_blocks) {
        answer.error = "terrain_step_exceeded";
        answer.has_floor_y = true;
        answer.y = terrain_y;
        return answer;
    }
    if (geometry_ != nullptr) {
        const SurfaceHit top = geometry_->top_below(x, z, hull_top);
        if (top.found && top.y > best) {
            best = top.y;
            answer.source = geometry_id(top.object);
        }
    }
    if (answer.source.empty()) {
        if (std::isfinite(terrain_y)) {
            answer.error = "terrain_step_exceeded";
            answer.has_floor_y = true;
            answer.y = terrain_y;
        } else {
            answer.error = terrain_missing_error(x, z);
        }
        return answer;
    }
    answer.ok = true;
    answer.y = best;
    answer.has_floor_y = true;
    answer.terrain_y = terrain_y;
    return answer;
}

WorldAnswer StaticWorldPolicy::validate_motion(Vec3 origin, Vec3 displacement, bool grounded) const {
    if (geometry_ == nullptr || boxes_ == nullptr) return rejected("collision_geometry_unavailable");
    if (!finite(origin) || !finite(displacement)) return rejected("non_finite_motion");
    const Vec3 candidate = origin + displacement;
    if (!within_bounds(candidate)) return rejected("world_bounds_exceeded");
    const double horizontal = std::sqrt(displacement.x * displacement.x + displacement.z * displacement.z);
    const double slope_allowance = horizontal * std::tan(max_walkable_slope_degrees * (pi / 180.0));
    const double climb_allowance = max_step_height + slope_allowance;
    const double probe_top = std::max(origin.y, candidate.y) + climb_allowance;
    const double hull_top = std::max(origin.y, candidate.y) + max_step_height;
    const double from_terrain = terrain_height(origin.x, origin.z);
    const bool terrain_blocks = !std::isfinite(from_terrain) || origin.y >= from_terrain - terrain_block_margin;
    const FloorAnswer surface = floor_at(candidate.x, candidate.z, probe_top, hull_top, terrain_blocks);
    if (!surface.ok) {
        WorldAnswer answer;
        answer.error = surface.error;
        answer.has_floor_y = surface.has_floor_y;
        if (surface.has_floor_y) answer.floor_y = surface.y;
        return answer;
    }
    const double floor_y = surface.y;
    Vec3 settled = candidate;
    bool on_ground = false;
    if (candidate.y <= floor_y) {
        if (floor_y - origin.y > climb_allowance) {
            WorldAnswer answer = rejected("terrain_step_exceeded");
            answer.has_floor_y = true;
            answer.floor_y = floor_y;
            return answer;
        }
        settled.y = floor_y;
        on_ground = true;
    } else if (grounded && candidate.y - floor_y <= ground_snap_distance + slope_allowance) {
        settled.y = floor_y;
        on_ground = true;
    }
    const SweepContact sweep = geometry_->sweep_to_contact(body_box(), origin, settled - origin);
    std::string wall = sweep.blocked ? geometry_id(sweep.object) : std::string();
    if (wall.empty()) wall = boxes_->collision_at(settled);
    if (!wall.empty()) {
        WorldAnswer answer = rejected("static_object_collision");
        answer.object_id = wall;
        // A body falling straight down whose box comes to rest on a surface is
        // not held there: the fall is projected onto the contact plane so the
        // box slides off. Mixed displacements are left to the caller's retries.
        if (sweep.blocked && !on_ground && displacement.x == 0.0 && displacement.z == 0.0 && displacement.y < 0.0) {
            const ContactSurface contact = geometry_->find_contact(body_box(), sweep.contact);
            if (contact.found) {
                answer.has_normal = true;
                answer.normal = contact.normal;
                const Vec3 fall{0.0, displacement.y, 0.0};
                const Vec3 slide = fall - contact.normal * dot(fall, contact.normal);
                if (slide.x != 0.0 || slide.z != 0.0) {
                    WorldAnswer slid = validate_motion(origin, slide, grounded);
                    if (slid.ok) {
                        slid.has_normal = true;
                        slid.normal = contact.normal;
                        slid.collider = geometry_id(contact.object);
                        return slid;
                    }
                }
            }
        }
        return answer;
    }
    WorldAnswer answer;
    answer.ok = true;
    answer.position = settled;
    answer.grounded = on_ground;
    answer.has_floor_y = true;
    answer.floor_y = floor_y;
    answer.floor_source = surface.source;
    return answer;
}

WorldAnswer StaticWorldPolicy::settle_spawn(Vec3 position) const {
    if (geometry_ == nullptr || boxes_ == nullptr) return rejected("collision_geometry_unavailable");
    if (!finite(position)) return rejected("unknown_world");
    const double ceiling = position.y + spawn_settle_headroom;
    const FloorAnswer surface = floor_at(position.x, position.z, ceiling, ceiling, false);
    if (!surface.ok) {
        WorldAnswer answer;
        answer.error = surface.error;
        return answer;
    }
    const Vec3 settled{position.x, surface.y, position.z};
    const std::int32_t inside = geometry_->penetration(body_box(), settled);
    std::string hit = inside != StaticGeometry::no_object ? geometry_id(inside) : std::string();
    if (hit.empty()) hit = boxes_->collision_at(settled);
    if (!hit.empty()) {
        WorldAnswer answer = rejected("static_object_collision");
        answer.object_id = hit;
        return answer;
    }
    WorldAnswer answer;
    answer.ok = true;
    answer.position = settled;
    answer.grounded = true;
    answer.has_floor_y = true;
    answer.floor_y = settled.y;
    answer.floor_source = surface.source;
    return answer;
}

}  // namespace native_core
