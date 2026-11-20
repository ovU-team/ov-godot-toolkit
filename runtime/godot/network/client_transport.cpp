#include "client_transport.hpp"

#include <godot_cpp/classes/time.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <cmath>
#include <initializer_list>
#include <utility>

namespace godot {
namespace {
constexpr int64_t kMaxPacketBytes = native_core::protocol::max_packet_bytes;
constexpr int64_t kWebSocketBufferBytes = kMaxPacketBytes * 4;

Dictionary make_dictionary(std::initializer_list<std::pair<Variant, Variant>> entries) {
    Dictionary result;
    for (const auto &entry : entries) result[entry.first] = entry.second;
    return result;
}

bool finite_vec2(const Vector2 &value) {
    return std::isfinite(value.x) && std::isfinite(value.y);
}

bool url_has_local_authority(const String &url) {
    // Match the retained adapter's exact loopback URL grammar. Let the engine
    // report invalid numeric ports through the existing connection failure.
    if (!url.begins_with("ws://") || url.contains("#")) return false;
    const String tail = url.substr(5);
    const int64_t slash = tail.find("/");
    const String authority = slash < 0 ? tail : tail.substr(0, slash);
    for (const String host : {String("127.0.0.1"), String("localhost"), String("[::1]")}) {
        if (authority == host) return true;
        if (!authority.begins_with(host + String(":"))) continue;
        const String port = authority.substr(host.length() + 1);
        if (port.is_empty()) return false;
        for (int64_t i = 0; i < port.length(); ++i) if (port[i] < '0' || port[i] > '9') return false;
        return true;
    }
    return false;
}

Dictionary packet_error(const String &reason) {
    Dictionary body;
    body["ok"] = false;
    body["error"] = reason;
    Dictionary outer;
    outer["kind"] = "transport_error";
    outer["body"] = body;
    Dictionary result;
    result["ok"] = true;
    result["type"] = "response";
    result["body"] = outer;
    return result;
}
} // namespace

void OVClientTransport::_bind_methods() {
    ClassDB::bind_method(D_METHOD("connect_pinned", "address", "port", "certificate_path"), &OVClientTransport::connect_pinned);
    ClassDB::bind_method(D_METHOD("connect_url", "url"), &OVClientTransport::connect_url);
    ClassDB::bind_method(D_METHOD("reconnect_signed_session", "address", "port", "certificate_path", "session_id", "session_token"), &OVClientTransport::reconnect_signed_session);
    ClassDB::bind_method(D_METHOD("reconnect_url", "url", "session_id", "session_token"), &OVClientTransport::reconnect_url);
    ClassDB::bind_method(D_METHOD("poll"), &OVClientTransport::poll);
    ClassDB::bind_method(D_METHOD("close"), &OVClientTransport::close);
    ClassDB::bind_method(D_METHOD("authenticate", "username", "password"), &OVClientTransport::authenticate);
    ClassDB::bind_method(D_METHOD("authenticate_ticket", "ticket"), &OVClientTransport::authenticate_ticket);
    ClassDB::bind_method(D_METHOD("authenticate_backend_ticket", "ticket"), &OVClientTransport::authenticate_backend_ticket);
    ClassDB::bind_method(D_METHOD("accept_auth_response", "body"), &OVClientTransport::accept_auth_response);
    ClassDB::bind_method(D_METHOD("is_authenticated"), &OVClientTransport::is_authenticated);
    ClassDB::bind_method(D_METHOD("accepts_motion_snapshot", "body"), &OVClientTransport::accepts_motion_snapshot);
    ClassDB::bind_method(D_METHOD("set_client_version", "version"), &OVClientTransport::set_client_version);
    ClassDB::bind_method(D_METHOD("get_client_version"), &OVClientTransport::get_client_version);
    ClassDB::bind_method(D_METHOD("client_identity"), &OVClientTransport::client_identity);
    ClassDB::bind_method(D_METHOD("join", "world_id", "poi_id"), &OVClientTransport::join, DEFVAL(String()));
    ClassDB::bind_method(D_METHOD("acknowledge_world_ready", "world_id", "resume_overlay"), &OVClientTransport::acknowledge_world_ready, DEFVAL(false));
    ClassDB::bind_method(D_METHOD("send_input", "move", "look", "jump", "travel_request", "placement_request", "sprint", "steps"), &OVClientTransport::send_input, DEFVAL(Dictionary()), DEFVAL(Dictionary()), DEFVAL(false), DEFVAL(Array()));
    ClassDB::bind_method(D_METHOD("travel", "world_id", "poi_id"), &OVClientTransport::travel, DEFVAL(String()));
    ClassDB::bind_method(D_METHOD("send_chat", "text", "channel"), &OVClientTransport::send_chat, DEFVAL(String("local")));
    ClassDB::bind_method(D_METHOD("overlay_ack"), &OVClientTransport::overlay_ack);
    ClassDB::bind_method(D_METHOD("get_transport_state"), &OVClientTransport::get_transport_state);
    ClassDB::bind_method(D_METHOD("get_transport_error"), &OVClientTransport::get_transport_error);
    ADD_SIGNAL(MethodInfo("chat_received", PropertyInfo(Variant::DICTIONARY, "message")));
    ADD_SIGNAL(MethodInfo("chat_rejected", PropertyInfo(Variant::STRING, "reason")));
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "transport_state"), "", "get_transport_state");
    ADD_PROPERTY(PropertyInfo(Variant::STRING, "transport_error"), "", "get_transport_error");
}

