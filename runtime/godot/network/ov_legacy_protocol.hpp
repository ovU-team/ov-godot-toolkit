#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <native_core/protocol_constants.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/** Bounded world catalog JSON envelopes and session/world motion identity checks. */
class OVLegacyProtocol : public RefCounted {
    GDCLASS(OVLegacyProtocol, RefCounted)
protected:
    static void _bind_methods();
public:
    static constexpr int64_t VERSION = native_core::protocol::version;
    static constexpr int64_t MOTION_REVISION = native_core::protocol::motion_revision;
    static constexpr int64_t MAX_PACKET_BYTES = native_core::protocol::max_packet_bytes;
    /** Space an overlay-event window must leave free inside a MAX_PACKET_BYTES packet. */
    static constexpr int64_t OVERLAY_PACKET_RESERVE_BYTES = native_core::protocol::overlay_packet_reserve_bytes;

    static String motion_policy();
    static PackedByteArray encode_packet(const String &kind, const Dictionary &body);
    static int64_t encoded_size(const String &kind, const Dictionary &body);
    static Dictionary decode_packet(const PackedByteArray &bytes);
    static String motion_identity_error(const Dictionary &body, const String &session_epoch,
                                       int64_t world_epoch);
};

} // namespace godot
