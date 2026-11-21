#pragma once

#include "protocol_constants.hpp"

#include <array>
#include <cstdint>
#include <functional>
#include <optional>
#include <string>
#include <vector>

namespace native_core {

// Source map: movement preparation and the contact API mirror
// the client's session/prediction/world_movement_step.gd
// and session/prediction/player_contacts.gd; static component retry mirrors
// tests/reference/motion/static_motion.gd.
// The client GDScript has simultaneous_contacts.gd (tests/reference/motion) and float32 ULP-aware
// tolerances, but the backend's authority/player_contacts.gd
// has only the older per-mover box sweep. The authoritative server also advances
// actors in sorted session order and commits each before the next actor. Keep
// this adapter sequential; do not reinterpret the newer group solver as server
// authority without a maintainer decision. The authored Godot server uses 60 Hz
// simulation and 13 Hz output; the 32ms/78ms periods below are provisional
// consolidation targets, not verified source behavior.

struct Vec3 {
    double x{};
    double y{};
    double z{};

    double &operator[](std::size_t axis);
    double operator[](std::size_t axis) const;
    Vec3 &operator+=(Vec3 rhs);
    Vec3 &operator-=(Vec3 rhs);
};

Vec3 operator+(Vec3 lhs, Vec3 rhs);
Vec3 operator-(Vec3 lhs, Vec3 rhs);
Vec3 operator*(Vec3 value, double scalar);
Vec3 operator/(Vec3 value, double scalar);
bool operator==(Vec3 lhs, Vec3 rhs);
double dot(Vec3 lhs, Vec3 rhs);
double length(Vec3 value);
Vec3 limit_length(Vec3 value, double maximum);
Vec3 slide(Vec3 value, Vec3 unit_normal);

/// Independent absolute-deadline clocks. Advancing time never drops due work;
/// callers drain each queue in order and retain backlog when their budget ends.
class TimingScheduler {
public:
    enum class Clock : std::size_t { Simulation, ClientSend, ServerSend, Count };
    static constexpr std::int64_t simulation_period_us = 32000;
    static constexpr std::int64_t client_send_period_us = protocol::input_interval_us;
    static constexpr std::int64_t server_send_period_us = 78000;

    void advance(std::int64_t elapsed_us);
    std::uint64_t pending(Clock clock) const;
    std::uint64_t drain(Clock clock, std::uint64_t maximum);
    std::int64_t elapsed_us() const { return elapsed_us_; }
    std::int64_t next_deadline_us(Clock clock) const;

private:
    static constexpr std::array<std::int64_t, 3> periods{
        simulation_period_us, client_send_period_us, server_send_period_us};
    std::int64_t elapsed_us_{};
    std::array<std::uint64_t, 3> issued_{};
};

struct MovementState {
    Vec3 position{};          ///< Feet-anchored world position, metres.
    Vec3 velocity{};          ///< Measured displacement velocity, metres/second.
    double vertical_velocity{};
    bool grounded{};
    bool static_grounded{};
    bool player_grounded{};
    bool ceiling{};
};

/// Run values are the 2015 client PlayerData constructor defaults (0x48c2e0);
/// the server datablock sends mass (9) but none of the run fields.
struct MovementParameters {
    double run_force{360.0};          ///< runForce, datablock +0x264, literal 0x75c4e4.
    double mass{9.0};                 ///< mass, literal 0x7620d8.
    double max_forward_speed{6.0};    ///< maxForwardSpeed, +0x270, literal 0x75c4e0, m/s.
    double max_backward_speed{5.0};   ///< maxBackwardSpeed, +0x274, literal 0x756454, m/s.
    double max_side_speed{6.0};       ///< maxSideSpeed, +0x278, literal 0x75c4e0, m/s.
    double air_control{0.1};
    double air_acceleration_scale{0.3};
    double gravity{20.0};
    double jump_velocity{85.0 / 9.0};
    double max_fall_speed{1.0e300};
    double resist_speed{38.0};
    double max_resist_speed{80.0};
    double resist_factor{1.0};

