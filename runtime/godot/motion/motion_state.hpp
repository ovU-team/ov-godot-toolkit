#pragma once

#include <native_core/runtime.hpp>

#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {

/** Feet-anchored physical state shared by local prediction and replay. */
class OVMotionState : public RefCounted {
    GDCLASS(OVMotionState, RefCounted)
    Vector3 position;
    Vector3 velocity;
    double vertical_velocity = 0.0;
    bool grounded = false;
    bool static_grounded = false;
    bool player_grounded = false;
    bool ceiling = false;
    double contact_time = 0.0;
    String support_session_id;
    /// native_core::JumpState counters, ticks of 32 ms (presses counts presses and releases). A new state is a new
    /// actor: jump_since_contact starts at 15 (the Player constructor, 0x48c994), the others at 0.
    int64_t jump_delay = 0;
    int64_t jump_since_contact = native_core::kJumpInitialSinceContact;
    int64_t jump_presses = 0;
    int64_t jump_contact_timer = 0;
protected:
    static void _bind_methods();
public:
    Vector3 get_position() const { return position; }
    void set_position(Vector3 value) { position = value; }
    Vector3 get_velocity() const { return velocity; }
    void set_velocity(Vector3 value) { velocity = value; }
    double get_vertical_velocity() const { return vertical_velocity; }
    void set_vertical_velocity(double value) { vertical_velocity = value; }
    bool is_grounded() const { return grounded; }
    void set_grounded(bool value) { grounded = value; }
    bool is_static_grounded() const { return static_grounded; }
    void set_static_grounded(bool value) { static_grounded = value; }
    bool is_player_grounded() const { return player_grounded; }
    void set_player_grounded(bool value) { player_grounded = value; }
    bool is_ceiling() const { return ceiling; }
    void set_ceiling(bool value) { ceiling = value; }
    double get_contact_time() const { return contact_time; }
    void set_contact_time(double value) { contact_time = value; }
    String get_support_session_id() const { return support_session_id; }
    void set_support_session_id(const String &value) { support_session_id = value; }
    int64_t get_jump_delay() const { return jump_delay; }
    void set_jump_delay(int64_t value) { jump_delay = value; }
    int64_t get_jump_since_contact() const { return jump_since_contact; }
    void set_jump_since_contact(int64_t value) { jump_since_contact = value; }
    int64_t get_jump_presses() const { return jump_presses; }
    void set_jump_presses(int64_t value) { jump_presses = value; }
    int64_t get_jump_contact_timer() const { return jump_contact_timer; }
    void set_jump_contact_timer(int64_t value) { jump_contact_timer = value; }
    Dictionary snapshot() const;
    /** Returns {"ok": true}, or motion_snapshot_field_missing with the field name; a rejected snapshot leaves the state unchanged.
     *  The jump counters are optional: a snapshot without them restores a new actor's values (jump_since_contact 15,
     *  the others 0; Player constructor 0x48c988..0x48cb21). A present counter must be a non-negative whole number that
     *  fits the core's int (0..2147483647), else the restore returns
     *  motion_snapshot_field_invalid with the field name and changes nothing. */
    Dictionary restore(const Dictionary &values);
};

/** Validates wire identity and values before producing a native checkpoint. */
class OVAuthoritativeCheckpoint : public RefCounted {
    GDCLASS(OVAuthoritativeCheckpoint, RefCounted)
protected:
    static void _bind_methods();
public:
    /** Parses an authoritative player into a checkpoint copied from template_checkpoint. The four jump counters
     *  (jump_delay, jump_since_contact, jump_presses, jump_contact_timer) are read from `player` when present and must be
     *  non-negative whole numbers up to 2147483647, else authoritative_jump_counter_invalid; when absent the template's value is kept, as for
     *  every field the template supplies (and a checkpoint without them restores a new actor's values). */
    static Dictionary parse(const Dictionary &snapshot, const Dictionary &player,
                            const Dictionary &template_checkpoint);
    static String snapshot_identity_error(const Dictionary &snapshot);
    static Dictionary parse_vector3(const Variant &raw);
    static bool is_integer(const Variant &value);
};

} // namespace godot
