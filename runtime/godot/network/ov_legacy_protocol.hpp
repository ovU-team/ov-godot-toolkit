#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/** Bounded SLI-010 JSON envelopes and session/world motion identity checks. */
class OVLegacyProtocol : public RefCounted {
    GDCLASS(OVLegacyProtocol, RefCounted)
protected:
    static void _bind_methods();
public:
    static PackedByteArray encode_packet(const String &kind, const Dictionary &body);
    static int64_t encoded_size(const String &kind, const Dictionary &body);
    static Dictionary decode_packet(const PackedByteArray &bytes);
    static String motion_identity_error(const Dictionary &body, const String &session_epoch,
                                       int64_t world_epoch);
};

} // namespace godot
