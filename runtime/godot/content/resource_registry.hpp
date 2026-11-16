#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>

namespace godot {

/** Validates and registers resource UIDs from a caller-authenticated mounted package.
 * The caller must verify the complete PCK digest before passing its canonical entry
 * closure; this class checks that every declared UID target is in that closure and
 * exists in the mounted resource namespace, where an imported source counts as present
 * when its `.import` sidecar is mounted (packages ship the imported product, not the source).
 * Products must exist as files and match their SHA-256. Registration is main-thread-only and
 * validates all mappings before changing Godot's process-wide UID table. */
class OVResourceUIDRegistry : public RefCounted {
    GDCLASS(OVResourceUIDRegistry, RefCounted)

protected:
    static void _bind_methods();

public:
    static Dictionary validate_and_register(const Dictionary &registry,
                                            const PackedStringArray &allowed_paths);
};

} // namespace godot
