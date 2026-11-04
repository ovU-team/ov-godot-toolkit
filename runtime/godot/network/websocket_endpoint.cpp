#include "websocket_endpoint.hpp"

#include <godot_cpp/classes/thread.hpp>
#include <godot_cpp/classes/time.hpp>
#include <godot_cpp/core/class_db.hpp>

#include <algorithm>
#include <utility>

namespace godot {

void OVWebSocketEndpoint::_bind_methods() {
    ClassDB::bind_method(D_METHOD("configure_limits", "max_peers", "max_packet_bytes",
            "max_messages_per_peer", "handshake_timeout_msec"), &OVWebSocketEndpoint::configure_limits);
    ClassDB::bind_method(D_METHOD("listen", "port", "bind_address"), &OVWebSocketEndpoint::listen,
            DEFVAL("*"));
    ClassDB::bind_method(D_METHOD("poll"), &OVWebSocketEndpoint::poll);
    ClassDB::bind_method(D_METHOD("poll_at", "now_msec"), &OVWebSocketEndpoint::poll_at);
    ClassDB::bind_method(D_METHOD("stop"), &OVWebSocketEndpoint::stop);
    ClassDB::bind_method(D_METHOD("get_local_port"), &OVWebSocketEndpoint::get_local_port);
    ClassDB::bind_method(D_METHOD("get_peer_count"), &OVWebSocketEndpoint::get_peer_count);
    ClassDB::bind_method(D_METHOD("get_failure"), &OVWebSocketEndpoint::get_failure);
}

OVWebSocketEndpoint::OVWebSocketEndpoint() {
    listener.instantiate();
}

OVWebSocketEndpoint::~OVWebSocketEndpoint() {
    stop();
}

bool OVWebSocketEndpoint::configure_limits(int64_t p_max_peers, int64_t p_max_packet_bytes,
        int64_t p_max_messages_per_peer, int64_t p_handshake_timeout_msec) {
    if (!Thread::is_main_thread() || listening || !peers.empty() ||
            p_max_peers < 1 || p_max_peers > 256 ||
            p_max_packet_bytes < 1 || p_max_packet_bytes > 16 * 1024 * 1024 ||
            p_max_messages_per_peer < 1 || p_max_messages_per_peer > 4096 ||
            p_handshake_timeout_msec < 1 || p_handshake_timeout_msec > 300000) {
        return false;
    }
    max_peers = p_max_peers;
    max_packet_bytes = p_max_packet_bytes;
    max_messages_per_peer = p_max_messages_per_peer;
    handshake_timeout_msec = p_handshake_timeout_msec;
    return true;
}

int64_t OVWebSocketEndpoint::listen(int64_t port, const String &bind_address) {
    if (!Thread::is_main_thread()) return ERR_UNAVAILABLE;
    if (listener.is_null() || listening || port < 1 || port > 65535 || bind_address.is_empty()) {
        return ERR_INVALID_PARAMETER;
    }
    const Error error = listener->listen(static_cast<int32_t>(port), bind_address);
    if (error != OK) {
        failure = "listen_failed";
        return error;
    }
    listening = true;
    failure = String();
    return OK;
}

void OVWebSocketEndpoint::close_peer(PeerRecord &record, int code, const String &reason) {
    if (record.peer.is_valid()) {
        record.peer->close(code, reason);
    }
    if (record.stream.is_valid()) {
        const StreamPeerTCP::Status status = record.stream->get_status();
        if (status == StreamPeerTCP::STATUS_CONNECTED || status == StreamPeerTCP::STATUS_CONNECTING) {
            record.stream->disconnect_from_host();
        }
    }
    record.peer.unref();
    record.stream.unref();
}

Array OVWebSocketEndpoint::poll() {
    const int64_t now = Time::get_singleton() != nullptr
            ? static_cast<int64_t>(Time::get_singleton()->get_ticks_msec()) : 0;
    return poll_at(now);
}

Array OVWebSocketEndpoint::poll_at(int64_t now_msec) {
    Array events;
    if (!Thread::is_main_thread()) {
        failure = "main_thread_required";
        return events;
    }
    if (listener.is_null()) {
        failure = "listener_unavailable";
        return events;
    }

    for (int64_t accepted = 0; accepted < max_peers; ++accepted) {
        if (!listener->is_connection_available()) break;
        Ref<StreamPeerTCP> stream = listener->take_connection();
        if (stream.is_null()) continue;
        if (static_cast<int64_t>(peers.size()) >= max_peers) {
            stream->disconnect_from_host();
            continue;
        }

        Ref<WebSocketPeer> peer;
        peer.instantiate();
        if (peer.is_null()) {
            stream->disconnect_from_host();
            continue;
        }
        peer->set_inbound_buffer_size(static_cast<int32_t>(max_packet_bytes + 1024));
        peer->set_outbound_buffer_size(static_cast<int32_t>(max_packet_bytes * 4));
        peer->set_max_queued_packets(static_cast<int32_t>(max_messages_per_peer * 2));
        if (peer->accept_stream(stream) != OK) {
            stream->disconnect_from_host();
            continue;
        }
        PeerRecord record;
        record.peer = peer;
        record.stream = stream;
        record.deadline_msec = now_msec + handshake_timeout_msec;
        peers.push_back(std::move(record));
    }

    for (size_t index = 0; index < peers.size();) {
        PeerRecord &record = peers[index];
        Ref<WebSocketPeer> peer = record.peer;
        peer->poll();
        const WebSocketPeer::State state = peer->get_ready_state();
        bool drop = state == WebSocketPeer::STATE_CLOSED || state == WebSocketPeer::STATE_CLOSING;
        if (state == WebSocketPeer::STATE_CONNECTING && now_msec >= record.deadline_msec) {
            drop = true;
        }
        if (state == WebSocketPeer::STATE_OPEN) {
            for (int64_t message = 0; message < max_messages_per_peer; ++message) {
                if (peer->get_available_packet_count() == 0) break;
                const PackedByteArray bytes = peer->get_packet();
                if (bytes.is_empty() || bytes.size() > max_packet_bytes) {
                    drop = true;
                    break;
                }
                Dictionary event;
                event["kind"] = "packet";
                event["peer"] = peer;
                event["bytes"] = bytes;
                events.push_back(event);
            }
        }
        if (drop) {
            close_peer(record, 1008, "transport limit or disconnect");
            Dictionary event;
            event["kind"] = "disconnect";
            event["peer"] = peer;
            events.push_back(event);
            peers.erase(peers.begin() + static_cast<std::ptrdiff_t>(index));
            continue;
        }
        ++index;
    }
    failure = String();
    return events;
}

void OVWebSocketEndpoint::stop() {
    if (!Thread::is_main_thread()) {
        failure = "main_thread_required";
        return;
    }
    if (listener.is_valid()) listener->stop();
    listening = false;
    for (PeerRecord &record : peers) {
        close_peer(record, 1000, String());
    }
    peers.clear();
}

int64_t OVWebSocketEndpoint::get_local_port() const {
    return listener.is_valid() ? listener->get_local_port() : 0;
}

int64_t OVWebSocketEndpoint::get_peer_count() const {
    return static_cast<int64_t>(peers.size());
}

} // namespace godot
