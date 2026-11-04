#pragma once

#include <godot_cpp/classes/node3d.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector3.hpp>

namespace godot {

/** Samples remote render tracks and connects only currently supported groups. */
class OVSupportPresentation : public RefCounted {
    GDCLASS(OVSupportPresentation, RefCounted)
protected:
    static void _bind_methods();
public:
    static Dictionary sample(Dictionary motion, double time, double delta,
                             Vector3 previous);
    static Dictionary connect_poses(Node3D *body, const String &local_id,
                                    const Dictionary &motions,
                                    const Dictionary &rendered);
};

} // namespace godot
