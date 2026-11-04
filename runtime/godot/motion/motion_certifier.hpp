#pragma once

#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {

/** Bridges the pure contact timeline to non-mutating per-actor world queries. */
class OVMotionCertifier : public RefCounted {
    GDCLASS(OVMotionCertifier, RefCounted)
    Dictionary queries;
    Dictionary static_ground;
protected:
    static void _bind_methods();
public:
    void configure(const Dictionary &value);
    Dictionary certify(const Dictionary &positions, const Dictionary &velocities,
                       double duration);
};

} // namespace godot
