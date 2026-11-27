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

/**
 * @brief Jump counters of one actor, carried from tick to tick.
 *
 * The 2015 client keeps these on the Player and updates them once per 32 ms
 * tick in Player::updateMove; step_jump() is that update. All counts are
 * ticks of 32 ms except presses, which counts presses and releases.
 *
 * Mapping to the original's Player fields: delay = jump delay (+0x90c), since_contact = contact
 * timer (+0x92c), presses = jump count (+0x914), contact_timer = ticks free of a run surface
 * (+0x910).
 * The original keeps plain ints; on the wire delay is 7 bits, count 4 bits and the contact
 * timer is clamped to 15 in 4 bits (writePacketData 0x48f1c0, readPacketData 0x48f4ac);
 * this struct does not clamp.
 */
/// since_contact of a new actor: the Player constructor starts the contact timer at 15
/// (0x48c988..0x48cb21, store at 0x48c994), which is above the canJump limit
/// (jump_skip_contacts_max, default 8), so a new actor has no edge grace and cannot jump in
/// mid-air. The first jump-surface contact tick sets it to 0.
inline constexpr int kJumpInitialSinceContact = 15;

struct JumpState {
    /// Ticks before a ground jump is allowed again (mJumpDelay). Set to
    /// jump_delay_ticks on a jump (0x4959a5..0x4959cb) and every tick in water
    /// (0x494e22); counts down by one per jump-surface contact tick (0x495ae6).
    int delay{};
    /// Airborne ticks since the last jump-surface contact (the original's contact
    /// timer, Player +0x92c). Starts at kJumpInitialSinceContact (a new actor). Set to
    /// jump_skip_contacts_max on a jump (0x4959cb), 0 on contact (0x495b05),
    /// +1 per airborne tick (0x495b28).
    int since_contact{kJumpInitialSinceContact};
    /// Multi-jump press/release count of the current airborne run: odd while
    /// the key is held after a jump, even after its release (0x495b2e..0x495b3f);
    /// 0 on jump-surface contact.
    int presses{};
    /// 0 on a run surface (0x4946ea); += 1 per airborne tick (0x494b5a).
    int contact_timer{};
    bool operator==(const JumpState &) const = default;
};

struct MovementState {
    Vec3 position{};          ///< Feet-anchored world position, metres.
    Vec3 velocity{};          ///< Measured displacement velocity, metres/second.
    double vertical_velocity{};
    bool grounded{};
    bool static_grounded{};
    bool player_grounded{};
    bool ceiling{};
    JumpState jump{};         ///< Jump counters; prepare_motion() returns the next ones.
    /// Unit normal of the jump surface under the actor, Godot axes (y up). Used by a
    /// ground jump only (the mid-air branch forces up). Default up; a caller with a
    /// ground probe that reports a normal passes it here.
    Vec3 jump_normal{0.0, 1.0, 0.0};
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
    /// Jump impulse numerator, PlayerData jumpForce (constructor 0x48c40f..0x48c447; ovNow
    /// datablocks.cs:766-772 sends 85). The impulse is jump_force * jump_force_mod / mass
    /// (0x4954dc..0x4954f7): 85 / 9 = 9.444.. m/s, the value jump_velocity had.
    double jump_force{85.0};
    /// minJumpSpeed (same constructor block, 500) and maxJumpSpeed (1000), m/s of vertical
    /// velocity. A jump that canJump allows is refused above max (0x494bef..0x494c0a); the speed scale is 1 up to
    /// min and falls linearly to 0 at max (0x494c10..0x494c27).
    double min_jump_speed{500.0};
    double max_jump_speed{1000.0};
    /// jumpForceMod of the active power-ups (largest positive, else 1; 0x493f3e..0x493f4b).
    double jump_force_mod{1.0};
    /// Object scale z (default 1); the vertical factor is 0.25 * scale_z + 0.75 (0x4954b6..0x4954d8).
    double scale_z{1.0};
    double max_fall_speed{1.0e300};
    double resist_speed{38.0};
    double max_resist_speed{80.0};
    double resist_factor{1.0};
    /// jumpDelay in ticks of 32 ms: PlayerData field +0x2cc, registered in
    /// PlayerData::initPersistFields (0x4875a2), constructor default 10
    /// (0x48c329); ovNow datablocks.cs:772 sets 10.
    int jump_delay_ticks{10};
    /// Airborne ticks after leaving a jump surface during which a ground jump
    /// is still allowed, in ticks of 32 ms: the canJump limit 8 (0x48a139),
    /// also stored into since_contact on a jump (0x4959cb).
    int jump_skip_contacts_max{8};
    /// Jumps allowed per airborne run (N), from power-ups; values below 1 act
    /// as 1, which allows only the ground jump.
    int jump_count{1};

