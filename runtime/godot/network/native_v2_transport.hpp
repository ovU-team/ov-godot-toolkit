#pragma once

#include "client_transport.hpp"
#include "native_peer_state.hpp"

#include <native_core/protocol_constants.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/classes/web_socket_peer.hpp>

namespace godot {

/** Native-v2 ENet adapter. Its packet format and admission state are separate from world catalog JSON. */
class OVNativeV2Transport : public OVClientTransport {
    GDCLASS(OVNativeV2Transport, OVClientTransport)

protected:
    static void _bind_methods();

    Ref<OVNativePeerState> peer_state;
    Dictionary overlay_pending;
    int64_t binding = 0;
    int64_t action_id = 0;
    int64_t command_count = 0;
    int64_t expires_at = 0;
    double position_limit = 100000.0;
    bool world_transition_pending = false;
    bool resume_overlay_on_transition = false;
    bool motion_checkpoints_enabled = false;
    String last_packet_error;
    Array violations;

    bool send_packet(const String &kind, const Dictionary &body) override;
    bool queue_native_auth(const Dictionary &body);
    void reset_world(int64_t next_generation, bool preserve_overlay = false);
    Array reject_native(const String &reason, int64_t now_us);
    Array receive_native_packet(const PackedByteArray &bytes, int64_t channel, int64_t flags, int64_t now_us);
    bool valid_placement(const Dictionary &request) const;
    Array receive_overlay(const Dictionary &body, int64_t now_us);
    bool valid_reward_receipt(const Dictionary &receipt, bool allow_json_numbers = false) const;
    bool valid_backend_credential(const String &value, int64_t maximum) const;
    bool native_input(const Vector2 &move, const Vector2 &look, bool jump,
            const Dictionary &travel_request, const Dictionary &placement_request,
            bool sprint, const Array &steps, bool heartbeat = false);
    void transport_failure_native(const String &reason, Array &packets);

public:
    static constexpr int64_t NATIVE_CHANNELS = native_core::protocol::native_channels;
    static constexpr int64_t FLAG_RELIABLE = 1;
    static constexpr int64_t CONNECT_TIMEOUT_MS = 10000;
    static constexpr int64_t MAX_POLL_EVENTS = 64;

    OVNativeV2Transport();

    Dictionary connect_pinned(const String &address, int64_t port, const String &certificate_path);
    Dictionary connect_pinned_certificate(const String &address, int64_t port,
            const Ref<X509Certificate> &certificate, const String &server_name);
    Dictionary reconnect_backend_session(const String &address, int64_t port,
            const String &certificate_path, const String &credential);
    Dictionary reconnect_signed_session(const String &address, int64_t port,
            const String &certificate_path, const String &id, const String &token);
    Array poll() override;
    void close() override;

    bool authenticate(const String &username, const String &password);
    bool authenticate_ticket(const String &ticket);
    bool authenticate_backend_ticket(const String &ticket);
    bool authenticate_backend_resume(const String &credential);
    virtual bool accept_auth_response(const Dictionary &body);
    bool is_authenticated() const;
    bool uses_native_protocol() const;
    bool join(const String &world_id, const String &poi_id = String());
    bool acknowledge_world_ready(const String &world_id, bool resume_overlay = false);
    /** Sends one input packet. Each step needs "move", "look" and "jump"; a
     * development noclip step also has "noclip": true and "fly" (-1, 0 or 1).
     * A nonzero "fly" without noclip, or a malformed value, sends nothing. */
    virtual bool send_input(const Vector2 &move, const Vector2 &look, bool jump,
            const Dictionary &travel_request = Dictionary(),
            const Dictionary &placement_request = Dictionary(), bool sprint = false,
            const Array &steps = Array());
    virtual bool send_heartbeat();
    bool travel(const String &world_id, const String &poi_id = String());
    bool send_chat(const String &text, const String &channel = "local");
    bool send_io_command(const String &object_id, const String &verb, const Variant &value = Variant());
    bool send_graph_patch(const String &graph_id, int64_t base_version, const Array &ops, const String &object_id = String());
    bool acknowledge_overlay_applied(const String &world_id, int64_t through_seq);
    bool set_world_position_limit(double limit);
    void enable_motion_checkpoints(bool enabled);
    bool accepts_motion_snapshot(const Dictionary &body) const;
    void fail_readiness(const String &reason);
    int64_t world_generation() const;
    String connection_binding() const;
    int64_t last_sent_sequence() const;
    int64_t overlay_ack() const;
    String get_last_packet_error() const;
};

/** Native-v2 WebSocket lineage; JSON framing remains isolated from source-compatibility transport. */
class OVNativeV2WebSocketTransport : public OVNativeV2Transport {
    GDCLASS(OVNativeV2WebSocketTransport, OVNativeV2Transport)

protected:
    static void _bind_methods();
    Ref<WebSocketPeer> socket;
    bool send_packet(const String &kind, const Dictionary &body) override;
    bool accept_json_context(const Dictionary &decoded);

public:
    Dictionary connect_url(const String &url) override;
    Dictionary connect_pinned(const String &address, int64_t port, const String &certificate_path);
    Dictionary connect_pinned_certificate(const String &address, int64_t port,
            const Ref<X509Certificate> &certificate, const String &server_name);
    Dictionary reconnect_url(const String &url, const String &id, const String &token) override;
    Array poll() override;
    bool accept_auth_response(const Dictionary &body) override;
    bool send_input(const Vector2 &move, const Vector2 &look, bool jump,
            const Dictionary &travel_request = Dictionary(),
            const Dictionary &placement_request = Dictionary(), bool sprint = false,
            const Array &steps = Array()) override;
    bool send_heartbeat() override;
    void close() override;
};

} // namespace godot
