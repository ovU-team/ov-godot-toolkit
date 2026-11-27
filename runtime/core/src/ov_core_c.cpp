#include "native_core/ov_core_c.h"

#include "native_core/motion_diagnostics.hpp"
#include "native_core/post_solve.hpp"
#include "native_core/runtime.hpp"
#include "native_core/static_certifier.hpp"
#include "native_core/terrain_samples.hpp"

#include <algorithm>
#include <cmath>
#include <new>
#include <vector>

static_assert(OV_JUMP_INITIAL_SINCE_CONTACT == native_core::kJumpInitialSinceContact,
              "the C header and the core must agree on a new actor's jump_since_contact");

using namespace native_core;

namespace {

Vec3 vec(const double v[3]) { return {v[0], v[1], v[2]}; }
void put(double out[3], Vec3 v) { out[0] = v.x; out[1] = v.y; out[2] = v.z; }
bool finite(const double v[3]) { return std::isfinite(v[0]) && std::isfinite(v[1]) && std::isfinite(v[2]); }

const char *error_name(int code) {
    switch (code) {
        case OV_QUERY_NONE: return "";
        case OV_QUERY_STATIC_OBJECT_COLLISION: return "static_object_collision";
        case OV_QUERY_TERRAIN_STEP_EXCEEDED: return "terrain_step_exceeded";
        default: return "static_query_invalid";
    }
}

} // namespace