Dictionary OVClientTransport::failure_result(const String &reason) const {
    Dictionary result;
    result["ok"] = false;
    result["error"] = reason;
    return result;
}

Dictionary OVClientTransport::connect_pinned(const String &address, int64_t port,
        const String &certificate_path) {
    close();
    if (address.is_empty() || port < 1 || port > 65535 || certificate_path.is_empty())
        return failure_result("invalid_connection_config");
    server_certificate.instantiate();
    if (server_certificate->load(certificate_path) != OK) {
        close_common();
        return failure_result("pinned_certificate_unavailable");
    }
    connection.instantiate();
    Error error = connection->create_host(1, 2);
    if (error != OK) {
        close_common();
        return failure_result("client_host_create_failed");
    }
    Ref<TLSOptions> tls = TLSOptions::client(server_certificate);
    error = connection->dtls_client_setup(address, tls);
    if (error != OK) {
        close_common();
        return failure_result("dtls_client_setup_failed");
    }
    server_peer = connection->connect_to_host(address, static_cast<int32_t>(port), 2);
    if (server_peer.is_null()) {
        close_common();
        return failure_result("connect_failed");
    }
    transport_state = "connecting";
    connect_deadline = Time::get_singleton()->get_ticks_msec() + CONNECT_TIMEOUT_MS;
    return make_dictionary({{"ok", true}});
}

Dictionary OVClientTransport::connect_url(const String &) {
    return failure_result("use_connect_url_with_platform_tls");
}

Dictionary OVClientTransport::reconnect_signed_session(const String &address, int64_t port,
        const String &certificate_path, const String &id, const String &token) {
    if (id.is_empty() || token.is_empty()) return failure_result("reconnect_session_missing");
    Dictionary result = connect_pinned(address, port, certificate_path);
    if (!bool(result.get("ok", false))) return result;
    session_id = id;
    session_token = token;
    authenticated = false;
    Dictionary body;
    body["username"] = "";
    body["password"] = "";
    body["session_id"] = id;
    body["session_token"] = token;
    result["ok"] = queue_auth(body);
    result["error"] = "";
    return result;
}

Dictionary OVClientTransport::reconnect_url(const String &, const String &id, const String &token) {
    if (id.is_empty() || token.is_empty()) return failure_result("reconnect_session_missing");
    return failure_result("use_connect_url_with_platform_tls");
}

