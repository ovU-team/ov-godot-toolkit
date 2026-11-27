#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/vector2.hpp>
#include <godot_cpp/variant/vector3.hpp>
#include <native_core/motion_diagnostics.hpp>

namespace godot {

/** Sequential source-derived movement primitives over caller-owned queries. */
class OVWorldMovementStep : public RefCounted {
    GDCLASS(OVWorldMovementStep, RefCounted)
protected:
    static void _bind_methods();
public:
    /** Original 2015 ground run target of raw move input; see
     * native_core::original_run_target(). `move` is (strafe, forward) in
     * [-1, 1] with +y forward; `yaw` is the avatar's rotation.y in radians.
     * Returns {"velocity": Vector3 world planar target, "speed": float,
     * "axis": "forward" | "backward" | "side" | "none"}. */
    static Dictionary run_target(Vector2 move, double yaw = 0.0);
    /** Development free flight; see native_core::noclip_step(). `fly` is -1, 0
     * or 1. Returns {"ok": true, "position": Vector3, "velocity": Vector3}, or
     * {"ok": false, "error": "noclip_input_invalid"}. Client prediction, replay
     * and the authority must all use this method so flight is never corrected. */
    static Dictionary noclip_step(Vector3 position, Vector2 move, double yaw, int64_t fly,
                                  double fly_speed, double seconds);
    /** Advances every actor in `states` by one movement tick.
     *
     * A command with "interval_start" sets the actor's target velocity either
     * from raw input, "move" (Vector2, see run_target()) and optional "yaw"
     * (float, default 0), or from a prebuilt world "intent" (Vector3). Giving
     * both, or a non-finite move or yaw, fails the whole step with
     * "movement_input_invalid" before any state changes. Both forms then share
     * the same acceleration, air control, resistance and jump handling.
     *
     * Optional integer command parameters of the jump rule, in ticks of 32 ms, each defaulting to the
     * native_core::MovementParameters value (the original's: jumpDelay 10 at 0x48c329, canJump limit 8 at
     * 0x48a139, one jump): "jump_delay_ticks", "jump_skip_contacts_max" and "jump_count". */
    static Dictionary advance(const Dictionary &states, const Dictionary &commands,
                              const Dictionary &queries, double seconds,
                              const Dictionary &prepared, int64_t event_limit = -1,
                              bool record_diagnostics = false);
    /** advance() that writes each actor's tick values into `diagnostics` when
     * it is non-null. Recording never changes the returned states. */
    static Dictionary advance_recorded(const Dictionary &states, const Dictionary &commands,
                                       const Dictionary &queries, double seconds,
                                       const Dictionary &prepared, int64_t event_limit,
                                       native_core::MotionDiagnostics *diagnostics);
};

} // namespace godot
