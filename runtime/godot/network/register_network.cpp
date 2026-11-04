#include "native_peer_state.hpp"
#include "native_v2_transport.hpp"
#include "register_network.hpp"
#include "password_kdf.hpp"
#include "strict_json.hpp"
#include "framed_stream.hpp"

#include "client_transport.hpp"
#include "ov_legacy_protocol.hpp"
#include "ov_native_codec.hpp"
#include "websocket_endpoint.hpp"
#include <godot_cpp/core/class_db.hpp>

void register_network() {
    godot::ClassDB::register_class<godot::OVPasswordKDF>();
    godot::ClassDB::register_class<godot::OVStrictJSON>();
    godot::ClassDB::register_class<godot::OVFramedStream>();
    godot::ClassDB::register_class<godot::OVNativePeerState>();
    godot::ClassDB::register_class<godot::OVLegacyProtocol>();
    godot::ClassDB::register_class<godot::OVNativeCodec>();
    godot::ClassDB::register_class<godot::OVClientTransport>();
    godot::ClassDB::register_class<godot::OVWebSocketTransport>();
    godot::ClassDB::register_class<godot::OVNativeV2Transport>();
    godot::ClassDB::register_class<godot::OVNativeV2WebSocketTransport>();
    godot::ClassDB::register_class<godot::OVWebSocketEndpoint>();
}