Array OVClientTransport::poll() {
    Array packets;
    if (connection.is_null()) return packets;
    Array event = connection->service(0);
    int64_t drained = 0;
    while (!event.is_empty() && int64_t(event[0]) != ENetConnection::EVENT_NONE && drained < MAX_POLL_EVENTS) {
        ++drained;
        const int64_t type = int64_t(event[0]);
        if (type == ENetConnection::EVENT_CONNECT) { transport_state = "open"; flush_auth(); }
        else if (type == ENetConnection::EVENT_DISCONNECT || type == ENetConnection::EVENT_ERROR) {
            transport_failure("transport_disconnected", packets); break;
        } else if (type == ENetConnection::EVENT_RECEIVE) {
            Ref<ENetPacketPeer> source = event[1];
            if (source.is_valid()) {
                Dictionary decoded = OVLegacyProtocol::decode_packet(source->get_packet());
                if (bool(decoded.get("ok", false)) && accept_packet(decoded)) packets.push_back(decoded);
            }
        }
        if (drained < MAX_POLL_EVENTS) event = connection->service(0);
    }
    if (transport_state == "connecting" && Time::get_singleton()->get_ticks_msec() >= connect_deadline)
        transport_failure("transport_connect_timeout", packets);
    if (!transport_error.is_empty() && transport_state != "failed") transport_failure(transport_error, packets);
    return packets;
}

bool OVClientTransport::accept_packet(const Dictionary &decoded) {
    if (!accept_motion_packet(decoded)) return false;
    track_overlay_cursor(decoded);
    emit_chat_event(decoded);
    return true;
}

bool OVClientTransport::accept_motion_packet(const Dictionary &decoded) {
    if (String(decoded.get("type", "")) != "response" || decoded.get("body", Variant()).get_type() != Variant::DICTIONARY) return true;
    Dictionary outer = decoded["body"];
    const String kind = outer.get("kind", "");
    if (kind != "join_response" && kind != "travel_response" && kind != "snapshot" &&
            kind != "world_ready_response" && kind != "input_accepted" && kind != "placement_response") return true;
    Variant body_value = outer.get("body", Variant());
    if (body_value.get_type() != Variant::DICTIONARY) return false;
    Dictionary body = body_value;
    if (!bool(body.get("ok", true))) return true;
    const bool transition = kind == "join_response" || kind == "travel_response";
    const int64_t expected_epoch = world_epoch + (transition ? 1 : 0);
    const String error = OVLegacyProtocol::motion_identity_error(body, session_epoch, expected_epoch);
    if (!authenticated || !error.is_empty()) {
        if (error == "motion_upgrade_required") transport_error = error;
        return false;
    }
    if (transition) world_epoch = expected_epoch;
    return true;
}

Dictionary OVClientTransport::motion_body(const String &kind, Dictionary body) const {
    if (kind == "join" || kind == "world_ready" || kind == "input" || kind == "travel") {
        body["motion_revision"] = 1;
        body["session_epoch"] = session_epoch;
        body["world_epoch"] = world_epoch;
    }
    return body;
}

void OVClientTransport::track_overlay_cursor(const Dictionary &decoded) {
    if (String(decoded.get("type", "")) != "response") return;
    Variant outer_value = decoded.get("body", Variant());
    if (outer_value.get_type() != Variant::DICTIONARY) return;
    Dictionary outer = outer_value;
    if (String(outer.get("kind", "")) != "snapshot") return;
    Variant snapshot_value = outer.get("body", Variant());
    if (snapshot_value.get_type() != Variant::DICTIONARY) return;
    Dictionary snapshot = snapshot_value;
    Variant cursor_value = snapshot.get("overlay_cursor", Variant());
    if (String(snapshot.get("world_id", "")) != overlay_world || cursor_value.get_type() != Variant::DICTIONARY) return;
    Dictionary cursor = cursor_value;
    const int64_t through = int64_t(cursor.get("through_seq", 0));
    if (through > overlay_cursor) overlay_cursor = through;
}

