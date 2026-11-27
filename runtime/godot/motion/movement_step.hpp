#pragma once

#include <cmath>
#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/callable.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/vector2.hpp>
#include <godot_cpp/variant/vector3.hpp>
#include "motion_state.hpp"
#include <native_core/runtime.hpp>

namespace godot {

/** Single-actor view of the world solver, with capped peer trajectories.
 * Inputs remain caller-owned. A rejected query returns before any state commit.
 * Physics values use metres and seconds; peer_seconds cuts a trajectory rather
 * than reducing peer speed across the whole local command.
 */
class OVMovementStep : public RefCounted {
    GDCLASS(OVMovementStep, RefCounted)
    double gravity = 20.0;
    double jump_force = native_core::MovementParameters{}.jump_force;
    double max_fall_speed = INFINITY;
    bool record_diagnostics = false;
    void freeze_peers(int64_t count, Dictionary &commands, Dictionary &queries,
                      Dictionary &prepared);
    Dictionary advance_input(const Ref<OVMotionState> &state, const Dictionary &input,
                             Vector3 intent_velocity, bool jump, double seconds,
                             const Array &others, const Callable &query,
                             const Array &context, double peer_seconds);
protected:
    static void _bind_methods();
public:
    double get_gravity() const { return gravity; }
    void set_gravity(double value) { gravity = value; }
    /** jumpForce (default 85, PlayerData 0x48c40f); the impulse is jump_force / mass in m/s. */
    double get_jump_force() const { return jump_force; }
    /** Sets jumpForce; a value of 0 makes jumps launch with no impulse. */
    void set_jump_force(double value) { jump_force = value; }
    double get_max_fall_speed() const { return max_fall_speed; }
    void set_max_fall_speed(double value) { max_fall_speed = value; }
    /** When true, advance() adds "diagnostics" (see motion_diagnostics_dictionary)
     * for the whole tick, with the local actor under "local" and peers under
     * "peer:<index>". Recording never changes the movement result. */
    bool get_record_diagnostics() const { return record_diagnostics; }
    void set_record_diagnostics(bool value) { record_diagnostics = value; }
    Dictionary frozen_query(Vector3 origin, Vector3 motion, bool grounded) const;
    /** Advances with a prebuilt world planar target velocity `intent`. */
    Dictionary advance(const Ref<OVMotionState> &state, Vector3 intent, bool jump,
                       double seconds, const Array &others, const Callable &query,
                       const Array &context = {}, double peer_seconds = INFINITY);
    /** advance() with the target taken from raw move input by the original
     * ground run rule (OVWorldMovementStep::run_target): `move` is (strafe,
     * forward) in [-1, 1] with +y forward and `yaw` the avatar's rotation.y in
     * radians. Gives the same result as advance() with that target as intent;
     * "intent_velocity" in the result is the target. A non-finite move or yaw
     * returns "movement_input_invalid". */
    Dictionary advance_move(const Ref<OVMotionState> &state, Vector2 move, double yaw, bool jump,
                            double seconds, const Array &others, const Callable &query,
                            const Array &context = {}, double peer_seconds = INFINITY);
};

} // namespace godot
