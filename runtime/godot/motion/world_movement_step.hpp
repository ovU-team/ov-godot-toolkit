#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <native_core/motion_diagnostics.hpp>

namespace godot {

/** Sequential source-derived movement primitives over caller-owned queries. */
class OVWorldMovementStep : public RefCounted {
    GDCLASS(OVWorldMovementStep, RefCounted)
protected:
    static void _bind_methods();
public:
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
