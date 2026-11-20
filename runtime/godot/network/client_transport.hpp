#pragma once

#include "client_identity.hpp"
#include "ov_legacy_protocol.hpp"

#include <godot_cpp/classes/e_net_connection.hpp>
#include <godot_cpp/classes/e_net_packet_peer.hpp>
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/classes/tls_options.hpp>
#include <godot_cpp/classes/web_socket_peer.hpp>
#include <godot_cpp/classes/x509_certificate.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector2.hpp>

namespace godot {

/**
 * Client-side world catalog protocol adapter over pinned ENet/DTLS.
 *
 * The adapter owns its ENet host, peer, and loaded certificate references.
 * Call close() before discarding an active instance. Authentication policy is
 * intentionally supplied by the product through the generic auth methods.
 * Polling returns decoded packets and emits the chat signals; a terminal
 * transport or motion-identity failure transitions to `failed` and clears
 * queued credentials.
 */
class OVClientTransport : public RefCounted {
    GDCLASS(OVClientTransport, RefCounted)

protected:
    static void _bind_methods();

    Ref<ENetConnection> connection;
    Ref<ENetPacketPeer> server_peer;
    Ref<X509Certificate> server_certificate;
    String session_id;
    String session_token;
    String session_epoch;
    String overlay_world;
    String transport_state = "closed";
    String transport_error;
    /** The product's own version, sent in join and travel (see client_identity.hpp). */
    String client_version;
    Dictionary pending_auth;
    int64_t world_epoch = 0;
    int64_t next_sequence = 1;
    int64_t overlay_cursor = 0;
    uint64_t connect_deadline = 0;
    bool authenticated = false;

    virtual bool send_packet(const String &kind, const Dictionary &body);
    bool accept_packet(const Dictionary &decoded);
    bool accept_motion_packet(const Dictionary &decoded);
    Dictionary motion_body(const String &kind, Dictionary body) const;
    void track_overlay_cursor(const Dictionary &decoded);
    void emit_chat_event(const Dictionary &decoded);
    bool queue_auth(const Dictionary &body);
    void flush_auth();
    void transport_failure(const String &reason, Array &packets);
    void close_common();
    Dictionary failure_result(const String &reason) const;

public:
    static constexpr int64_t CONNECT_TIMEOUT_MS = 10000;
    static constexpr int64_t MAX_POLL_EVENTS = 64;

    virtual Dictionary connect_pinned(const String &address, int64_t port, const String &certificate_path);
    virtual Dictionary connect_url(const String &url);
    virtual Dictionary reconnect_signed_session(const String &address, int64_t port,
            const String &certificate_path, const String &id, const String &token);
    virtual Dictionary reconnect_url(const String &url, const String &id, const String &token);
    virtual Array poll();
    virtual void close();

    bool authenticate(const String &username, const String &password);
    bool authenticate_ticket(const String &ticket);
    bool authenticate_backend_ticket(const String &ticket);
    bool accept_auth_response(const Dictionary &body);
    bool is_authenticated() const;
    bool accepts_motion_snapshot(const Dictionary &body) const;
    /** Sets the product version (a semantic version, at most 64 characters) that join and travel report. */
    bool set_client_version(const String &version);
    String get_client_version() const;
    /** The identity fields join and travel add: client_version (when set), format_version, runtime_version. */
    Dictionary client_identity() const;
    bool join(const String &world_id, const String &poi_id = String());
    bool acknowledge_world_ready(const String &world_id, bool resume_overlay = false);
    bool send_input(const Vector2 &move, const Vector2 &look, bool jump,
            const Dictionary &travel_request = Dictionary(),
            const Dictionary &placement_request = Dictionary(), bool sprint = false,
            const Array &steps = Array());
    bool travel(const String &world_id, const String &poi_id = String());
    bool send_chat(const String &text, const String &channel = "local");
    int64_t overlay_ack() const;
    String get_transport_state() const;
    String get_transport_error() const;
};

/** Browser/platform-TLS WebSocket transport with the world catalog client API. */
class OVWebSocketTransport : public OVClientTransport {
    GDCLASS(OVWebSocketTransport, OVClientTransport)

protected:
    static void _bind_methods();
    Ref<WebSocketPeer> socket;

    bool send_packet(const String &kind, const Dictionary &body) override;

public:
    Dictionary connect_url(const String &url) override;
    Dictionary connect_pinned(const String &address, int64_t port,
            const String &certificate_path) override;
    Dictionary reconnect_url(const String &url, const String &id,
            const String &token) override;
    Dictionary reconnect_signed_session(const String &address, int64_t port,
            const String &certificate_path, const String &id, const String &token) override;
    Array poll() override;
    void close() override;
};

} // namespace godot