    /// Ground run acceleration limit in m/s^2: runForce / mass, applied per
    /// tick as runForce / mass * TickSec (0x494a9b..0x494aa7).
    double run_acceleration() const { return run_force / mass; }
};

/// Per-direction cap that set a run target's speed.
enum class RunSpeedAxis { None, Forward, Backward, Side };

/// Lowercase name of `axis` ("none", "forward", "backward", "side").
const char *run_speed_axis_name(RunSpeedAxis axis);

/// Ground run target velocity of one raw move input.
struct RunTarget {
    Vec3 velocity{};                        ///< World planar target velocity (y = 0), m/s.
    double speed{};                         ///< Target speed, m/s.
    RunSpeedAxis axis{RunSpeedAxis::None};  ///< Cap that won the max-of-axes rule.
};

/// Original 2015 ground run target (Player::updateMove 0x49437d..0x494552,
/// flat-ground part of 0x494839..0x494a0f).
///
/// `move_x` is strafe (+right) and `move_y` is forward (+forward), the
/// original Move x/y; each is clamped to [-1, 1] and analog values are kept.
/// Speed is max(move_y > 0 ? forward * move_y : backward * |move_y|,
/// side * |move_x|), with the side cap winning a tie. The direction is the raw
/// (move_x, move_y) normalized on its own, so a full keyboard diagonal runs at
/// 6 m/s at 45 degrees and (0.5, 0.5) at 3 m/s. The local vector (x, 0, -y) is
/// rotated by `yaw` radians about +Y into world space, matching a Godot node
/// whose rotation.y is `yaw`. Zero or non-finite input yields a zero target.
RunTarget original_run_target(double move_x, double move_y, double yaw,
                              const MovementParameters &parameters = {});

/// One development free-flight (noclip) step. Not an original 2015 behaviour:
/// ovU records it as a development-only deviation, and only debug builds whose
/// authority enables it may run it.
struct NoclipStep {
    bool ok{};       ///< False for non-finite input, a fly value outside {-1, 0, 1} or a
                     ///< negative or non-finite speed or duration; nothing else is set.
    Vec3 position{}; ///< Position after `seconds` of flight, metres.
    Vec3 velocity{}; ///< Flight velocity, m/s.
};

/// Advances `position` by free flight that ignores collision and gravity.
///
/// `move_x`/`move_y` and `yaw` have the original_run_target() meaning; the
/// planar direction is the clamped (move_x, move_y) normalized, so any nonzero
/// move flies at `fly_speed` and a move with squared length at or below 1e-6
/// stays still. `fly` is -1 (down), 0 or 1 (up) and moves vertically at
/// `fly_speed`. Client prediction, replay and the authority call this one
/// function so a flying player is never corrected.
NoclipStep noclip_step(Vec3 position, double move_x, double move_y, double yaw,
                       int fly, double fly_speed, double seconds);

struct PreparedMotion {
    Vec3 velocity{};
    bool launched{};
};

/// Prepares planar acceleration, air control, drag, jump, gravity and vertical
/// resistance using world_movement_step.gd constants; output is an immutable
/// requested velocity until the caller accepts a static/player movement step.
/// `intent` is the world planar target velocity; for the original ground run
/// it is original_run_target().velocity. When rooted, the planar change per
/// call is limited to run_acceleration() * seconds.
PreparedMotion prepare_motion(const MovementState &state, Vec3 intent,
                              bool jump, double seconds, bool rooted,
                              bool static_grounded,
                              const MovementParameters &parameters = {});

struct QueryResult {
    bool ok{};
    std::string error;
    Vec3 position{};
    bool grounded{};
    /// Contact normal of the surface hit, when the query reports one.
    bool has_normal{};
    Vec3 normal{};
    /// Floor height under the swept footprint, when the query reports one.
    bool has_floor{};
    double floor_y{};
    std::string collider; ///< Collider identity, empty when unknown (diagnostics only).
};

/// Query receives origin, displacement, and grounded state. It must be
/// non-mutating: failed component fallback discards tentative slide positions.
using StaticQuery = std::function<QueryResult(Vec3, Vec3, bool)>;
QueryResult resolve_static_motion(Vec3 origin, Vec3 displacement,
                                  bool grounded, const StaticQuery &query);

inline constexpr Vec3 player_size{protocol::player_contact_size_x, protocol::player_contact_size_y,
                                  protocol::player_contact_size_z};
inline constexpr double contact_epsilon = protocol::player_contact_epsilon;
double contact_tolerance(Vec3 first, Vec3 second);

struct SweepHit {
    bool hit{};
    bool initial_overlap{};
    double fraction{};
    std::vector<Vec3> normals;
};
SweepHit sweep_relative_components(const std::array<double, 3> &offset,
                                   const std::array<double, 3> &motion,
                                   double tolerance);
SweepHit sweep_relative(Vec3 first, Vec3 first_motion, Vec3 second,
                        Vec3 second_motion, double tolerance = 0.0);

struct ContactEdge {
    std::string negative;
    std::string positive;
    std::size_t axis{};
    bool operator==(const ContactEdge &) const = default;
};

struct ActorRequest {
    std::string id;
    Vec3 motion;
};

/// Clips each component within the actor's own request; contacts do not push,
/// carry, or reverse actors. Edges are negative-to-positive on their axis.
std::vector<ActorRequest> clip_contact_motion(
    const std::vector<ActorRequest> &requests,
    const std::vector<ContactEdge> &contacts);

struct SupportCandidate { std::string id; Vec3 feet; };
std::string select_support(Vec3 position,
                           const std::vector<SupportCandidate> &candidates,
                           const std::string &prior = {});

struct BoxMoveResult { Vec3 position; bool grounded{}; bool ceiling{}; };
BoxMoveResult move_player_box(Vec3 origin, Vec3 displacement,
                              const std::vector<Vec3> &other_feet);

struct ActorStep {
    std::string id;
    MovementState state;
    Vec3 intent;
    bool jump{};
};
struct ActorStepResult { bool ok{}; std::string error; MovementState state; };
using SequentialStep = std::function<ActorStepResult(
    const ActorStep &, const std::vector<ActorStep> &, double)>;

/// Advances actors one at a time in the supplied order. Each accepted actor is
/// committed before the next callback, preserving observed authority order.
/// The operation receives the live ordered state and chooses source-specific
/// movement semantics; a rejected result leaves that actor unchanged.
std::vector<ActorStepResult> advance_sequential(
    std::vector<ActorStep> &actors, double seconds, const SequentialStep &step);

} // namespace native_core
