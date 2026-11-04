#pragma once

#include <godot_cpp/classes/node3d.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/** Traverses a Node3D world scene, validates StaticBody3D interior instances
 * against a catalog dictionary, assigns the reserved query collision mask,
 * and returns the owners map and validated bodies.
 */
class OVSceneCollisionBinder : public RefCounted {
    GDCLASS(OVSceneCollisionBinder, RefCounted)

protected:
    static void _bind_methods();

public:
    static Dictionary prepare_world_bodies(
        Node3D *world,
        const Dictionary &catalog,
        const String &interior_group = "sli008_placed_interior",
        int64_t interior_mask = 1 << 19);
};

} // namespace godot
