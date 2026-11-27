#include "core_adapters.hpp"
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <cmath>
#include <exception>

namespace godot {
static bool valid_clock(int64_t clock) { return clock >= 0 && clock < 3; }
static native_core::Vec3 native(const Vector3 &v) { return {v.x, v.y, v.z}; }
static Vector3 vector(native_core::Vec3 v) { return Vector3(v.x, v.y, v.z); }
void OVTimingScheduler::_bind_methods() {
    ClassDB::bind_method(D_METHOD("advance", "elapsed_us"), &OVTimingScheduler::advance);
    ClassDB::bind_method(D_METHOD("pending", "clock"), &OVTimingScheduler::pending);
    ClassDB::bind_method(D_METHOD("drain", "clock", "maximum"), &OVTimingScheduler::drain);
    ClassDB::bind_method(D_METHOD("next_deadline_us", "clock"), &OVTimingScheduler::next_deadline_us);
    ClassDB::bind_method(D_METHOD("elapsed_us"), &OVTimingScheduler::elapsed_us);
}
bool OVTimingScheduler::advance(int64_t us) {
    try { scheduler.advance(us); return true; } catch (const std::exception &) { return false; }
}
int64_t OVTimingScheduler::pending(int64_t clock) const {
    return valid_clock(clock) ? static_cast<int64_t>(scheduler.pending(static_cast<native_core::TimingScheduler::Clock>(clock))) : -1;
}
int64_t OVTimingScheduler::drain(int64_t clock, int64_t maximum) {
    return valid_clock(clock) && maximum >= 0 ? static_cast<int64_t>(scheduler.drain(static_cast<native_core::TimingScheduler::Clock>(clock), maximum)) : -1;
}
int64_t OVTimingScheduler::next_deadline_us(int64_t clock) const {
    return valid_clock(clock) ? scheduler.next_deadline_us(static_cast<native_core::TimingScheduler::Clock>(clock)) : -1;
}
int64_t OVTimingScheduler::elapsed_us() const { return scheduler.elapsed_us(); }
void OVSequentialMotion::_bind_methods() {
    ClassDB::bind_method(D_METHOD("prepare", "state", "intent", "jump", "seconds", "rooted", "static_grounded"), &OVSequentialMotion::prepare);
    ClassDB::bind_method(D_METHOD("sweep", "first", "first_motion", "second", "second_motion"), &OVSequentialMotion::sweep);
}
Dictionary OVSequentialMotion::prepare(const Dictionary &state, const Vector3 &intent, bool jump,
                                      double seconds, bool rooted, bool static_grounded) const {
    Dictionary result;
    result["ok"] = false;
    if (!std::isfinite(seconds) || seconds <= 0 || !intent.is_finite() ||
        !state.has("velocity") || state["velocity"].get_type() != Variant::VECTOR3 ||
        !state.has("vertical_velocity") ||
        (state["vertical_velocity"].get_type() != Variant::FLOAT && state["vertical_velocity"].get_type() != Variant::INT)) {
        result["error"] = "movement_state_invalid"; return result;
    }
    Vector3 velocity = state["velocity"];
    double vertical = state["vertical_velocity"];
    if (!velocity.is_finite() || !std::isfinite(vertical)) {
        result["error"] = "movement_state_invalid"; return result;
    }
    native_core::MovementState input;
    input.velocity = native(velocity); input.vertical_velocity = vertical;
    input.jump = {int(int64_t(state.get("jump_delay", 0))), int(int64_t(state.get("jump_since_contact", int64_t(native_core::kJumpInitialSinceContact)))),
                  int(int64_t(state.get("jump_presses", 0))), int(int64_t(state.get("jump_contact_timer", 0)))};
    const auto motion = native_core::prepare_motion(input, native(intent), jump, seconds, rooted, static_grounded);
    result["ok"] = true; result["velocity"] = vector(motion.velocity); result["launched"] = motion.launched;
    result["jump_delay"] = motion.jump.delay; result["jump_since_contact"] = motion.jump.since_contact;
    result["jump_presses"] = motion.jump.presses; result["jump_contact_timer"] = motion.jump.contact_timer;
    return result;
}
Dictionary OVSequentialMotion::sweep(const Vector3 &first, const Vector3 &first_motion,
                                    const Vector3 &second, const Vector3 &second_motion) const {
    Dictionary result;
    if (!first.is_finite() || !first_motion.is_finite() || !second.is_finite() || !second_motion.is_finite()) {
        result["ok"] = false; result["error"] = "contact_vector_invalid"; return result;
    }
    const auto hit = native_core::sweep_relative(native(first), native(first_motion), native(second), native(second_motion));
    Array normals; for (auto normal : hit.normals) normals.push_back(vector(normal));
    result["ok"] = true; result["hit"] = hit.hit; result["initial_overlap"] = hit.initial_overlap;
    result["fraction"] = hit.fraction; result["normals"] = normals; return result;
}
}
