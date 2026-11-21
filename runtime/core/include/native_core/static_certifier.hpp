#pragma once

#include "motion_diagnostics.hpp"
#include "runtime.hpp"

#include <string>
#include <vector>

namespace native_core {

/**
 * @brief One actor's input to the static certifier: where it starts, the
 * velocity the contact timeline asks for, and its non-mutating world query.
 *
 * @c query follows the StaticQuery contract. Its result may carry @c has_floor
 * and @c floor_y (the floor height under the swept footprint); the landing-time
 * search needs them and falls back to a linear estimate without them.
 */
struct CertifyActor {
    std::string id;
    Vec3 from;               ///< Start position, metres.
    Vec3 velocity;           ///< Requested velocity, m/s.
    bool static_ground{};    ///< Already resting on static ground at `from`.
    StaticQuery query;
};

/**
 * @brief Outcome of certify_static_motion().
 *
 * On failure only @c error is set (the first failing query's error code). On
 * success @c seconds is the duration the segment may run: the whole duration,
 * or the earliest floor or landing event when one falls inside it. In the event
 * case @c velocities equals the requested velocities; otherwise it holds the
 * approved velocity (target - from) / duration per actor, in input order.
 */
struct CertifyResult {
    bool ok{};
    std::string error;
    std::vector<Vec3> velocities;
    std::vector<Vec3> targets; ///< Position each actor reaches after the full duration, input order; unset entries equal from.
    double seconds{};
    bool event{};            ///< seconds is shorter than the requested duration.
};

/**
 * @brief Certifies that every actor's straight-line motion over `duration` is
 * reachable in the static world, in a fixed per-actor order.
 *
 * Order: floor clamp (motion.y = -from.y below y = 0, event at
 * -from.y / velocity.y); direct query with per-axis slide retries (y, x, z) on
 * static_object_collision or terrain_step_exceeded; landing-time event by
 * regula falsi (8 iterations) when a grounded descent was cut short and the
 * actor was not already on static ground; then the reachability check of the
 * slid target with a fallback to the furthest reachable earlier retry,
 * failing with static_segment_non_linear. Moved from the Godot adapter
 * OVMotionCertifier unchanged in order and constants.
 *
 * @param diagnostics Optional; receives each blocked displacement and its retries.
 * Cost: O(N) per call in the actor count N, each actor issuing at most
 * 6 + 8 + (retries + 2) queries, a constant.
 */
CertifyResult certify_static_motion(const std::vector<CertifyActor> &actors, double duration,
                                    MotionDiagnostics *diagnostics = nullptr);

} // namespace native_core
