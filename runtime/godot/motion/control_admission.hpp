#pragma once
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/vector2.hpp>
namespace godot {
/** Atomic per-actor admission and ordered consumption of bounded input time.
 * Only consume advances the resolved watermark; idle time cannot finance extra
 * movement. Durations are double seconds and identities are exact safe integers.
 */
class OVMotionIngress : public RefCounted {
    GDCLASS(OVMotionIngress, RefCounted)
    int64_t admitted_sequence = 0, resolved_sequence = 0;
    double queued_seconds = 0.0;
    Array queue;
    bool jump_held = false;
    Vector2 look;
    int64_t progress_sequence = 0, progress_step = 0;
    double progress_seconds = 0.0;
protected:
    static void _bind_methods();
public:
    Dictionary cursor() const;
    bool held_jump() const { return jump_held; }
    Dictionary admit(const Dictionary &body);
    Array consume(double seconds);
    int64_t get_admitted_sequence() const { return admitted_sequence; }
    int64_t get_resolved_sequence() const { return resolved_sequence; }
    double get_queued_seconds() const { return queued_seconds; }
};
/** Partition complete actor control streams into common ordered intervals.
 * Distinct double boundaries remain distinct; no epsilon collapses short input.
 */
class OVControlTimeline : public RefCounted {
    GDCLASS(OVControlTimeline, RefCounted)
protected:
    static void _bind_methods();
public:
    static Dictionary partition(const Dictionary &streams, double seconds);
};
/** Transactional static slide in source Y/X/Z observation order. */
class OVStaticMotion : public RefCounted {
    GDCLASS(OVStaticMotion, RefCounted)
protected:
    static void _bind_methods();
public:
    static Dictionary resolve(Vector3 origin, Vector3 displacement, bool grounded, const Callable &query);
};
}
void register_control_admission();