void OVClientTransport::emit_chat_event(const Dictionary &decoded) {
    if (String(decoded.get("type", "")) != "response") return;
    Variant outer_value = decoded.get("body", Variant());
    if (outer_value.get_type() != Variant::DICTIONARY) return;
    Dictionary outer = outer_value;
    Variant payload = outer.get("body", Variant());
    if (String(outer.get("kind", "")) == "chat_message" && payload.get_type() == Variant::DICTIONARY)
        emit_signal("chat_received", Dictionary(payload));
    else if (String(outer.get("kind", "")) == "request_rejected" && payload.get_type() == Variant::DICTIONARY) {
        Dictionary rejection = payload;
        if (String(rejection.get("request_type", "")) == "chat_send")
            emit_signal("chat_rejected", String(rejection.get("error", "chat_rejected")));
    }
}

bool OVClientTransport::send_packet(const String &kind, const Dictionary &body) {
    if (server_peer.is_null() || transport_state != "open") return false;
    PackedByteArray bytes = OVLegacyProtocol::encode_packet(kind, motion_body(kind, body));
    if (bytes.is_empty() || server_peer->send(0, bytes, ENetPacketPeer::FLAG_RELIABLE) != OK) return false;
    connection->flush();
    return true;
}

bool OVClientTransport::queue_auth(const Dictionary &body) {
    if (transport_state == "connecting") { pending_auth = body.duplicate(true); return true; }
    return send_packet("auth", body);
}

void OVClientTransport::flush_auth() {
    if (pending_auth.is_empty()) return;
    Dictionary body = pending_auth;
    // Dictionary copies share storage; release the queue without clearing the packet.
    pending_auth = Dictionary();
    if (!send_packet("auth", body)) transport_error = "auth_send_failed";
}

bool OVClientTransport::authenticate(const String &username, const String &password) {
    if ((transport_state != "connecting" && transport_state != "open") || username.is_empty() || password.is_empty()) return false;
    return queue_auth(make_dictionary({{"username", username}, {"password", password}}));
}

bool OVClientTransport::authenticate_ticket(const String &ticket) {
    if ((transport_state != "connecting" && transport_state != "open") || ticket.is_empty() || ticket.length() > 4096) return false;
    return queue_auth(make_dictionary({{"discord_ticket", ticket}}));
}

bool OVClientTransport::authenticate_backend_ticket(const String &ticket) {
    if ((transport_state != "connecting" && transport_state != "open") || ticket.length() != 43) return false;
    for (int64_t i = 0; i < ticket.length(); ++i) {
        const char32_t c = ticket[i];
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_')) return false;
    }
    return queue_auth(make_dictionary({{"backend_ticket", ticket}}));
}

bool OVClientTransport::accept_auth_response(const Dictionary &body) {
    if (!bool(body.get("ok", false)) || int64_t(body.get("expires_at", 0)) <= static_cast<int64_t>(Time::get_singleton()->get_unix_time_from_system())) {
        authenticated = false;
        return false;
    }
    Variant epoch_value = body.get("session_epoch", Variant());
    Variant world_value = body.get("world_epoch", Variant());
    if (epoch_value.get_type() != Variant::STRING || String(epoch_value).is_empty() || String(epoch_value).length() > 128 ||
            (world_value.get_type() != Variant::INT && world_value.get_type() != Variant::FLOAT) ||
            !std::isfinite(double(world_value)) || double(world_value) < 0.0 || std::floor(double(world_value)) != double(world_value) ||
            double(world_value) >= 9007199254740991.0) {
        authenticated = false;
        transport_error = "motion_upgrade_required";
        return false;
    }
    const String new_epoch = epoch_value;
    const int64_t new_world_epoch = int64_t(world_value);
    if (!OVLegacyProtocol::motion_identity_error(body, new_epoch, new_world_epoch).is_empty()) {
        authenticated = false;
        transport_error = "motion_upgrade_required";
        return false;
    }
    session_epoch = new_epoch;
    world_epoch = new_world_epoch;
    transport_error = "";
    session_id = String(body.get("session_id", ""));
    session_token = String(body.get("session_token", ""));
    authenticated = !session_id.is_empty() && !session_token.is_empty();
    next_sequence = MAX(int64_t(1), int64_t(body.get("last_input_sequence", 0)) + 1);
    return authenticated;
}