extern "C" {

const char *ov_core_version(void) { return "0.1.0"; }

int ov_core_abi_version(void) { return OV_CORE_ABI_VERSION; }
size_t ov_movement_parameters_size(void) { return sizeof(ov_movement_parameters); }
size_t ov_actor_state_size(void) { return sizeof(ov_actor_state); }
size_t ov_actor_input_size(void) { return sizeof(ov_actor_input); }
size_t ov_query_result_size(void) { return sizeof(ov_query_result); }

void ov_movement_parameters_default(ov_movement_parameters *out) {
    if (!out) return;
    const MovementParameters p;
    *out = {p.run_force, p.mass, p.max_forward_speed, p.max_backward_speed, p.max_side_speed,
            p.air_control, p.air_acceleration_scale, p.gravity, p.max_fall_speed,
            p.jump_force, p.min_jump_speed, p.max_jump_speed, p.jump_force_mod, p.scale_z,
            p.resist_speed, p.max_resist_speed, p.resist_factor,
            p.jump_delay_ticks, p.jump_skip_contacts_max, p.jump_count};
}

int ov_move_step(const ov_movement_parameters *parameters, ov_actor_state *actors, size_t n,
                 const ov_actor_input *inputs, double seconds, ov_static_query_fn query, void *user) {
    if (!parameters || !actors || !inputs || !query || n == 0) return OV_ERR_ARGUMENT;
    if (!std::isfinite(seconds) || seconds <= 0.0) return OV_ERR_SECONDS;
    if (n > 1) return OV_ERR_UNSUPPORTED;
    ov_actor_state &actor = actors[0];
    const ov_actor_input &input = inputs[0];
    if (!finite(actor.position) || !finite(actor.velocity) || !std::isfinite(actor.vertical_velocity) ||
            !std::isfinite(input.move_x) || !std::isfinite(input.move_y) || !std::isfinite(input.yaw))
        return OV_ERR_STATE;

    MovementParameters p;
    p.run_force = parameters->run_force; p.mass = parameters->mass;
    p.max_forward_speed = parameters->max_forward_speed; p.max_backward_speed = parameters->max_backward_speed;
    p.max_side_speed = parameters->max_side_speed; p.air_control = parameters->air_control;
    p.air_acceleration_scale = parameters->air_acceleration_scale; p.gravity = parameters->gravity;
    p.max_fall_speed = parameters->max_fall_speed;
    p.jump_force = parameters->jump_force; p.min_jump_speed = parameters->min_jump_speed;
    p.max_jump_speed = parameters->max_jump_speed; p.jump_force_mod = parameters->jump_force_mod;
    p.scale_z = parameters->scale_z;
    p.resist_speed = parameters->resist_speed; p.max_resist_speed = parameters->max_resist_speed;
    p.resist_factor = parameters->resist_factor;
    p.jump_delay_ticks = parameters->jump_delay_ticks;
    p.jump_skip_contacts_max = parameters->jump_skip_contacts_max;
    p.jump_count = parameters->jump_count;

    bool query_failed = false;
    const StaticQuery core_query = [&](Vec3 origin, Vec3 displacement, bool grounded) {
        const double o[3] = {origin.x, origin.y, origin.z}, d[3] = {displacement.x, displacement.y, displacement.z};
        ov_query_result r{};
        QueryResult out;
        if (query(user, o, d, grounded ? 1 : 0, &r) != 0) { query_failed = true; out.error = "static_query_invalid"; return out; }
        out.ok = r.ok != 0; out.error = error_name(r.error);
        out.position = vec(r.position); out.grounded = r.grounded != 0;
        if (r.has_normal) { out.has_normal = true; out.normal = vec(r.normal); }
        if (r.has_floor) { out.has_floor = true; out.floor_y = r.floor_y; }
        return out;
    };

    const Vec3 origin = vec(actor.position);
    // Ground probe, same displacement as the adapter.
    const QueryResult probe = core_query(origin, {0.0, -std::min(0.001, std::max(0.0, origin.y)), 0.0}, false);
    if (!probe.ok && probe.error != "static_object_collision") return OV_ERR_QUERY;
    bool static_ground = probe.ok && probe.grounded && std::abs(probe.position.y - origin.y) <= 0.002 &&
                         actor.vertical_velocity <= 0.0;

    // A lone actor has no support candidates, so it is rooted exactly when statically grounded.
    const bool rooted = static_ground;
    Vec3 intent{};
    if (input.move_x != 0.0 || input.move_y != 0.0)
        intent = original_run_target(input.move_x, input.move_y, input.yaw, p).velocity;
    MovementState state;
    state.velocity = vec(actor.velocity);
    state.vertical_velocity = actor.vertical_velocity;
    if (probe.ok && probe.grounded && probe.has_normal && probe.normal.y > 0.0) state.jump_normal = probe.normal;
    state.jump = {actor.jump_delay, actor.jump_since_contact, actor.jump_presses, actor.jump_contact_timer};
    const PreparedMotion motion = prepare_motion_recorded(state, intent, input.jump != 0, seconds, rooted,
                                                          static_ground, p, nullptr);
    if (motion.launched) static_ground = false;

    // Certify the tick like the Godot adapter: a floor or landing event ends a segment and the
    // rest of the tick runs from the event position. Each event ends one segment, so the
    // loop is bounded; the floor clamp leaves no event once the actor rests at y = 0.
    constexpr int max_segments = 8;
    Vec3 position = origin;
    double remaining = seconds;
    bool settled = false;
    for (int segment = 0; segment < max_segments && !settled; ++segment) {
        const CertifyResult cert = certify_static_motion({{"", position, motion.velocity, static_ground, core_query}}, remaining);
        if (!cert.ok) return OV_ERR_QUERY;
        if (cert.event) {
            const QueryResult moved = core_query(position, motion.velocity * cert.seconds, static_ground);
            if (!moved.ok) return OV_ERR_QUERY;
            position = moved.position; static_ground = moved.grounded; remaining -= cert.seconds;
        } else { position = cert.targets[0]; settled = true; }
    }
    if (!settled) return OV_ERR_QUERY;
    QueryResult solved; solved.ok = true; solved.position = position;

    PostSolveActor post;
    post.position = solved.position;
    post.requested = motion.velocity;
    post.actual = (solved.position - origin) / seconds;
    post.query = core_query;
    const PostSolveResult result = post_solve({post});
    if (!result.ok) return OV_ERR_QUERY;
    const PostSolveActorResult &r = result.actors[0];

    put(actor.position, solved.position);
    put(actor.velocity, post.actual);
    actor.vertical_velocity = r.vertical_velocity;
    actor.static_grounded = r.static_grounded; actor.player_grounded = r.player_grounded;
    actor.grounded = r.grounded; actor.ceiling = r.ceiling;
    actor.jump_delay = motion.jump.delay; actor.jump_since_contact = motion.jump.since_contact;
    actor.jump_presses = motion.jump.presses; actor.jump_contact_timer = motion.jump.contact_timer;
    return OV_OK;
}

struct ov_terrain { TerrainSamples samples; };

ov_terrain *ov_terrain_new(void) { return new (std::nothrow) ov_terrain(); }
void ov_terrain_free(ov_terrain *terrain) { delete terrain; }

int ov_terrain_bind(ov_terrain *terrain, const float *heights, int width, int height,
                    double origin_x, double origin_y, double spacing,
                    const unsigned char *flags, int tiled) {
    if (!terrain || !heights || !flags || width < 2 || height < 2) return OV_ERR_ARGUMENT;
    const size_t w = static_cast<size_t>(width), h = static_cast<size_t>(height);
    const std::vector<float> hs(heights, heights + w * h);
    const std::vector<uint8_t> fs(flags, flags + (w - 1) * (h - 1));
    return terrain->samples.bind(hs, width, height, origin_x, origin_y, spacing, fs, tiled != 0)
               ? OV_OK : OV_ERR_ARGUMENT;
}

int ov_terrain_height_at(const ov_terrain *terrain, double x, double z, double *out_height) {
    if (!terrain || !out_height) return OV_ERR_ARGUMENT;
    const double y = terrain->samples.height_at(x, z);
    if (std::isnan(y)) return OV_ERR_NO_FLOOR;
    *out_height = y;
    return OV_OK;
}

} // extern "C"
