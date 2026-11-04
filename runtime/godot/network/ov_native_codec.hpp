#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/** Strict Native-v2 packet codec. Peer authentication and world-scope checks stay with callers. */
class OVNativeCodec : public RefCounted {
    GDCLASS(OVNativeCodec, RefCounted)
protected:
    static void _bind_methods();
public:
    static PackedByteArray encode_packet(const String &kind, const Dictionary &body,
                                         int64_t binding, int64_t generation);
    static Dictionary decode_packet(const PackedByteArray &bytes, bool from_server);
    static bool valid_utf8(const PackedByteArray &bytes);
};

} // namespace godot
