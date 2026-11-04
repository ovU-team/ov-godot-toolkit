#pragma once
#include "native_core/runtime.hpp"
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>

namespace godot {
/** Independent integer clocks. The caller retains responsibility for executing
 * drained deadlines; no gameplay or engine physics state is advanced here. */
class OVTimingScheduler : public RefCounted {
    GDCLASS(OVTimingScheduler, RefCounted)
    native_core::TimingScheduler scheduler;
protected:
    static void _bind_methods();
public:
    bool advance(int64_t elapsed_us);
    int64_t pending(int64_t clock) const;
    int64_t drain(int64_t clock, int64_t maximum);
    int64_t next_deadline_us(int64_t clock) const;
    int64_t elapsed_us() const;
};

/** Pure movement preparation. Collision queries and authoritative commit remain
 * caller-owned; this interface never changes the supplied state Dictionary. */
class OVSequentialMotion : public RefCounted {
    GDCLASS(OVSequentialMotion, RefCounted)
protected:
    static void _bind_methods();
public:
    Dictionary prepare(const Dictionary &state, const Vector3 &intent, bool jump,
                       double seconds, bool rooted, bool static_grounded) const;
    Dictionary sweep(const Vector3 &first, const Vector3 &first_motion,
                     const Vector3 &second, const Vector3 &second_motion) const;
};
}
