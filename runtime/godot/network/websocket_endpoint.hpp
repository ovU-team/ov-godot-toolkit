#pragma once

#include <native_core/protocol_constants.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/classes/stream_peer_tcp.hpp>
#include <godot_cpp/classes/tcp_server.hpp>
#include <godot_cpp/classes/web_socket_peer.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>

#include <vector>

namespace godot {

/** Main-thread bounded TCP/WebSocket server ingress.
 *
 * Accepts raw TCP streams and completes their WebSocket handshake during poll.
 * Each poll accepts at most max_peers connections and drains at most
 * max_messages_per_peer messages from each open peer, in acceptance order.
 * Returned packet/disconnect dictionaries retain that order. Empty or
 * oversized packets close the peer. The configured timeout is measured from
 * accept until WebSocketPeer reaches OPEN. The endpoint owns all accepted
 * streams and peers and closes them on stop or destruction.
 *
 * Address authorization (including any loopback-only rule) is the caller's
 * responsibility. All listening, polling, stopping, and teardown must happen
 * on Godot's main thread.
 */
class OVWebSocketEndpoint : public RefCounted {
    GDCLASS(OVWebSocketEndpoint, RefCounted)

    struct PeerRecord {
        Ref<WebSocketPeer> peer;
        Ref<StreamPeerTCP> stream;
        int64_t deadline_msec = 0;
    };

    Ref<TCPServer> listener;
    std::vector<PeerRecord> peers;
    int64_t max_peers = 32;
    int64_t max_packet_bytes = native_core::protocol::max_packet_bytes;
    int64_t max_messages_per_peer = 16;
    int64_t handshake_timeout_msec = 10000;
    String failure;
    bool listening = false;

    static void _bind_methods();
    void close_peer(PeerRecord &record, int code, const String &reason);

public:
    OVWebSocketEndpoint();
    ~OVWebSocketEndpoint() override;

    /** Set positive bounded limits. Changes are accepted only while stopped. */
    bool configure_limits(int64_t p_max_peers, int64_t p_max_packet_bytes,
            int64_t p_max_messages_per_peer, int64_t p_handshake_timeout_msec);

    /** Start a TCP listener; product policy must validate bind_address first. */
    int64_t listen(int64_t port, const String &bind_address = "*");

    /** Poll once using engine monotonic time. Returns ordered packet/disconnect events. */
    Array poll();

    /** Deterministic time boundary for tests; now_msec uses monotonic milliseconds. */
    Array poll_at(int64_t now_msec);

    /** Stop listening and close every accepted peer/stream. Safe to call repeatedly. */
    void stop();

    int64_t get_local_port() const;
    int64_t get_peer_count() const;
    String get_failure() const { return failure; }
};

} // namespace godot
