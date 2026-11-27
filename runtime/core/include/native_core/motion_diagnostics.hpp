#pragma once

#include "runtime.hpp"

#include <cstdint>
#include <string>
#include <utility>
#include <vector>

namespace native_core {

/// One diagnostic value of a movement tick.
///
/// Movement code only calls record(); it never reads a Recorded value, so
/// simulation results cannot depend on whether diagnostics are collected.
/// `present` stays false while no movement system computes the value, and
/// debug views draw such an item as absent rather than hiding it. A later
/// movement system makes an item present by recording it at the point where
/// it computes the value.
template <class T>
struct Recorded {
    T value{};
    bool present{};
    void record(const T &next) { value = next; present = true; }
};

/// One static query made while resolving a blocked displacement.
/// The first entry of a collision is the direct query; the following entries
/// are the per-axis slide retries in the order the resolver issued them.
struct StaticQueryRecord {
    int axis{-1};               ///< -1 for the direct query, otherwise 0 (x), 1 (y) or 2 (z).
    Vec3 origin{};              ///< Feet position the query started from, metres.
    Vec3 displacement{};        ///< Requested displacement, metres.
    Vec3 position{};            ///< Position reported by the query, or origin when blocked.
    bool blocked{};             ///< True when the query rejected the displacement.
    std::string error;          ///< Query error code when blocked.
    std::string collider;       ///< Collider identity reported by the query, empty when unknown.
    Vec3 normal{};              ///< Plane normal reported by the query; zero when unknown.
};

/// One static collision: a displacement the world query rejected, with the
/// slide retries the resolver made and the clipped result it accepted.
struct StaticCollision {
    Vec3 origin{};
    Vec3 requested{};           ///< Displacement asked of the world, metres.
    Vec3 resolved{};            ///< Displacement accepted after slide retries, metres.
    std::vector<StaticQueryRecord> queries;
};

/// A contact plane between two player boxes in one solver segment.
struct PlayerContactPlane {
    std::string other;          ///< Identity of the other actor.
    int axis{};                 ///< Face axis: 0 (x), 1 (y) or 2 (z).
    Vec3 normal{};              ///< Unit normal facing this actor.
    Vec3 point{};               ///< Midpoint of the two box centres on the shared face, metres.
};

/// One constant-velocity segment of the contact timeline.
struct MotionSegment {
    Vec3 from{};
    Vec3 to{};
    double seconds{};
    bool event{};               ///< True when the segment ended at a contact or static event.
};

/// Per-actor values of one movement tick, in metres, seconds and m/s.
struct ActorMotionDiagnostics {
    Recorded<Vec3> input_intent;            ///< Requested planar velocity (the run target for raw move input).
    Recorded<double> run_speed;             ///< Run target speed from raw move input; absent for intent callers.
    Recorded<std::string> run_speed_axis;   ///< Cap that set run_speed: forward, backward, side or none.
    Recorded<Vec3> run_move;                ///< Clamped raw move as (strafe, forward, 0); absent for intent callers.
    Recorded<double> run_forward_speed;     ///< Forward or backward candidate: max forward * y when y > 0, else max backward * |y|.
    Recorded<double> run_side_speed;        ///< Side candidate: max side * |x|.
    Recorded<Vec3> run_direction;           ///< run_move normalized as (x, y, 0); zero for no input.
    Recorded<double> run_demand;            ///< Planar |target - velocity| before the acceleration limit, m/s.
    Recorded<bool> run_clamped;             ///< True when the demand exceeded acceleration_limit and was cut to it.
    Recorded<Vec3> run_acceleration;        ///< Planar velocity change per second from run or air acceleration.
    Recorded<double> acceleration_limit;    ///< Largest planar velocity change allowed this tick.
    Recorded<double> run_acceleration_limit; ///< acceleration_limit per second, m/s^2 (runForce / mass, scaled in the air).
    Recorded<bool> rooted;                  ///< Static or player support at the start of the tick.
    Recorded<Vec3> air_control;             ///< Planar velocity change per second applied under air control; zero when rooted.
    Recorded<Vec3> planar_drag;             ///< Planar velocity change per second from resistance.
    Recorded<double> vertical_drag;         ///< Vertical velocity change per second from resistance.
    Recorded<double> gravity;               ///< Vertical velocity change per second from gravity.
    Recorded<bool> jump_launched;
    Recorded<Vec3> prepared_velocity;       ///< Requested velocity handed to the contact solver.
    Recorded<Vec3> velocity;                ///< Measured displacement velocity after the tick.

