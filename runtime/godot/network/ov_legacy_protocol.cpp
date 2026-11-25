#include "ov_legacy_protocol.hpp"

#include <godot_cpp/classes/json.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <cmath>

namespace godot {
namespace {
constexpr int64_t kVersion = OVLegacyProtocol::VERSION;
constexpr int64_t kMotionRevision = OVLegacyProtocol::MOTION_REVISION;
constexpr int64_t kMaxPacketBytes = OVLegacyProtocol::MAX_PACKET_BYTES;

bool allowed_type(const String &kind) {
    static const char *types[] = {"auth", "join", "world_ready", "input", "travel",
                                  "chat_send", "io_command", "graph_patch", "snapshot", "response"};
    for (const char *type : types) {
        if (kind == String(type)) return true;
    }
    return false;
}

bool number_type(Variant::Type type) {
    return type == Variant::INT || type == Variant::FLOAT;
}

bool valid_utf8(const PackedByteArray &bytes) {
    int64_t cursor = 0;
    const int64_t size = bytes.size();
    while (cursor < size) {
        const uint8_t lead = bytes[cursor];
        if (lead < 0x80) { ++cursor; continue; }
        int count = 0;
        uint8_t low = 0x80, high = 0xbf;
        if (lead >= 0xc2 && lead <= 0xdf) count = 1;
        else if (lead >= 0xe0 && lead <= 0xef) {
            count = 2;
            if (lead == 0xe0) low = 0xa0;
            if (lead == 0xed) high = 0x9f;
        } else if (lead >= 0xf0 && lead <= 0xf4) {
            count = 3;
            if (lead == 0xf0) low = 0x90;
            if (lead == 0xf4) high = 0x8f;
        } else return false;
        if (cursor + count >= size || bytes[cursor + 1] < low || bytes[cursor + 1] > high) return false;
        for (int index = 2; index <= count; ++index) {
            if (bytes[cursor + index] < 0x80 || bytes[cursor + index] > 0xbf) return false;
        }
        cursor += count + 1;
    }
    return true;
}
Dictionary protocol_error(const char *error) {
    Dictionary result; result["ok"] = false; result["error"] = error; return result;
}
} // namespace

void OVLegacyProtocol::_bind_methods() {
    BIND_CONSTANT(VERSION);
    BIND_CONSTANT(MOTION_REVISION);
    BIND_CONSTANT(MAX_PACKET_BYTES);
    BIND_CONSTANT(OVERLAY_PACKET_RESERVE_BYTES);
    ClassDB::bind_static_method("OVLegacyProtocol", D_METHOD("motion_policy"), &OVLegacyProtocol::motion_policy);
    ClassDB::bind_static_method("OVLegacyProtocol", D_METHOD("encode_packet", "kind", "body"), &OVLegacyProtocol::encode_packet);
    ClassDB::bind_static_method("OVLegacyProtocol", D_METHOD("encoded_size", "kind", "body"), &OVLegacyProtocol::encoded_size);
    ClassDB::bind_static_method("OVLegacyProtocol", D_METHOD("decode_packet", "bytes"), &OVLegacyProtocol::decode_packet);
    ClassDB::bind_static_method("OVLegacyProtocol", D_METHOD("motion_identity_error", "body", "session_epoch", "world_epoch"), &OVLegacyProtocol::motion_identity_error);
}

String OVLegacyProtocol::motion_policy() { return native_core::protocol::motion_policy; }

PackedByteArray OVLegacyProtocol::encode_packet(const String &kind, const Dictionary &body) {
    if (!allowed_type(kind)) return PackedByteArray();
    Dictionary envelope;
    envelope["v"] = kVersion;
    envelope["type"] = kind;
    envelope["body"] = body;
    PackedByteArray bytes = JSON::stringify(envelope, "", false, true).to_utf8_buffer();
    return bytes.size() <= kMaxPacketBytes ? bytes : PackedByteArray();
}

int64_t OVLegacyProtocol::encoded_size(const String &kind, const Dictionary &body) {
    Dictionary envelope;
    envelope["v"] = kVersion;
    envelope["type"] = kind;
    envelope["body"] = body;
    return JSON::stringify(envelope, "", false, true).to_utf8_buffer().size();
}

Dictionary OVLegacyProtocol::decode_packet(const PackedByteArray &bytes) {
    if (bytes.is_empty() || bytes.size() > kMaxPacketBytes) {
        return protocol_error("packet_size_rejected");
    }
    if (!valid_utf8(bytes)) return protocol_error("malformed_packet");
    Variant parsed = JSON::parse_string(bytes.get_string_from_utf8());
    if (parsed.get_type() != Variant::DICTIONARY) {
        return protocol_error("malformed_packet");
    }
    Dictionary packet = parsed;
    Variant body = packet.get("body", Variant());
    String kind = String(packet.get("type", Variant("")));
    Variant version = packet.get("v", Variant(-1));
    int64_t parsed_version = -1;
    if (version.get_type() == Variant::INT || version.get_type() == Variant::BOOL) parsed_version = int64_t(version);
    else if (version.get_type() == Variant::FLOAT) {
        const double value = double(version);
        if (std::isfinite(value) && value >= static_cast<double>(INT64_MIN) && value <= static_cast<double>(INT64_MAX)) parsed_version = static_cast<int64_t>(value);
    } else if (version.get_type() == Variant::STRING) parsed_version = String(version).to_int();
    if (parsed_version != kVersion || !allowed_type(kind) || body.get_type() != Variant::DICTIONARY) {
        return protocol_error("protocol_version_or_shape_rejected");
    }
    Dictionary result; result["ok"] = true; result["type"] = kind; result["body"] = body; return result;
}

String OVLegacyProtocol::motion_identity_error(const Dictionary &body, const String &session_epoch,
                                                int64_t world_epoch) {
    Variant revision = body.get("motion_revision", Variant());
    if (!number_type(revision.get_type()) || !std::isfinite(double(revision)) ||
        double(revision) != static_cast<double>(kMotionRevision)) return "motion_upgrade_required";
    Variant session = body.get("session_epoch", Variant());
    if (session_epoch.is_empty() || session.get_type() != Variant::STRING || String(session) != session_epoch)
        return "stale_motion_session";
    Variant epoch = body.get("world_epoch", Variant());
    if (!number_type(epoch.get_type()) || !std::isfinite(double(epoch)) ||
        double(epoch) != static_cast<double>(world_epoch)) return "stale_motion_world";
    return "";
}

} // namespace godot
