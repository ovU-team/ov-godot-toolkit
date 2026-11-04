#pragma once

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
    Dictionary snapshot() const;
    /** Returns {"ok": true}, or motion_snapshot_field_missing with the field name; a rejected snapshot leaves the state unchanged. */
    Dictionary restore(const Dictionary &values);
};

/** Validates wire identity and values before producing a native checkpoint. */
class OVAuthoritativeCheckpoint : public RefCounted {
    GDCLASS(OVAuthoritativeCheckpoint, RefCounted)
protected:
    static void _bind_methods();
public:
    static Dictionary parse(const Dictionary &snapshot, const Dictionary &player,
                            const Dictionary &template_checkpoint);
    static String snapshot_identity_error(const Dictionary &snapshot);
    static Dictionary parse_vector3(const Variant &raw);
    static bool is_integer(const Variant &value);
};

} // namespace godot
