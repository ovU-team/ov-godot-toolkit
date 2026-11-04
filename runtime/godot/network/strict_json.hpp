#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>

namespace godot {

/** Parses bounded UTF-8 JSON without losing lexical integer types or duplicate keys.
 *
 * Input must be complete JSON within the supplied byte and nesting limits. Invalid
 * UTF-8, duplicate object keys, malformed escapes, trailing data and limit violations
 * return {ok:false,value:null}; this parser does not log parse failures. It implements
 * generic WireJson syntax only; message schemas and account policy remain with callers.
 */
class OVStrictJSON : public RefCounted {
    GDCLASS(OVStrictJSON, RefCounted)
protected:
    static void _bind_methods();
public:
    /** Parse one complete UTF-8 JSON value with bounded caller-selected limits.
     * max_bytes is nonnegative and max_depth is between 1 and 128.
     */
    static Dictionary parse(const PackedByteArray &bytes, int64_t max_bytes = 65536,
                            int64_t max_depth = 128);
};

} // namespace godot