bool OVClientTransport::is_authenticated() const { return authenticated; }
bool OVClientTransport::accepts_motion_snapshot(const Dictionary &body) const {
    return authenticated && OVLegacyProtocol::motion_identity_error(body, session_epoch, world_epoch).is_empty();
}

bool OVClientTransport::set_client_version(const String &version) {
    if (version.length() > 64) return false;
    client_version = version;
    return true;
}
String OVClientTransport::get_client_version() const { return client_version; }
Dictionary OVClientTransport::client_identity() const {
    Dictionary identity;
    OVClientIdentity::add_to(identity, client_version);
    return identity;
}

bool OVClientTransport::join(const String &world_id, const String &poi_id) {
    if (!authenticated || world_id.is_empty()) return false;
    Dictionary body = make_dictionary({{"session_id", session_id}, {"session_token", session_token}, {"world_id", world_id}, {"poi_id", poi_id}});
    OVClientIdentity::add_to(body, client_version);
    return send_packet("join", body);
}

bool OVClientTransport::acknowledge_world_ready(const String &world_id, bool resume_overlay) {
    if (!authenticated || world_id.is_empty()) return false;
    if (!resume_overlay || overlay_world != world_id) overlay_cursor = 0;
    overlay_world = world_id;
    return send_packet("world_ready", make_dictionary({{"session_id", session_id}, {"session_token", session_token}, {"world_id", world_id}, {"overlay_ack", overlay_cursor}}));
}

bool OVClientTransport::send_input(const Vector2 &move, const Vector2 &look, bool jump,
        const Dictionary &travel_request, const Dictionary &placement_request, bool sprint, const Array &steps) {
    if (!authenticated || !finite_vec2(move) || !finite_vec2(look)) return false;
    Array movement; movement.push_back(move.x); movement.push_back(move.y);
    Array facing; facing.push_back(look.x); facing.push_back(look.y);
    Dictionary body = make_dictionary({{"session_id", session_id}, {"session_token", session_token}, {"sequence", next_sequence},
        {"timestamp", Time::get_singleton()->get_unix_time_from_system()}, {"move", movement},
        {"look", facing}, {"jump", jump}, {"sprint", sprint}, {"overlay_ack", overlay_cursor},
        {"travel_request", Variant()}, {"placement_request", Variant()}});
    if (!steps.is_empty()) body["steps"] = steps;
    if (!travel_request.is_empty()) body["travel_request"] = travel_request;
    if (!placement_request.is_empty()) body["placement_request"] = placement_request;
    if (!send_packet("input", body)) return false;
    ++next_sequence;
    return true;
}

bool OVClientTransport::travel(const String &world_id, const String &poi_id) {
    if (!authenticated || world_id.is_empty()) return false;
    Dictionary body = make_dictionary({{"session_id", session_id}, {"session_token", session_token}, {"world_id", world_id}, {"poi_id", poi_id}});
    OVClientIdentity::add_to(body, client_version);
    return send_packet("travel", body);
}

bool OVClientTransport::send_chat(const String &text, const String &channel) {
    if (!authenticated) return false;
    return send_packet("chat_send", make_dictionary({{"session_id", session_id}, {"session_token", session_token}, {"channel", channel}, {"text", text}}));
}

int64_t OVClientTransport::overlay_ack() const { return overlay_cursor; }
String OVClientTransport::get_transport_state() const { return transport_state; }
String OVClientTransport::get_transport_error() const { return transport_error; }

void OVClientTransport::transport_failure(const String &reason, Array &packets) {
    close();
    transport_state = "failed";
    transport_error = reason;
    packets.push_back(packet_error(reason));
}

void OVClientTransport::close_common() {
    if (connection.is_valid()) connection->destroy();
    connection.unref();
    server_peer.unref();
    server_certificate.unref();
    authenticated = false;
    transport_state = "closed";
    transport_error = "";
    pending_auth.clear();
    overlay_world = "";
    overlay_cursor = 0;
    session_id = "";
    session_token = "";
    session_epoch = "";
    world_epoch = 0;
}

