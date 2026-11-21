#pragma once

#include "runtime.hpp"

#include <string>
#include <vector>

namespace native_core {

/**
 * @brief One actor's input to the post-solve step: what the contact solver
 * produced for it, plus the static-world query for that actor.
 *
 * @c query follows the StaticQuery contract (non-mutating). Ground probes are
 * issued as (position, (0, -min(0.001, max(0, position.y)), 0), false); head
 * probes as (position, (0, 0.001, 0), false). A failed query other than the
 * "static_object_collision" error fails the whole step.
 */
struct PostSolveActor {
    std::string id;
    Vec3 position;            ///< Solved position, world units.
    Vec3 requested;           ///< Velocity requested for the tick, units per second.
    Vec3 actual;              ///< Velocity the solver allowed, units per second.
    bool ascent_blocked{};    ///< The solver stopped this actor's rise.
    std::string prior_support; ///< Support id kept when still valid; empty when none.
    StaticQuery query;
};

struct PostSolveActorResult {
    bool static_grounded{};
    bool player_grounded{};
    bool grounded{};          ///< static_grounded || player_grounded.
    bool ceiling{};
    bool ascent_cancelled{};  ///< Rise was blocked or reduced; the caller clears the cached launch rise.
    double vertical_velocity{};
    std::string support;      ///< Selected support id; only meaningful as support when player_grounded.
    Vec3 probe_end;           ///< position + ground probe displacement.
    Vec3 probe_hit;           ///< Position the ground probe reported.
    bool has_normal{};
    Vec3 normal;              ///< Ground probe normal when has_normal.
};

struct PostSolveResult {
    bool ok{};
    std::string error;
    std::size_t failed_actor{}; ///< Index of the actor whose query failed.
    std::vector<PostSolveActorResult> actors; ///< Same order as the input.
};

/**
 * @brief Classifies each actor's ground, support, ceiling and vertical velocity
 * after the contact solver, in a fixed order: every static ground probe, then
 * the rooted fixed point over actors, then per actor support, grounding,
 * ceiling and vertical velocity.
 *
 * Static ground needs a grounded probe within 0.002 of the position and a
 * request or result that is not rising. Support is the contact_size box
 * rule of select_support() over rooted other actors. Ceiling is set when an
 * ascent was cancelled and either another actor stands on this one or the head
 * probe collides or stops short. Cost: O(N^2) per rooted pass, up to N passes,
 * so O(N^3) in the actor count N worst case, plus N + (cancelled) N queries.
 */
PostSolveResult post_solve(const std::vector<PostSolveActor> &actors);

} // namespace native_core
