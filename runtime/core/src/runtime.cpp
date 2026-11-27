#include "native_core/runtime.hpp"
#include "native_core/motion_diagnostics.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>
#include <unordered_map>

namespace native_core {

double &Vec3::operator[](std::size_t axis) {
    if (axis == 0) return x;
    if (axis == 1) return y;
    if (axis == 2) return z;
    throw std::out_of_range("Vec3 axis");
}
double Vec3::operator[](std::size_t axis) const {
    if (axis == 0) return x;
    if (axis == 1) return y;
    if (axis == 2) return z;
    throw std::out_of_range("Vec3 axis");
}
Vec3 &Vec3::operator+=(Vec3 rhs) { x += rhs.x; y += rhs.y; z += rhs.z; return *this; }
Vec3 &Vec3::operator-=(Vec3 rhs) { x -= rhs.x; y -= rhs.y; z -= rhs.z; return *this; }
Vec3 operator+(Vec3 lhs, Vec3 rhs) { return lhs += rhs; }
Vec3 operator-(Vec3 lhs, Vec3 rhs) { return lhs -= rhs; }
Vec3 operator*(Vec3 value, double scalar) { return {value.x * scalar, value.y * scalar, value.z * scalar}; }
Vec3 operator/(Vec3 value, double scalar) { return {value.x / scalar, value.y / scalar, value.z / scalar}; }
bool operator==(Vec3 lhs, Vec3 rhs) { return lhs.x == rhs.x && lhs.y == rhs.y && lhs.z == rhs.z; }
double dot(Vec3 lhs, Vec3 rhs) { return lhs.x * rhs.x + lhs.y * rhs.y + lhs.z * rhs.z; }
double length(Vec3 value) { return std::sqrt(dot(value, value)); }
Vec3 limit_length(Vec3 value, double maximum) {
    const double magnitude = length(value);
    return magnitude > maximum && magnitude > 0.0 ? value * (maximum / magnitude) : value;
}
Vec3 slide(Vec3 value, Vec3 unit_normal) {
    const double into = dot(value, unit_normal);
    return into < 0.0 ? value - unit_normal * into : value;
}

void TimingScheduler::advance(std::int64_t elapsed_us) {
    if (elapsed_us < 0) throw std::invalid_argument("elapsed time must be nonnegative");
    if (elapsed_us > std::numeric_limits<std::int64_t>::max() - elapsed_us_)
        throw std::overflow_error("elapsed clock overflow");
    elapsed_us_ += elapsed_us;
}
std::uint64_t TimingScheduler::pending(Clock clock) const {
    const auto index = static_cast<std::size_t>(clock);
    if (index >= periods.size()) throw std::out_of_range("clock");
    const auto due = static_cast<std::uint64_t>(elapsed_us_ / periods[index]);
    return due - issued_[index];
}
std::uint64_t TimingScheduler::drain(Clock clock, std::uint64_t maximum) {
    const auto index = static_cast<std::size_t>(clock);
    const auto count = std::min(pending(clock), maximum);
    issued_[index] += count;
    return count;
}
std::int64_t TimingScheduler::next_deadline_us(Clock clock) const {
    const auto index = static_cast<std::size_t>(clock);
    if (index >= periods.size()) throw std::out_of_range("clock");
    return static_cast<std::int64_t>(issued_[index] + 1) * periods[index];
}

const char *run_speed_axis_name(RunSpeedAxis axis) {
    switch (axis) {
    case RunSpeedAxis::Forward: return "forward";
    case RunSpeedAxis::Backward: return "backward";
    case RunSpeedAxis::Side: return "side";
    case RunSpeedAxis::None: break;
    }
    return "none";
}

RunTarget original_run_target(double move_x, double move_y, double yaw,
                              const MovementParameters &p) {
    return original_run_target_recorded(move_x, move_y, yaw, p, nullptr);
}

RunTarget original_run_target_recorded(double move_x, double move_y, double yaw,
                                       const MovementParameters &p,
                                       ActorMotionDiagnostics *diagnostics) {
    RunTarget target;
    double recorded_x = 0.0, recorded_y = 0.0, recorded_along = 0.0, recorded_side = 0.0, recorded_magnitude = 0.0;
    if (std::isfinite(move_x) && std::isfinite(move_y) && std::isfinite(yaw)) {
        const double x = std::clamp(move_x, -1.0, 1.0);
        const double y = std::clamp(move_y, -1.0, 1.0);
        const double magnitude = std::hypot(x, y);
        const double along = y > 0.0 ? p.max_forward_speed * y : p.max_backward_speed * std::abs(y);
        const double side = p.max_side_speed * std::abs(x);
        recorded_x = x; recorded_y = y; recorded_along = along; recorded_side = side; recorded_magnitude = magnitude;
        if (magnitude > 0.0 && std::max(along, side) > 0.0) {
            // Side is kept unless strictly below the forward/backward value (0x4944be).
            target.axis = side >= along ? RunSpeedAxis::Side : (y > 0.0 ? RunSpeedAxis::Forward : RunSpeedAxis::Backward);
            target.speed = std::max(along, side);
            const double local_x = x * target.speed / magnitude;
            const double local_z = -y * target.speed / magnitude;
            const double c = std::cos(yaw);
            const double s = std::sin(yaw);
            target.velocity = {local_x * c + local_z * s, 0.0, local_z * c - local_x * s};
        }
    }
    if (diagnostics) {
        diagnostics->run_move.record({recorded_x, recorded_y, 0.0});
        diagnostics->run_forward_speed.record(recorded_along);
        diagnostics->run_side_speed.record(recorded_side);
        diagnostics->run_direction.record(recorded_magnitude > 0.0
            ? Vec3{recorded_x / recorded_magnitude, recorded_y / recorded_magnitude, 0.0} : Vec3{});
        diagnostics->run_speed.record(target.speed);
        diagnostics->run_speed_axis.record(run_speed_axis_name(target.axis));
    }
    return target;
}

NoclipStep noclip_step(Vec3 position, double move_x, double move_y, double yaw,
                       int fly, double fly_speed, double seconds) {
    NoclipStep step;
    if (!std::isfinite(position.x) || !std::isfinite(position.y) || !std::isfinite(position.z) ||
            !std::isfinite(move_x) || !std::isfinite(move_y) || !std::isfinite(yaw) ||
            fly < -1 || fly > 1 || !std::isfinite(fly_speed) || fly_speed < 0.0 ||
            !std::isfinite(seconds) || seconds < 0.0) return step;
    const double x = std::clamp(move_x, -1.0, 1.0);
    const double y = std::clamp(move_y, -1.0, 1.0);
    const double planar_squared = x * x + y * y;
    if (planar_squared > 1e-6) {
        const double magnitude = std::sqrt(planar_squared);
        const double local_x = x * fly_speed / magnitude;
        const double local_z = -y * fly_speed / magnitude;
        const double c = std::cos(yaw);
        const double s = std::sin(yaw);
        step.velocity.x = local_x * c + local_z * s;
        step.velocity.z = local_z * c - local_x * s;
    }
    step.velocity.y = fly * fly_speed;
    step.position = position + step.velocity * seconds;
    step.ok = true;
    return step;
}

JumpStep step_jump(const JumpState &state, bool held, bool run_surface, bool jump_surface,
                   const MovementParameters &p, bool above_max_speed) {
    JumpStep step{state, false, false};
    JumpState &j = step.state;
    const int n = std::max(1, p.jump_count);
    if (run_surface) {
        j.contact_timer = 0;                                   // 0x4946ea
    } else {
        j.contact_timer += 1;                                  // 0x494b5a
        if (!held && j.presses == 0) j.presses = 1;            // 0x494b77..0x494b82: the constant 1
    }
    step.mid_air = j.presses > 0 && j.contact_timer != 0;      // 0x4955fe, then 0x49560a
    const bool ground_jump = j.delay == 0 && j.since_contact < p.jump_skip_contacts_max;  // 0x48a12f
    const bool multi_jump = j.presses != 0 && j.presses % 2 == 0 &&
                            j.since_contact - p.jump_skip_contacts_max >= j.delay &&
                            j.presses < 2 * n;                 // 0x48a147..0x48a172
    if (held && (ground_jump || multi_jump)) {             // 0x494bbf, 0x494be2 (canJump 0x48a0f0)
        if (above_max_speed) {                                 // 0x494bef..0x494c0a -> 0x495b47: refused,
            step.mid_air = false;                              // the counter block 0x495ae2..0x495b45 is skipped
            return step;
        }
        j.delay = p.jump_delay_ticks;                          // 0x4959a5..0x4959cb
        j.presses += 1;
        j.since_contact = p.jump_skip_contacts_max;
        step.launched = true;
    } else if (jump_surface) {
        if (j.delay > 0) j.delay -= 1;                         // 0x495ae6..0x495b05
        j.since_contact = 0;
        j.presses = 0;
    } else {
        j.since_contact += 1;                                  // 0x495b28
        if (!held && j.presses % 2 == 1) j.presses += 1;       // 0x495b2e..0x495b3f
    }
    return step;
}

PreparedMotion prepare_motion(const MovementState &state, Vec3 intent,
                              bool jump, double seconds, bool rooted,
                              bool static_grounded,
                              const MovementParameters &p) {
    return prepare_motion_recorded(state, intent, jump, seconds, rooted, static_grounded, p, nullptr);
}

PreparedMotion prepare_motion_recorded(const MovementState &state, Vec3 intent,
                                       bool jump, double seconds, bool rooted,
                                       bool static_grounded,
                                       const MovementParameters &p,
                                       ActorMotionDiagnostics *diagnostics) {
    Vec3 planar{state.velocity.x, 0.0, state.velocity.z};
    Vec3 acceleration{intent.x - planar.x, 0.0, intent.z - planar.z};
    const double demand = length(acceleration);
    double acceleration_limit = p.run_acceleration() * seconds;
    if (!rooted) {
        acceleration = acceleration * p.air_control;
        acceleration_limit *= p.air_acceleration_scale;
    }
    const Vec3 applied = limit_length(acceleration, acceleration_limit);
    planar += applied;
    if (diagnostics) {
        diagnostics->input_intent.record(intent);
        diagnostics->run_demand.record(demand);
        diagnostics->run_clamped.record(length(acceleration) > acceleration_limit);
        diagnostics->rooted.record(rooted);
        diagnostics->acceleration_limit.record(acceleration_limit);
        diagnostics->run_acceleration_limit.record(acceleration_limit / seconds);
        diagnostics->run_acceleration.record(applied / seconds);
        diagnostics->air_control.record(rooted ? Vec3{} : applied / seconds);
    }

    double vy = state.vertical_velocity;
    const bool above_max_speed = vy > p.max_jump_speed;        // tested only after canJump: 0x494bef..0x494c0a
    const JumpStep jump_step = step_jump(state.jump, jump, rooted, rooted, p, above_max_speed);
    const bool launched = jump_step.launched;
    const bool mid_air = launched && jump_step.mid_air;
    const double impulse = p.jump_impulse();
    const Vec3 normal = (launched && !mid_air) ? state.jump_normal : Vec3{0.0, 1.0, 0.0};
    if (launched && !mid_air) {
        // The horizontal jump part joins the velocity before drag (0x495bc5..0x495bef).
        const double length_intent = std::sqrt(intent.x * intent.x + intent.z * intent.z);
        if (length_intent > 0.0) {
            const double dot = (intent.x * normal.x + intent.z * normal.z) / length_intent;
            if (dot > 0.0) {
                planar.x += intent.x / length_intent * dot * impulse;
                planar.z += intent.z / length_intent * dot * impulse;
            }
        }
    }

    const double horizontal_speed = length(planar);
    const Vec3 before_drag = planar;
    if (horizontal_speed > p.resist_speed) {                   // 0x495c11..0x495cad
        const double capped = std::min(horizontal_speed, p.max_resist_speed);
        planar = planar * ((capped - p.resist_factor * seconds * (capped - p.resist_speed)) / horizontal_speed);
    }
    if (diagnostics) diagnostics->planar_drag.record((planar - before_drag) / seconds);

    double gravity_change = 0.0;
    if (launched) {
        double base = vy;
        if (mid_air) base = std::max(base, 0.0);
        const double before_gravity = base;
        base = std::max(base - p.gravity * seconds, -p.max_fall_speed);
        gravity_change = base - before_gravity;
        vy = base + normal.y * impulse * p.jump_speed_scale(state.vertical_velocity) * p.jump_vertical_factor();
    } else if (static_grounded) {
        vy = 0.0;
    } else {
        const double before_gravity = vy;
        vy = std::max(vy - p.gravity * seconds, -p.max_fall_speed);
        gravity_change = vy - before_gravity;
    }
    const double before_resist = vy;
    if (vy > p.resist_speed) {                                 // 0x495cb7..0x495d07
        vy = std::min(vy, p.max_resist_speed);
        vy -= p.resist_factor * seconds * (vy - p.resist_speed);
    }
    const Vec3 velocity{planar.x, vy, planar.z};
    if (diagnostics) {
        diagnostics->gravity.record(gravity_change / seconds);
        diagnostics->vertical_drag.record((vy - before_resist) / seconds);
        diagnostics->jump_launched.record(launched);
        diagnostics->jump_delay.record(jump_step.state.delay);
        diagnostics->edge_grace.record(jump_step.state.since_contact);
        diagnostics->prepared_velocity.record(velocity);
    }
    return {velocity, launched, jump_step.state};
}

QueryResult resolve_static_motion(Vec3 origin, Vec3 displacement,
                                  bool grounded, const StaticQuery &query) {
    QueryResult direct = query(origin, displacement, grounded);
    if (direct.ok || (direct.error != "static_object_collision" && direct.error != "terrain_step_exceeded"))
        return direct;
    Vec3 position = origin;
    bool on_ground = grounded;
    for (std::size_t axis : {1U, 0U, 2U}) {
        Vec3 component{};
        component[axis] = displacement[axis];
        QueryResult part = query(position, component, on_ground);
        if (part.ok) {
            position = part.position;
            on_ground = part.grounded;
        } else if (part.error != "static_object_collision" && part.error != "terrain_step_exceeded") {
            return part;
        }
    }
    return {true, {}, position, on_ground};
}

double contact_tolerance(Vec3 first, Vec3 second) {
    const double extent = std::max({std::abs(first.x), std::abs(first.y), std::abs(first.z),
                                    std::abs(second.x), std::abs(second.y), std::abs(second.z)});
    return std::max(contact_epsilon, extent * 0.00000011920928955078125);
}

SweepHit sweep_relative_components(const std::array<double, 3> &offset,
                                   const std::array<double, 3> &motion,
                                   double tolerance) {
    bool initial_overlap = true;
    for (std::size_t axis = 0; axis < 3; ++axis)
        initial_overlap = initial_overlap && std::abs(offset[axis]) < player_size[axis] - tolerance;
    if (initial_overlap) return {false, true, 0.0, {}};

    double entry = -std::numeric_limits<double>::infinity();
    double exit = std::numeric_limits<double>::infinity();
    std::array<double, 3> near{};
    std::array<bool, 3> active{};
    for (std::size_t axis = 0; axis < 3; ++axis) {
        if (motion[axis] == 0.0) {
            if (std::abs(offset[axis]) >= player_size[axis]) return {false, false, 0.0, {}};
            continue;
        }
        double first = (-player_size[axis] - offset[axis]) / motion[axis];
        double last = (player_size[axis] - offset[axis]) / motion[axis];
        if (first > last) std::swap(first, last);
        near[axis] = first;
        active[axis] = true;
        entry = std::max(entry, first);
        exit = std::min(exit, last);
    }
    if (entry >= exit || exit <= 0.0) return {false, false, 0.0, {}};
    if (entry > 1.0) {
        for (std::size_t axis = 0; axis < 3; ++axis)
            if (active[axis] && (near[axis] - 1.0) * std::abs(motion[axis]) > tolerance)
                return {false, false, 0.0, {}};
    }
    std::vector<Vec3> normals;
    for (std::size_t axis = 0; axis < 3; ++axis) {
        if (!active[axis] || std::abs((entry - near[axis]) * motion[axis]) > tolerance) continue;
        if (entry < 0.0 && std::abs(near[axis] * motion[axis]) > tolerance) continue;
        Vec3 normal{};
        normal[axis] = motion[axis] > 0.0 ? -1.0 : 1.0;
        normals.push_back(normal);
    }
    if (normals.empty()) return {false, false, 0.0, {}};
    return {true, false, std::clamp(entry, 0.0, 1.0), std::move(normals)};
}
SweepHit sweep_relative(Vec3 first, Vec3 first_motion, Vec3 second,
                        Vec3 second_motion, double tolerance) {
    tolerance = std::max(tolerance, contact_tolerance(first, second));
    return sweep_relative_components({first.x - second.x, first.y - second.y, first.z - second.z},
                                     {first_motion.x - second_motion.x,
                                      first_motion.y - second_motion.y,
                                      first_motion.z - second_motion.z}, tolerance);
}

std::vector<ActorRequest> clip_contact_motion(
    const std::vector<ActorRequest> &requests, const std::vector<ContactEdge> &contacts) {
    std::unordered_map<std::string, Vec3> low, high;
    for (const auto &request : requests) {
        low[request.id] = {std::min(request.motion.x, 0.0), std::min(request.motion.y, 0.0), std::min(request.motion.z, 0.0)};
        high[request.id] = {std::max(request.motion.x, 0.0), std::max(request.motion.y, 0.0), std::max(request.motion.z, 0.0)};
    }
    for (std::size_t pass = 0; pass + 1 < requests.size(); ++pass) {
        auto next_low = low;
        auto next_high = high;
        for (const auto &edge : contacts) {
            auto &upper = next_high.at(edge.negative);
            auto &lower = next_low.at(edge.positive);
            upper[edge.axis] = std::min(upper[edge.axis], high.at(edge.positive)[edge.axis]);
            lower[edge.axis] = std::max(lower[edge.axis], low.at(edge.negative)[edge.axis]);
        }
        low.swap(next_low);
        high.swap(next_high);
    }
    std::vector<ActorRequest> result;
    result.reserve(requests.size());
    for (const auto &request : requests) {
        Vec3 motion = request.motion;
        for (std::size_t axis = 0; axis < 3; ++axis)
            motion[axis] = std::clamp(motion[axis], low.at(request.id)[axis], high.at(request.id)[axis]);
        result.push_back({request.id, motion});
    }
    return result;
}

std::string select_support(Vec3 position, const std::vector<SupportCandidate> &candidates,
                           const std::string &prior) {
    std::string selected;
    for (const auto &candidate : candidates) {
        const Vec3 feet = candidate.feet;
        if (std::abs(position.y - feet.y - player_size.y) > 0.001 ||
            std::abs(position.x - feet.x) >= player_size.x ||
            std::abs(position.z - feet.z) >= player_size.z) continue;
        if (candidate.id == prior) return candidate.id;
        if (selected.empty() || candidate.id < selected) selected = candidate.id;
    }
    return selected;
}

namespace {
struct BoxHit { bool hit{}; double fraction{}; Vec3 normal{}; };
BoxHit sweep_box(Vec3 origin, Vec3 motion, Vec3 lower, Vec3 upper) {
    double entry = -std::numeric_limits<double>::infinity();
    double exit = std::numeric_limits<double>::infinity();
    Vec3 normal{};
    for (std::size_t axis = 0; axis < 3; ++axis) {
        if (std::abs(motion[axis]) < contact_epsilon) {
            if (origin[axis] <= lower[axis] + contact_epsilon || origin[axis] >= upper[axis] - contact_epsilon)
                return {};
            continue;
        }
        double near = (lower[axis] - origin[axis]) / motion[axis];
        double far = (upper[axis] - origin[axis]) / motion[axis];
        if (near > far) std::swap(near, far);
        if (near > entry) {
            entry = near;
            normal = {};
            normal[axis] = motion[axis] > 0.0 ? -1.0 : 1.0;
        }
        exit = std::min(exit, far);
        if (entry > exit) return {};
    }
    if (entry < -contact_epsilon || entry >= 1.0 || exit < 0.0) return {};
    return {true, std::max(0.0, entry), normal};
}
}

BoxMoveResult move_player_box(Vec3 origin, Vec3 displacement,
                              const std::vector<Vec3> &other_feet) {
    Vec3 position = origin;
    Vec3 remaining = displacement;
    bool grounded = false, ceiling = false;
    for (int plane = 0; plane < 4; ++plane) {
        double fraction = 1.0;
        Vec3 normal{};
        for (Vec3 feet : other_feet) {
            Vec3 lower = feet - player_size;
            lower.y = feet.y - player_size.y;
            const Vec3 upper = feet + player_size;
            const BoxHit hit = sweep_box(position, remaining, lower, upper);
            if (hit.hit && hit.fraction < fraction) { fraction = hit.fraction; normal = hit.normal; }
        }
        position += remaining * fraction;
        if (normal == Vec3{}) break;
        grounded = grounded || normal.y > 0.7;
        ceiling = ceiling || normal.y < -0.7;
        position += normal * contact_epsilon;
        remaining = slide(remaining * (1.0 - fraction), normal);
    }
    return {position, grounded, ceiling};
}

std::vector<ActorStepResult> advance_sequential(
    std::vector<ActorStep> &actors, double seconds, const SequentialStep &step) {
    if (!(seconds > 0.0) || !std::isfinite(seconds)) throw std::invalid_argument("seconds must be finite and positive");
    if (!step) throw std::invalid_argument("sequential step callback is required");
    std::vector<ActorStepResult> results;
    results.reserve(actors.size());
    for (std::size_t index = 0; index < actors.size(); ++index) {
        const ActorStepResult result = step(actors[index], actors, seconds);
        results.push_back(result);
        if (result.ok) actors[index].state = result.state;
    }
    return results;
}

} // namespace native_core