    Recorded<Vec3> ground_probe_origin;     ///< Start of the downward ground probe.
    Recorded<Vec3> ground_probe_end;        ///< End of the requested probe displacement.
    Recorded<Vec3> ground_probe_hit;        ///< Position the probe query reported.
    Recorded<bool> static_grounded;
    Recorded<Vec3> contact_normal;          ///< Static contact normal reported by the world query.
    Recorded<Vec3> support_normal;          ///< Normal of the supporting surface.
    Recorded<std::string> support_id;       ///< Supporting player, empty for none.

    Recorded<Vec3> step_up_probe;           ///< Not computed by the current movement systems.
    Recorded<Vec3> ledge_probe;             ///< Not computed by the current movement systems.

    Recorded<std::vector<StaticCollision>> static_collisions;
    Recorded<std::vector<PlayerContactPlane>> player_contacts;
    Recorded<Vec3> requested_motion;        ///< Displacement requested this tick.
    Recorded<Vec3> clipped_motion;          ///< Displacement accepted this tick.
    Recorded<std::vector<MotionSegment>> segments;
    Recorded<std::vector<std::string>> collision_notifications;  ///< Not sent by the current movement systems.

    Recorded<double> jump_delay;            ///< JumpState::delay after the tick, ticks of 32 ms.
    Recorded<double> edge_grace;            ///< JumpState::since_contact after the tick, ticks of 32 ms; a ground jump needs it below jump_skip_contacts_max.
    Recorded<double> landing_recover;       ///< Not computed by the current movement systems.
};

/// Diagnostics of one movement tick for every actor it advanced, in first
/// recorded order.
struct MotionDiagnostics {
    std::vector<std::pair<std::string, ActorMotionDiagnostics>> actors;

    /// Returns the entry for `id`, creating it on first use.
    ActorMotionDiagnostics &actor(const std::string &id);
};

/// Local prediction state of the most recent authoritative reconciliation.
struct ReconciliationDiagnostics {
    Recorded<std::int64_t> state_tick;
    Recorded<Vec3> predicted_position;      ///< Local position before the authority state was applied.
    Recorded<Vec3> authority_position;      ///< Position in the authority state.
    Recorded<Vec3> corrected_position;      ///< Local position after replaying pending commands.
    Recorded<Vec3> correction;              ///< corrected_position - predicted_position.
    Recorded<std::int64_t> replayed_ticks;
    Recorded<std::vector<Vec3>> replay_path; ///< Authority position, then the position after each replayed command.
};

/// Received and extrapolated state of one remote player.
struct PeerDiagnostics {
    Recorded<Vec3> received_position;
    Recorded<Vec3> received_velocity;
    Recorded<std::int64_t> received_tick;
    Recorded<Vec3> extrapolated_position;
    Recorded<double> prediction_seconds;    ///< Extrapolated time since the received state.
    Recorded<double> prediction_ticks;      ///< prediction_seconds in simulation periods.
    Recorded<std::vector<Vec3>> warp_path;  ///< Not computed by the current movement systems.
};

/// Diagnostics of every remote player known to a peer context, in received order.
struct PeerContextDiagnostics {
    std::vector<std::pair<std::string, PeerDiagnostics>> peers;

    /// Returns the entry for `id`, creating it on first use.
    PeerDiagnostics &peer(const std::string &id);
};

/// original_run_target() that also records run_speed and run_speed_axis into
/// `diagnostics` when it is non-null. The returned target is identical.
RunTarget original_run_target_recorded(double move_x, double move_y, double yaw,
                                       const MovementParameters &parameters,
                                       ActorMotionDiagnostics *diagnostics);

/// prepare_motion() that also records its intermediate forces into
/// `diagnostics` when it is non-null. The returned motion is identical to
/// prepare_motion() without diagnostics.
PreparedMotion prepare_motion_recorded(const MovementState &state, Vec3 intent,
                                       bool jump, double seconds, bool rooted,
                                       bool static_grounded,
                                       const MovementParameters &parameters,
                                       ActorMotionDiagnostics *diagnostics);

} // namespace native_core
