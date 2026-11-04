#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>

namespace godot {

/** Derives password bytes without storing account or session policy.
 *
 * The caller owns input/output lifetime. No inputs or derived bytes are logged,
 * persisted or retained by an instance. This synchronous CPU operation uses the
 * engine HMAC implementation; callers must schedule it within their work budget.
 */
class OVPasswordKDF : public RefCounted {
    GDCLASS(OVPasswordKDF, RefCounted)
protected:
    static void _bind_methods();
public:
    /** PBKDF2-HMAC-SHA256, with the product's supported single-byte block range.
     *
     * @param iterations Number of HMAC rounds, from 1 through 300000.
     * @param output_bytes Derived byte count, from 1 through 8160 (255 blocks).
     * @return Derived bytes, or empty bytes for unsupported bounds/HMAC failure.
     * Password must be nonempty; salt may contain arbitrary bytes.
     * The engine rejects empty HMAC keys; the legacy loop could not progress. Account iteration admission,
     * salt requirements and constant-time verifier comparison remain caller policy.
     */
    static PackedByteArray pbkdf2_sha256(const PackedByteArray &password,
        const PackedByteArray &salt, int64_t iterations, int64_t output_bytes);
};

} // namespace godot
