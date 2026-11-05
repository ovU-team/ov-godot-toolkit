#pragma once

#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/vector3.hpp>
#include <native_core/motion_diagnostics.hpp>

namespace godot {

/** Bridges the pure contact timeline to non-mutating per-actor world queries. */
class OVMotionCertifier : public RefCounted {
    GDCLASS(OVMotionCertifier, RefCounted)
    Dictionary queries;
    Dictionary static_ground;
    native_core::MotionDiagnostics *diagnostics = nullptr;
protected:
    static void _bind_methods();
public:
    void configure(const Dictionary &value);
    /** Records every blocked static displacement and its slide retries into
     * `target`, which must outlive the certify() calls; nullptr stops recording. */
    void set_diagnostics(native_core::MotionDiagnostics *target) { diagnostics = target; }
    Dictionary certify(const Dictionary &positions, const Dictionary &velocities,
                       double duration);
};

} // namespace godot