void OVClientTransport::close() { close_common(); }

Dictionary OVWebSocketTransport::connect_url(const String &url) {
    close();
    if (!url.begins_with("wss://") && !url_has_local_authority(url)) return failure_result("secure_websocket_required");
    socket.instantiate();
    socket->set_inbound_buffer_size(kWebSocketBufferBytes);
    socket->set_outbound_buffer_size(kWebSocketBufferBytes);
    socket->set_max_queued_packets(MAX_POLL_EVENTS);
    const Error error = socket->connect_to_url(url);
    if (error != OK) { close(); return failure_result("websocket_connect_failed"); }
    transport_state = "connecting";
    connect_deadline = Time::get_singleton()->get_ticks_msec() + CONNECT_TIMEOUT_MS;
    return make_dictionary({{"ok", true}});
}

Dictionary OVWebSocketTransport::connect_pinned(const String &, int64_t, const String &) {
    return failure_result("use_connect_url_with_platform_tls");
}

Dictionary OVWebSocketTransport::reconnect_url(const String &url, const String &id, const String &token) {
    if (id.is_empty() || token.is_empty()) return failure_result("reconnect_session_missing");
    Dictionary result = connect_url(url);
    if (!bool(result.get("ok", false))) return result;
    session_id = id;
    session_token = token;
    Dictionary body = make_dictionary({{"username", ""}, {"password", ""}, {"session_id", id}, {"session_token", token}});
    result["ok"] = queue_auth(body);
    return result;
}

Dictionary OVWebSocketTransport::reconnect_signed_session(const String &, int64_t, const String &, const String &, const String &) {
    return failure_result("use_connect_url_with_platform_tls");
}

bool OVWebSocketTransport::send_packet(const String &kind, const Dictionary &body) {
    if (socket.is_null() || transport_state != "open") return false;
    const PackedByteArray bytes = OVLegacyProtocol::encode_packet(kind, motion_body(kind, body));
    return !bytes.is_empty() && socket->send(bytes) == OK;
}

Array OVWebSocketTransport::poll() {
    Array packets;
    if (socket.is_null()) return packets;
    socket->poll();
    const WebSocketPeer::State state = socket->get_ready_state();
    if (state == WebSocketPeer::STATE_OPEN) {
        transport_state = "open";
        flush_auth();
        for (int64_t count = 0; count < MAX_POLL_EVENTS && socket->get_available_packet_count() > 0; ++count) {
            Dictionary decoded = OVLegacyProtocol::decode_packet(socket->get_packet());
            if (bool(decoded.get("ok", false)) && accept_packet(decoded)) packets.push_back(decoded);
        }
    } else if (state == WebSocketPeer::STATE_CLOSED || state == WebSocketPeer::STATE_CLOSING) {
        transport_failure("websocket_disconnected", packets);
    } else if (Time::get_singleton()->get_ticks_msec() >= connect_deadline) {
        transport_failure("transport_connect_timeout", packets);
    }
    if (!transport_error.is_empty() && transport_state != "failed") transport_failure(transport_error, packets);
    return packets;
}

void OVWebSocketTransport::close() {
    if (socket.is_valid()) socket->close();
    socket.unref();
    close_common();
}

void OVWebSocketTransport::_bind_methods() {
    ClassDB::bind_method(D_METHOD("connect_url", "url"), &OVWebSocketTransport::connect_url);
    ClassDB::bind_method(D_METHOD("connect_pinned", "address", "port", "certificate_path"), &OVWebSocketTransport::connect_pinned);
    ClassDB::bind_method(D_METHOD("reconnect_url", "url", "session_id", "session_token"), &OVWebSocketTransport::reconnect_url);
    ClassDB::bind_method(D_METHOD("reconnect_signed_session", "address", "port", "certificate_path", "session_id", "session_token"), &OVWebSocketTransport::reconnect_signed_session);
    ClassDB::bind_method(D_METHOD("poll"), &OVWebSocketTransport::poll);
    ClassDB::bind_method(D_METHOD("close"), &OVWebSocketTransport::close);
}

} // namespace godot