    /// Jump impulse in m/s: jump_force * jump_force_mod / mass (0x4954dc..0x4954f7).
    double jump_impulse() const { return jump_force * jump_force_mod / mass; }
    /// Vertical factor 0.25 * scale_z + 0.75 (0x4954b6..0x4954d8).
    double jump_vertical_factor() const { return 0.25 * scale_z + 0.75; }
    /// Speed scale of a jump at vertical velocity `vy` (0x494c10..0x494c27): 1 when vy <= min_jump_speed,
    /// else 1 - (vy - min) / (max - min).
    double jump_speed_scale(double vy) const {
        return vy <= min_jump_speed ? 1.0 : 1.0 - (vy - min_jump_speed) / (max_jump_speed - min_jump_speed);
    }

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
    JumpState jump{};  ///< Jump counters after this tick; the caller stores them in the next state.
};

/// Result of one step_jump() tick.
struct JumpStep {
    JumpState state{};  ///< Counters after the tick.
    bool launched{};    ///< The jump rule allowed a jump this tick.
    /// Meaningful when launched: the jump takes the mid-air branch, that is presses > 0 before the
    /// jump adds 1 and contact_timer != 0 (0x4955fe, 0x49560a). Otherwise it takes the ground branch.
    bool mid_air{};
};

/**
 * @brief The 2015 client's per-tick jump rule (Player::updateMove), with
 * N = max(1, jump_count):
 *
 * 1. Contact is given: `run_surface` and `jump_surface` (0x4945c2).
 * 2. On a run surface contact_timer = 0 (0x4946ea); otherwise contact_timer
 *    += 1 (0x494b5a) and, when the key is not held and presses == 0,
 *    presses = 1 (0x494b82, the constant 1); the release bump of step 6 then
 *    makes it 2 in the same tick.
 * 3. With the key held, canJump(N) passes when delay == 0 and since_contact
 *    < jump_skip_contacts_max (0x48a12f), or for a multi-jump when presses is
 *    non-zero and even, since_contact - jump_skip_contacts_max >= delay and
 *    presses < 2N (0x48a147..0x48a172).
 * 4. When the key is held and canJump passes but `above_max_speed` is set (vertical velocity
 *    above maxJumpSpeed, 0x494bef..0x494c0a), the jump is refused and the tick ends: steps 5
 *    to 7 are skipped (0x494c0a -> 0x495b47). The speed is tested only after the key
 *    (0x494bbf) and canJump (0x494be2); when either fails, step 6 or 7 runs whatever the
 *    speed (0x495ae2).
 * 5. A jump sets delay = jump_delay_ticks, presses += 1 and since_contact =
 *    jump_skip_contacts_max, with no other counter update that tick
 *    (0x4959a5..0x4959cb, 0x495ad9).
 * 6. Otherwise on a jump surface delay counts down to 0, since_contact = 0 and
 *    presses = 0 (0x495ae6..0x495b05).
 * 7. Otherwise (airborne) since_contact += 1 (0x495b28) and, when the key is
 *    not held and presses is odd, presses += 1 (0x495b2e..0x495b3f).
 *
 * `held` is the jump key's state this tick. The water,
 * mount and energy branches of the original are not modelled: the core has no such state.
 * Cost: O(1) per actor per tick.
 */
JumpStep step_jump(const JumpState &state, bool held, bool run_surface, bool jump_surface,
                   const MovementParameters &parameters = {}, bool above_max_speed = false);

/// Prepares planar acceleration, air control, drag, jump, gravity and vertical
/// resistance using world_movement_step.gd constants; output is an immutable
/// requested velocity until the caller accepts a static/player movement step.
/// `intent` is the world planar target velocity; for the original ground run
/// it is original_run_target().velocity. When rooted, the planar change per
/// call is limited to run_acceleration() * seconds. The jump launches when
/// step_jump(state.jump, jump, rooted, rooted, parameters) allows it; a rooted
/// contact counts as both the run and the jump surface. Cost: O(1).
///
/// A launch ADDS the jump increment to the tick's gravity term and applies the sum once
/// (0x494566..0x494591, 0x495bc5..0x495bef); static ground has no special case. The horizontal
/// jump part joins the planar velocity before horizontal drag, then vertical drag follows
/// (0x495bc5..0x495bef, 0x495c11..0x495cad, 0x495cb7..0x495d07). A jump is refused when the key is
/// held, canJump passes and state.vertical_velocity > max_jump_speed (0x494bef..0x494c0a); step_jump()
/// then skips its counter block. A held key that canJump refuses runs the block at any speed. Ground branch (JumpStep::mid_air false): vertical increment = jump_normal.y * impulse *
/// speed_scale * vertical_factor (0x4954b6..0x4954f7), and moveDir * dot(moveDir, normal) * impulse is
/// added to the planar velocity only when the dot is positive (0x495953..0x495977), where moveDir is
/// the unit direction of `intent`; the downward vertical velocity is kept. Mid-air branch
/// (JumpStep::mid_air): normal forced up, vertical velocity below 0 raised to 0 first, then gravity
/// and the same vertical product are added. KNOWN GAP: the original's mid-air horizontal re-aim along
/// the input (0x4956be..0x4958c9) is not researched; horizontal velocity is left as run acceleration
/// made it. Energy drain and power-up consumption are not modelled.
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
