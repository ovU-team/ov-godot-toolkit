#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/variant.hpp>

namespace godot {

/**
 * Per-connection native-v2 roster/world/snapshot admission state.
 *
 * Incomplete or mismatched snapshot sets never escape as visible actors.
 * Pending snapshot sets expire after the inherited 153847 microsecond source
 * contract; the adapter supplies monotonic microsecond receive times.
 */
class OVNativePeerState : public RefCounted {
    GDCLASS(OVNativePeerState, RefCounted)

protected:
    static void _bind_methods();

    int64_t generation = 0;
    Dictionary world;
    Dictionary roster;
    int64_t roster_revision = 0;
    int64_t latest_snapshot = -1;
    double position_limit = 100000.0;
    Dictionary roster_transfer;
    Dictionary snapshots;
    bool motion_checkpoints_enabled = false;
    String motion_session_epoch;

    bool receive_roster(const Dictionary &body);
    bool receive_motion(const Dictionary &body, int64_t now_us);
    bool admit_motion_checkpoint(const Dictionary &body, int64_t now_us);
    bool valid_motion_checkpoint(const Dictionary &body) const;
    Dictionary completed();
    Dictionary rejected(const String &reason) const;

public:
    static constexpr int64_t SET_LIFETIME_US = 153847;

    void clear(int64_t next_generation = 0);
    void expire(int64_t now_us);
    void enable_motion_checkpoints(bool enabled);
    void set_motion_session_epoch(const String &session_epoch);
    Dictionary receive_motion_checkpoint(const Dictionary &body, int64_t now_us);
    Dictionary receive(const String &kind, const Dictionary &body, int64_t now_us);
    bool valid_world(const Dictionary &body) const;
    bool valid_identity(const Variant &actor) const;
    bool set_position_limit(double limit);
    int64_t get_generation() const;
    int64_t get_roster_revision() const;
    int64_t get_latest_snapshot() const;
    Dictionary get_world() const;
    Dictionary get_roster() const;

    static bool uint_value(const Variant &value, int64_t maximum);
    static bool text_value(const Variant &value, int64_t maximum, bool allow_empty = false);
    static bool valid_wallet(const Variant &value, bool allow_json_numbers = false);
};

} // namespace godot
