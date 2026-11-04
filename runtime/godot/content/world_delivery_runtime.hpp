#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/**
 * Reusable package verification, hash computation, staged mounting, and
 * resource UID registry validation runtime.
 */
class OVWorldDeliveryRuntime : public RefCounted {
    GDCLASS(OVWorldDeliveryRuntime, RefCounted)

protected:
    static void _bind_methods();

public:
    static bool file_matches(const String &path, const Dictionary &package);
    static bool verify_package_paths(const Array &packages, const Array &paths);
    static void remove_partial(const String &path);
    static String sha256_bytes(const PackedByteArray &bytes);
    static Dictionary validate_uid_registry_bytes(
        const PackedByteArray &registry_bytes,
        const String &expected_sha256,
        const String &registry_path,
        const String &canonical_world);
};

} // namespace godot
