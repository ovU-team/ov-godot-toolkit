#include "native_v2_transport.hpp"

#include "ov_native_codec.hpp"
#include "ov_legacy_protocol.hpp"

#include <godot_cpp/classes/time.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <initializer_list>
#include <utility>

namespace godot {
namespace {
constexpr int64_t kMaxSequence = 4294967295LL;
constexpr int64_t kMaxBinding = 4294967295LL;
constexpr int64_t kMaxSafeInteger = 9007199254740991LL;
constexpr int64_t kViolationWindowUs = 10000000;
constexpr int64_t kViolationLimit = 8;
constexpr int64_t kMaxCommandsPerBatch = 16;
constexpr int64_t kMaxBatchDurationUs = 200000;
constexpr int64_t kCommandDurationUs = native_core::protocol::input_interval_us;
constexpr int64_t kControlChannel = 0;
constexpr int64_t kInputChannel = 1;
constexpr int64_t kSnapshotChannel = 2;

bool is_number(const Variant &value) {
    return value.get_type() == Variant::INT || value.get_type() == Variant::FLOAT;
}

bool json_uint(const Variant &value, int64_t maximum) {
    if (!is_number(value)) return false;
    const double number = double(value);
    return std::isfinite(number) && number >= 0.0 && number <= double(maximum) &&
            number < 9007199254740991.0 && std::floor(number) == number;
}

Dictionary make_dictionary(std::initializer_list<std::pair<Variant, Variant>> entries) {
    Dictionary result;
    for (const auto &entry : entries) result[entry.first] = entry.second;
    return result;
}

Array make_error(const String &reason) {
    Dictionary body;
    body["ok"] = false;
    body["error"] = reason;
    Dictionary outer;
    outer["kind"] = "transport_error";
    outer["body"] = body;
    Dictionary packet;
    packet["ok"] = true;
    packet["type"] = "response";
    packet["body"] = outer;
    Array packets;
    packets.push_back(packet);
    return packets;
}

bool has_only(const Dictionary &dictionary, std::initializer_list<const char *> allowed) {
    Array keys = dictionary.keys();
    for (int64_t i = 0; i < keys.size(); ++i) {
        const String key = keys[i];
        bool found = false;
        for (const char *entry : allowed) found = found || key == String(entry);
        if (!found) return false;
    }
    return true;
}

/** Copies a step's development noclip state into `command`. A step flies only
 * with "noclip": true; its "fly" (-1, 0 or 1, default 0) is then sent as an
 * integer. A nonzero fly without noclip, or any other value, is refused. */
bool copy_noclip(const Dictionary &step, Dictionary &command) {
    const Variant noclip = step.get("noclip", Variant(false));
    const Variant fly = step.get("fly", Variant(0));
    if (noclip.get_type() != Variant::BOOL || (fly.get_type() != Variant::INT && fly.get_type() != Variant::FLOAT)) return false;
    const double value = fly;
    if (value != -1.0 && value != 0.0 && value != 1.0) return false;
    if (!bool(noclip)) return value == 0.0;
    command["noclip"] = true;
    command["fly"] = static_cast<int64_t>(value);
    return true;
}

int64_t command_duration(int64_t index) {
    // The selected product contract uses 32 ms command quanta. The previous
    // 16.667 ms source cadence is intentionally not copied into this lineage.
    return index >= 0 ? kCommandDurationUs : 0;
}
} // namespace

void OVNativeV2Transport::_bind_methods() {
    BIND_CONSTANT(NATIVE_CHANNELS);
    ClassDB::bind_method(D_METHOD("connect_pinned", "address", "port", "certificate_path"), &OVNativeV2Transport::connect_pinned);
    ClassDB::bind_method(D_METHOD("connect_pinned_certificate", "address", "port", "certificate", "server_name"), &OVNativeV2Transport::connect_pinned_certificate);
    ClassDB::bind_method(D_METHOD("reconnect_backend_session", "address", "port", "certificate_path", "credential"), &OVNativeV2Transport::reconnect_backend_session);
    ClassDB::bind_method(D_METHOD("reconnect_signed_session", "address", "port", "certificate_path", "session_id", "session_token"), &OVNativeV2Transport::reconnect_signed_session);
    ClassDB::bind_method(D_METHOD("poll"), &OVNativeV2Transport::poll);
    ClassDB::bind_method(D_METHOD("close"), &OVNativeV2Transport::close);
    ClassDB::bind_method(D_METHOD("authenticate", "username", "password"), &OVNativeV2Transport::authenticate);
    ClassDB::bind_method(D_METHOD("authenticate_ticket", "ticket"), &OVNativeV2Transport::authenticate_ticket);
    ClassDB::bind_method(D_METHOD("authenticate_backend_ticket", "ticket"), &OVNativeV2Transport::authenticate_backend_ticket);
    ClassDB::bind_method(D_METHOD("authenticate_backend_resume", "credential"), &OVNativeV2Transport::authenticate_backend_resume);
    ClassDB::bind_method(D_METHOD("accept_auth_response", "body"), &OVNativeV2Transport::accept_auth_response);
    ClassDB::bind_method(D_METHOD("is_authenticated"), &OVNativeV2Transport::is_authenticated);
    ClassDB::bind_method(D_METHOD("uses_native_protocol"), &OVNativeV2Transport::uses_native_protocol);
    ClassDB::bind_method(D_METHOD("join", "world_id", "poi_id"), &OVNativeV2Transport::join, DEFVAL(String()));
    ClassDB::bind_method(D_METHOD("acknowledge_world_ready", "world_id", "resume_overlay"), &OVNativeV2Transport::acknowledge_world_ready, DEFVAL(false));
    ClassDB::bind_method(D_METHOD("send_input", "move", "look", "jump", "travel_request", "placement_request", "sprint", "steps"), &OVNativeV2Transport::send_input, DEFVAL(Dictionary()), DEFVAL(Dictionary()), DEFVAL(false), DEFVAL(Array()));
    ClassDB::bind_method(D_METHOD("send_heartbeat"), &OVNativeV2Transport::send_heartbeat);
    ClassDB::bind_method(D_METHOD("travel", "world_id", "poi_id"), &OVNativeV2Transport::travel, DEFVAL(String()));
    ClassDB::bind_method(D_METHOD("send_chat", "text", "channel"), &OVNativeV2Transport::send_chat, DEFVAL(String("local")));
    ClassDB::bind_method(D_METHOD("send_io_command", "object_id", "verb", "value"), &OVNativeV2Transport::send_io_command, DEFVAL(Variant()));
    ClassDB::bind_method(D_METHOD("send_graph_patch", "graph_id", "base_version", "ops", "object_id"), &OVNativeV2Transport::send_graph_patch, DEFVAL(String()));
    ClassDB::bind_method(D_METHOD("acknowledge_overlay_applied", "world_id", "through_seq"), &OVNativeV2Transport::acknowledge_overlay_applied);
    ClassDB::bind_method(D_METHOD("set_world_position_limit", "limit"), &OVNativeV2Transport::set_world_position_limit);
    ClassDB::bind_method(D_METHOD("enable_motion_checkpoints", "enabled"), &OVNativeV2Transport::enable_motion_checkpoints);
    ClassDB::bind_method(D_METHOD("accepts_motion_snapshot", "body"), &OVNativeV2Transport::accepts_motion_snapshot);
    ClassDB::bind_method(D_METHOD("fail_readiness", "reason"), &OVNativeV2Transport::fail_readiness);
    ClassDB::bind_method(D_METHOD("world_generation"), &OVNativeV2Transport::world_generation);
    ClassDB::bind_method(D_METHOD("connection_binding"), &OVNativeV2Transport::connection_binding);
    ClassDB::bind_method(D_METHOD("last_sent_sequence"), &OVNativeV2Transport::last_sent_sequence);
    ClassDB::bind_method(D_METHOD("overlay_ack"), &OVNativeV2Transport::overlay_ack);
    ClassDB::bind_method(D_METHOD("get_last_packet_error"), &OVNativeV2Transport::get_last_packet_error);
    ClassDB::bind_method(D_METHOD("receive_native_packet", "bytes", "channel", "flags", "now_us"), &OVNativeV2Transport::receive_native_packet, DEFVAL(-1));
    ADD_SIGNAL(MethodInfo("reward_committed", PropertyInfo(Variant::DICTIONARY, "receipt")));
    ADD_SIGNAL(MethodInfo("context_reset", PropertyInfo(Variant::INT, "world_generation")));
}

OVNativeV2Transport::OVNativeV2Transport() {
    peer_state.instantiate();
    peer_state->enable_motion_checkpoints(motion_checkpoints_enabled);
}

Dictionary OVNativeV2Transport::connect_pinned(const String &address, int64_t port, const String &certificate_path) {
    Ref<X509Certificate> certificate;
    certificate.instantiate();
    if (certificate_path.is_empty() || certificate->load(certificate_path) != OK) {
        close();
        Dictionary failure;
        failure["ok"] = false;
        failure["error"] = "pinned_certificate_unavailable";
        return failure;
    }
    return connect_pinned_certificate(address, port, certificate, address);
}

Dictionary OVNativeV2Transport::connect_pinned_certificate(const String &address, int64_t port,
        const Ref<X509Certificate> &certificate, const String &server_name) {
    close();
    Dictionary failure;
    if (certificate.is_null() || address.is_empty() || server_name.is_empty() || port < 1 || port > 65535) {
        failure["ok"] = false;
        failure["error"] = "pinned_endpoint_rejected";
        return failure;
    }
    server_certificate = certificate;
    connection.instantiate();
    Error error = connection->create_host(1, NATIVE_CHANNELS);
    if (error != OK) {
        close();
        failure["ok"] = false;
        failure["error"] = "client_host_create_failed";
        return failure;
    }
    Ref<TLSOptions> tls = TLSOptions::client(server_certificate, server_name);
    error = connection->dtls_client_setup(address, tls);
    if (error != OK) {
        close();
        failure["ok"] = false;
        failure["error"] = "dtls_client_setup_failed";
        return failure;
    }
    server_peer = connection->connect_to_host(address, static_cast<int32_t>(port), NATIVE_CHANNELS);
    if (server_peer.is_null()) {
        close();
        failure["ok"] = false;
        failure["error"] = "connect_failed";
        return failure;
    }
    transport_state = "connecting";
    connect_deadline = Time::get_singleton()->get_ticks_msec() + CONNECT_TIMEOUT_MS;
    failure["ok"] = true;
    return failure;
}

Dictionary OVNativeV2Transport::reconnect_backend_session(const String &address, int64_t port,
        const String &certificate_path, const String &credential) {
    Dictionary result = connect_pinned(address, port, certificate_path);
    if (!bool(result.get("ok", false))) return result;
    if (!authenticate_backend_resume(credential)) {
        close();
        result["ok"] = false;
        result["error"] = "backend_resume_rejected";
    }
    return result;
}

Dictionary OVNativeV2Transport::reconnect_signed_session(const String &address, int64_t port,
        const String &certificate_path, const String &id, const String &token) {
    if (id.is_empty() || token.is_empty()) {
        Dictionary result;
        result["ok"] = false;
        result["error"] = "reconnect_session_missing";
        return result;
    }
    Dictionary result = connect_pinned(address, port, certificate_path);
    if (!bool(result.get("ok", false))) return result;
    session_id = id;
    session_token = token;
    authenticated = false;
    Dictionary auth;
    auth["username"] = "";
    auth["password"] = "";
    auth["session_id"] = id;
    auth["session_token"] = token;
    result["ok"] = queue_native_auth(auth);
    result["error"] = "";
    return result;
}

bool OVNativeV2Transport::send_packet(const String &kind, const Dictionary &body) {
    if (server_peer.is_null() || transport_state != "open") return false;
    Dictionary native_body = body.duplicate(true);
    if (kind != "auth") {
        native_body.erase("session_id");
        native_body.erase("session_token");
    }
    const int64_t packet_binding = kind == "auth" ? 0 : binding;
    const int64_t generation = kind == "auth" ? 0 : world_generation();
    const PackedByteArray bytes = OVNativeCodec::encode_packet(kind, native_body, packet_binding, generation);
    if (bytes.is_empty()) return false;
    const int32_t channel = kind == "input" ? kInputChannel : kControlChannel;
    if (server_peer->send(channel, bytes, ENetPacketPeer::FLAG_RELIABLE) != OK) return false;
    connection->flush();
    return true;
}

bool OVNativeV2Transport::queue_native_auth(const Dictionary &body) {
    if (authenticated || !pending_auth.is_empty()) return false;
    if (transport_state == "connecting") {
        pending_auth = body.duplicate(true);
        return true;
    }
    return send_packet("auth", body);
}

Array OVNativeV2Transport::poll() {
    Array packets;
    if (connection.is_null()) return packets;
    const int64_t now_unix = static_cast<int64_t>(Time::get_singleton()->get_unix_time_from_system());
    if (authenticated && now_unix >= expires_at) {
        transport_failure_native("session_expired", packets);
        return packets;
    }
    if (peer_state.is_valid()) peer_state->expire(Time::get_singleton()->get_ticks_usec());
    Array event = connection->service(0);
    int64_t drained = 0;
    while (!event.is_empty() && int64_t(event[0]) != ENetConnection::EVENT_NONE && drained < MAX_POLL_EVENTS) {
        ++drained;
        const int64_t type = int64_t(event[0]);
        if (type == ENetConnection::EVENT_CONNECT) {
            transport_state = "open";
            flush_auth();
        } else if (type == ENetConnection::EVENT_DISCONNECT || type == ENetConnection::EVENT_ERROR) {
            transport_failure_native("transport_disconnected", packets);
            break;
        } else if (type == ENetConnection::EVENT_RECEIVE) {
            Ref<ENetPacketPeer> source = event[1];
            const int64_t channel = event.size() > 3 ? int64_t(event[3]) : -1;
            if (source.is_valid() && source == server_peer) {
                const int64_t flags = source->get_packet_flags();
                const PackedByteArray bytes = source->get_packet();
                packets.append_array(receive_native_packet(bytes, channel, flags, Time::get_singleton()->get_ticks_usec()));
                if (connection.is_null()) break;
            }
        }
        if (drained < MAX_POLL_EVENTS && !connection.is_null()) event = connection->service(0);
    }
    if (transport_state == "connecting" && Time::get_singleton()->get_ticks_msec() >= connect_deadline)
        transport_failure_native("transport_connect_timeout", packets);
    if (!transport_error.is_empty() && transport_state != "failed") transport_failure_native(transport_error, packets);
    return packets;
}

void OVNativeV2Transport::transport_failure_native(const String &reason, Array &packets) {
    close();
    transport_state = "failed";
    transport_error = reason;
    packets.append_array(make_error(reason));
}

void OVNativeV2Transport::close() {
    close_common();
    binding = 0;
    next_sequence = 1;
    expires_at = 0;
    command_count = 0;
    action_id = 0;
    violations.clear();
    last_packet_error = "";
    overlay_pending.clear();
    world_transition_pending = false;
    resume_overlay_on_transition = false;
    if (peer_state.is_valid()) peer_state->clear(0);
    if (peer_state.is_valid()) peer_state->enable_motion_checkpoints(motion_checkpoints_enabled);
    emit_signal("context_reset", 0);
}

bool OVNativeV2Transport::authenticate(const String &username, const String &password) {
    if ((transport_state != "connecting" && transport_state != "open") || !OVNativePeerState::text_value(username, 64) || password.is_empty() || password.length() > 256) return false;
    return queue_native_auth(make_dictionary({{"username", username}, {"password", password}}));
}

bool OVNativeV2Transport::authenticate_ticket(const String &ticket) {
    if ((transport_state != "connecting" && transport_state != "open") || ticket.is_empty() || ticket.length() > 4096) return false;
    return queue_native_auth(make_dictionary({{"discord_ticket", ticket}}));
}

bool OVNativeV2Transport::valid_backend_credential(const String &value, int64_t maximum) const {
    if ((transport_state != "connecting" && transport_state != "open") || value.length() < 43 || value.length() > maximum) return false;
    for (int64_t i = 0; i < value.length(); ++i) {
        const char32_t c = value[i];
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-' || c == '_')) return false;
    }
    return true;
}

bool OVNativeV2Transport::authenticate_backend_ticket(const String &ticket) {
    if (!valid_backend_credential(ticket, 43) || ticket.length() != 43) return false;
    return queue_native_auth(make_dictionary({{"backend_ticket", ticket}}));
}

bool OVNativeV2Transport::authenticate_backend_resume(const String &credential) {
    if (!valid_backend_credential(credential, 2048)) return false;
    return queue_native_auth(make_dictionary({{"backend_resume", credential}}));
}

bool OVNativeV2Transport::accept_auth_response(const Dictionary &body) {
    if (!bool(body.get("ok", false)) || int64_t(body.get("expires_at", 0)) <= static_cast<int64_t>(Time::get_singleton()->get_unix_time_from_system())) {
        authenticated = false;
        return false;
    }
    if (binding == 0 || String(body.get("connection_binding", "")) != connection_binding()) return false;
    if (authenticated) return String(body.get("session_id", "")) == session_id && String(body.get("session_token", "")) == session_token;
    session_id = String(body.get("session_id", ""));
    session_token = String(body.get("session_token", ""));
    authenticated = !session_id.is_empty() && !session_token.is_empty();
    expires_at = int64_t(body.get("expires_at", 0));
    next_sequence = std::max<int64_t>(1, int64_t(body.get("last_input_sequence", 0)) + 1);
    return authenticated;
}

bool OVNativeV2Transport::is_authenticated() const { return authenticated; }
bool OVNativeV2Transport::uses_native_protocol() const { return true; }

bool OVNativeV2Transport::join(const String &world_id, const String &poi_id) {
    if (!authenticated || !OVNativePeerState::text_value(world_id, 128) || !OVNativePeerState::text_value(poi_id, 128, true)) return false;
    Dictionary body;
    body["session_id"] = session_id;
    body["session_token"] = session_token;
    body["world_id"] = world_id;
    body["poi_id"] = poi_id;
    OVClientIdentity::add_to(body, client_version);
    return send_packet("join", body);
}

bool OVNativeV2Transport::acknowledge_world_ready(const String &world_id, bool resume_overlay) {
    if (!authenticated || !OVNativePeerState::text_value(world_id, 128)) return false;
    if (!resume_overlay || overlay_world != world_id) {
        overlay_cursor = 0;
        overlay_pending.clear();
    }
    resume_overlay_on_transition = resume_overlay && overlay_world == world_id;
    overlay_world = world_id;
    Dictionary body;
    body["session_id"] = session_id;
    body["session_token"] = session_token;
    body["world_id"] = world_id;
    body["overlay_ack"] = overlay_cursor;
    return send_packet("world_ready", body);
}

bool OVNativeV2Transport::send_input(const Vector2 &move, const Vector2 &look, bool jump,
        const Dictionary &travel_request, const Dictionary &placement_request, bool sprint, const Array &steps) {
    return native_input(move, look, jump, travel_request, placement_request, sprint, steps, false);
}

bool OVNativeV2Transport::send_heartbeat() {
    return authenticated && native_input(Vector2(), Vector2(), false, Dictionary(), Dictionary(), false, Array(), true);
}

bool OVNativeV2Transport::native_input(const Vector2 &move, const Vector2 &look, bool jump,
        const Dictionary &travel_request, const Dictionary &placement_request, bool sprint, const Array &steps, bool heartbeat) {
    if (!authenticated || !std::isfinite(move.x) || !std::isfinite(move.y) || !std::isfinite(look.x) || !std::isfinite(look.y) ||
            binding == 0 || world_generation() == 0 || next_sequence > kMaxSequence || action_id >= kMaxSequence) return false;
    if (!travel_request.is_empty()) {
        if (!travel_request.has("world_id") || !OVNativePeerState::text_value(travel_request["world_id"], 128) ||
                !OVNativePeerState::text_value(travel_request.get("poi_id", Variant("")), 128, true) ||
                !has_only(travel_request, {"world_id", "poi_id"})) return false;
    }
    if (!valid_placement(placement_request)) return false;
    Array commands;
    if (steps.is_empty() && !heartbeat) {
        Dictionary command;
        command["duration_us"] = command_duration(command_count);
        command["move"] = Array{move.x, move.y};
        command["look"] = Array{look.x, look.y};
        command["jump"] = jump;
        command["sprint"] = sprint;
        commands.push_back(command);
    } else {
        for (int64_t i = 0; i < steps.size(); ++i) {
            if (steps[i].get_type() != Variant::DICTIONARY) return false;
            Dictionary step = steps[i];
            if (!step.has("move") || !step.has("look") || !step.has("jump")) return false;
            int64_t duration = command_duration(command_count + commands.size());
            if (step.has("duration_us")) {
                if (!OVNativePeerState::uint_value(step["duration_us"], 65535)) return false;
                duration = step["duration_us"];
            } else {
                Variant seconds = step.get("seconds", Variant());
                if (!is_number(seconds) || !std::isfinite(double(seconds)) || std::abs(double(seconds) - double(kCommandDurationUs) / 1000000.0) > 0.000001) return false;
            }
            Dictionary command;
            command["duration_us"] = duration;
            command["move"] = step["move"];
            command["look"] = step["look"];
            command["jump"] = step["jump"];
            command["sprint"] = step.get("sprint", Variant(sprint));
            if (!copy_noclip(step, command)) return false;
            commands.push_back(command);
        }
    }
    if (commands.size() > kMaxCommandsPerBatch) return false;
    int64_t elapsed_us = 0;
    for (int64_t i = 0; i < commands.size(); ++i) {
        Dictionary command = commands[i];
        if (int64_t(command["duration_us"]) != command_duration(command_count + i)) return false;
        elapsed_us += int64_t(command["duration_us"]);
    }
    if (elapsed_us > kMaxBatchDurationUs) return false;
    const int64_t sequence = next_sequence;
    Dictionary body;
    body["sequence"] = sequence;
    body["client_send_monotonic_us"] = Time::get_singleton()->get_ticks_usec();
    body["overlay_ack"] = overlay_cursor;
    body["commands"] = commands;
    if (!send_packet("input", body)) return false;
    ++next_sequence;
    command_count += commands.size();
    if (!placement_request.is_empty()) {
        Dictionary action;
        action["action_id"] = action_id + 1;
        action["after_input_sequence"] = sequence;
        action["placement_request"] = placement_request;
        if (!send_packet("action", action)) {
            fail_readiness("action_send_failed");
            return false;
        }
        ++action_id;
    }
    if (!travel_request.is_empty() && !travel(String(travel_request["world_id"]), String(travel_request.get("poi_id", Variant(""))))) {
        fail_readiness("travel_send_failed");
        return false;
    }
    return true;
}

bool OVNativeV2Transport::valid_placement(const Dictionary &request) const {
    if (request.is_empty()) return true;
    const String action = request.get("action", "");
    if (action != "place" && action != "remove") return false;
    if (!has_only(request, {"action", "kind", "placement_id", "position", "asset_id", "permission_area_id"})) return false;
    Array keys = request.keys();
    for (int64_t i = 0; i < keys.size(); ++i) {
        const String key = keys[i];
        const Variant value = request[key];
        if (key == "position") {
            if (value.get_type() != Variant::ARRAY) return false;
            Array position = value;
            if (position.size() != 3) return false;
            for (int64_t j = 0; j < 3; ++j)
                if (!is_number(position[j]) || !std::isfinite(double(position[j])) || std::abs(double(position[j])) > position_limit) return false;
        } else if (!OVNativePeerState::text_value(value, 128)) return false;
    }
    return true;
}

bool OVNativeV2Transport::travel(const String &world_id, const String &poi_id) {
    if (!authenticated || !OVNativePeerState::text_value(world_id, 128) || !OVNativePeerState::text_value(poi_id, 128, true)) return false;
    Dictionary body;
    body["session_id"] = session_id;
    body["session_token"] = session_token;
    body["world_id"] = world_id;
    body["poi_id"] = poi_id;
    body["after_input_sequence"] = next_sequence - 1;
    OVClientIdentity::add_to(body, client_version);
    const bool sent = send_packet("travel", body);
    if (sent) {
        world_transition_pending = true;
        emit_signal("context_reset", world_generation());
    }
    return sent;
}

bool OVNativeV2Transport::send_chat(const String &text, const String &channel) {
    if (!authenticated) return false;
    Dictionary body;
    body["session_id"] = session_id;
    body["session_token"] = session_token;
    body["channel"] = channel;
    body["text"] = text;
    return send_packet("chat_send", body);
}

bool OVNativeV2Transport::send_io_command(const String &object_id, const String &verb, const Variant &value) {
    if (!authenticated || object_id.is_empty() || verb.is_empty()) return false;
    Dictionary body;
    body["session_id"] = session_id;
    body["session_token"] = session_token;
    body["object_id"] = object_id;
    body["verb"] = verb;
    if (value.get_type() != Variant::NIL) {
        body["value"] = value;
    }
    return send_packet("io_command", body);
}

bool OVNativeV2Transport::send_graph_patch(const String &graph_id, int64_t base_version, const Array &ops, const String &object_id) {
    if (!authenticated || graph_id.is_empty() || base_version < 0) return false;
    Dictionary body;
    body["session_id"] = session_id;
    body["session_token"] = session_token;
    body["id"] = graph_id;
    body["base_version"] = base_version;
    body["ops"] = ops;
    if (!object_id.is_empty()) {
        body["object_id"] = object_id;
    }
    return send_packet("graph_patch", body);
}

bool OVNativeV2Transport::acknowledge_overlay_applied(const String &world_id, int64_t through_seq) {
    if (overlay_pending.is_empty() || world_id != overlay_world || through_seq != int64_t(overlay_pending.get("through_seq", -1))) return false;
    overlay_cursor = through_seq;
    overlay_pending.clear();
    return true;
}

bool OVNativeV2Transport::set_world_position_limit(double limit) {
    if (!std::isfinite(limit) || limit <= 0.0 || authenticated) return false;
    if (peer_state.is_null()) peer_state.instantiate();
    position_limit = limit;
    return peer_state->set_position_limit(limit);
}

void OVNativeV2WebSocketTransport::_bind_methods() {
    ClassDB::bind_method(D_METHOD("connect_url", "url"), &OVNativeV2WebSocketTransport::connect_url);
    ClassDB::bind_method(D_METHOD("connect_pinned", "address", "port", "certificate_path"), &OVNativeV2WebSocketTransport::connect_pinned);
    ClassDB::bind_method(D_METHOD("connect_pinned_certificate", "address", "port", "certificate", "server_name"), &OVNativeV2WebSocketTransport::connect_pinned_certificate);
    ClassDB::bind_method(D_METHOD("reconnect_url", "url", "session_id", "session_token"), &OVNativeV2WebSocketTransport::reconnect_url);
    ClassDB::bind_method(D_METHOD("poll"), &OVNativeV2WebSocketTransport::poll);
    ClassDB::bind_method(D_METHOD("accept_auth_response", "body"), &OVNativeV2WebSocketTransport::accept_auth_response);
    ClassDB::bind_method(D_METHOD("send_input", "move", "look", "jump", "travel_request", "placement_request", "sprint", "steps"), &OVNativeV2WebSocketTransport::send_input, DEFVAL(Dictionary()), DEFVAL(Dictionary()), DEFVAL(false), DEFVAL(Array()));
    ClassDB::bind_method(D_METHOD("close"), &OVNativeV2WebSocketTransport::close);
}

Dictionary OVNativeV2WebSocketTransport::connect_url(const String &url) {
    close();
    bool local = false;
    if (url.begins_with("ws://")) {
        const int64_t authority_start = 5;
        int64_t authority_end = url.length();
        for (const String delimiter : {String("/"), String("?"), String("#")}) {
            const int64_t at = url.find(delimiter, authority_start);
            if (at >= 0 && at < authority_end) authority_end = at;
        }
        String authority = url.substr(authority_start, authority_end - authority_start);
        const int64_t fragment = url.find("#", authority_start);
        const int64_t path_at = url.find("/", authority_start);
        const bool path_shape = path_at < 0 || (path_at == authority_end && fragment < 0);
        if (!authority.contains("@") && fragment < 0 && path_shape) {
            const int64_t colon = authority.rfind(":");
            String host = colon < 0 ? authority : authority.substr(0, colon);
            local = host == "127.0.0.1" || host == "localhost" || host == "[::1]";
            if (local && colon >= 0) {
                String port = authority.substr(colon + 1);
                local = !port.is_empty();
                for (int64_t i = 0; i < port.length(); ++i) {
                    const char32_t digit = port[i];
                    local = local && digit >= '0' && digit <= '9';
                }
                const int64_t port_number = port.to_int();
                local = local && port_number >= 1 && port_number <= 65535;
            }
        }
    }
    if (!url.begins_with("wss://") && !local) {
        Dictionary result; result["ok"] = false; result["error"] = "secure_websocket_required"; return result;
    }
    socket.instantiate();
    socket->set_inbound_buffer_size(native_core::protocol::max_packet_bytes * 4);
    socket->set_outbound_buffer_size(native_core::protocol::max_packet_bytes * 4);
    socket->set_max_queued_packets(MAX_POLL_EVENTS);
    if (socket->connect_to_url(url) != OK) {
        close();
        Dictionary result; result["ok"] = false; result["error"] = "websocket_connect_failed"; return result;
    }
    transport_state = "connecting";
    connect_deadline = Time::get_singleton()->get_ticks_msec() + CONNECT_TIMEOUT_MS;
    Dictionary result; result["ok"] = true; return result;
}

Dictionary OVNativeV2WebSocketTransport::connect_pinned(const String &, int64_t, const String &) {
    Dictionary result; result["ok"] = false; result["error"] = "use_connect_url_with_platform_tls"; return result;
}

Dictionary OVNativeV2WebSocketTransport::connect_pinned_certificate(const String &, int64_t,
        const Ref<X509Certificate> &, const String &) {
    Dictionary result; result["ok"] = false; result["error"] = "use_connect_url_with_platform_tls"; return result;
}

Dictionary OVNativeV2WebSocketTransport::reconnect_url(const String &url, const String &id, const String &token) {
    if (id.is_empty() || token.is_empty()) {
        Dictionary result; result["ok"] = false; result["error"] = "reconnect_session_missing"; return result;
    }
    Dictionary result = connect_url(url);
    if (!bool(result.get("ok", false))) return result;
    session_id = id; session_token = token;
    Dictionary auth; auth["username"] = ""; auth["password"] = ""; auth["session_id"] = id; auth["session_token"] = token;
    result["ok"] = queue_native_auth(auth);
    return result;
}

bool OVNativeV2WebSocketTransport::send_packet(const String &kind, const Dictionary &body) {
    if (socket.is_null() || transport_state != "open") return false;
    Dictionary json_body = body.duplicate(true);
    if (kind != "auth") json_body["world_generation"] = world_generation();
    PackedByteArray bytes = OVLegacyProtocol::encode_packet(kind, json_body);
    return !bytes.is_empty() && socket->send(bytes, WebSocketPeer::WRITE_MODE_BINARY) == OK;
}

bool OVNativeV2WebSocketTransport::accept_json_context(const Dictionary &decoded) {
    if (String(decoded.get("type", "")) != "response" || decoded.get("body", Variant()).get_type() != Variant::DICTIONARY) return false;
    Dictionary outer = decoded["body"];
    Variant payload_value = outer.get("body", Variant());
    if (payload_value.get_type() != Variant::DICTIONARY) return false;
    Dictionary payload = payload_value;
    Variant raw_generation = payload.get("world_generation", Variant(0));
    if (!is_number(raw_generation) || !std::isfinite(double(raw_generation)) || std::floor(double(raw_generation)) != double(raw_generation) || double(raw_generation) < 0 || double(raw_generation) > kMaxBinding) return false;
    const int64_t next_generation = int64_t(raw_generation);
    if (next_generation < world_generation()) return false;
    const String kind = outer.get("kind", "");
    if (next_generation > world_generation()) {
        if (kind != "join_response" && kind != "travel_response" && kind != "world_ready_response" && kind != "world_state") return false;
        if (kind != "world_state" && !bool(payload.get("ok", false))) return false;
        if (kind == "world_state") {
            if (peer_state.is_null()) peer_state.instantiate();
            Ref<OVNativePeerState> candidate; candidate.instantiate(); candidate->clear(next_generation);
            candidate->enable_motion_checkpoints(motion_checkpoints_enabled);
            if (!candidate->valid_world(payload)) return false;
        }
        reset_world(next_generation);
    }
    if (kind == "world_state") {
        if (peer_state.is_null()) peer_state.instantiate();
        Dictionary admission = peer_state->receive("world_state", payload, Time::get_singleton()->get_ticks_usec());
        if (!bool(admission.get("ok", false))) return false;
        overlay_world = String(payload.get("world_id", ""));
    }
    if (kind == "snapshot" && world_generation() > 0 && next_generation != world_generation()) return false;
    if (kind == "snapshot" && !world_transition_pending && peer_state.is_valid()) {
        const String world_id = payload.get("world_id", "");
        Dictionary known_world = peer_state->get_world();
        if (!known_world.is_empty() && String(known_world.get("world_id", "")) != world_id) return false;
    }
    if ((kind == "join_response" || kind == "travel_response" || kind == "world_ready_response") && bool(payload.get("ok", false))) {
        if (payload.has("world_id") && !OVNativePeerState::text_value(payload["world_id"], 128)) return false;
        if (motion_checkpoints_enabled && payload.has("motion_revision") &&
                (!OVLegacyProtocol::motion_identity_error(payload, connection_binding(), next_generation).is_empty() ||
                 !OVNativePeerState::text_value(payload.get("world_id", Variant()), 128))) return false;
        if (payload.has("world_id") && peer_state.is_valid()) {
            Dictionary next_world; next_world["world_id"] = payload["world_id"];
            // JSON compatibility snapshots do not carry the native-v2 roster fields.
            peer_state->clear(next_generation);
            peer_state->enable_motion_checkpoints(motion_checkpoints_enabled);
            peer_state->set_motion_session_epoch(binding > 0 ? connection_binding() : String());
            overlay_world = payload["world_id"];
        }
        world_transition_pending = false;
    }
    if (kind == "reward_committed" && !valid_reward_receipt(payload, true)) return false;
    if (kind == "snapshot" && motion_checkpoints_enabled && !bool(payload.get("overlay_only", false)) && !accepts_motion_snapshot(payload)) return false;
    return true;
}

Array OVNativeV2WebSocketTransport::poll() {
    Array packets;
    if (socket.is_null()) return packets;
    if (authenticated && static_cast<int64_t>(Time::get_singleton()->get_unix_time_from_system()) >= expires_at) {
        transport_failure_native("session_expired", packets); return packets;
    }
    socket->poll();
    const WebSocketPeer::State state = socket->get_ready_state();
    if (state == WebSocketPeer::STATE_OPEN) {
        transport_state = "open";
        flush_auth();
        for (int64_t i = 0; i < MAX_POLL_EVENTS && socket->get_available_packet_count() > 0; ++i) {
            Dictionary decoded = OVLegacyProtocol::decode_packet(socket->get_packet());
            if (!bool(decoded.get("ok", false)) || !accept_json_context(decoded)) continue;
            Dictionary outer = decoded["body"];
            const String kind = outer.get("kind", "");
            if (kind == "reward_committed") emit_signal("reward_committed", Dictionary(outer["body"]).duplicate(true));
            if (kind == "chat_message" || kind == "request_rejected") emit_chat_event(decoded);
            packets.push_back(decoded);
        }
    } else if (state == WebSocketPeer::STATE_CLOSED || state == WebSocketPeer::STATE_CLOSING) {
        transport_failure_native("websocket_disconnected", packets);
    } else if (Time::get_singleton()->get_ticks_msec() >= connect_deadline) {
        transport_failure_native("transport_connect_timeout", packets);
    }
    if (!transport_error.is_empty() && transport_state != "failed") transport_failure_native(transport_error, packets);
    return packets;
}

bool OVNativeV2WebSocketTransport::accept_auth_response(const Dictionary &body) {
    if (!bool(body.get("ok", false))) return OVNativeV2Transport::accept_auth_response(body);
    String encoded = body.get("connection_binding", "");
    if (encoded.length() != 16) return false;
    int64_t parsed = 0;
    for (int64_t i = 0; i < encoded.length(); ++i) {
        const char32_t c = encoded[i];
        int digit = c >= '0' && c <= '9' ? c - '0' : (c >= 'a' && c <= 'f' ? c - 'a' + 10 : (c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1));
        if (digit < 0) return false;
        parsed = (parsed << 4) | digit;
    }
    binding = parsed;
    if (peer_state.is_valid()) peer_state->set_motion_session_epoch(connection_binding());
    return OVNativeV2Transport::accept_auth_response(body);
}

bool OVNativeV2WebSocketTransport::send_input(const Vector2 &move, const Vector2 &look, bool jump,
        const Dictionary &travel_request, const Dictionary &placement_request, bool sprint, const Array &steps) {
    if (!authenticated || !std::isfinite(move.x) || !std::isfinite(move.y) || !std::isfinite(look.x) || !std::isfinite(look.y) ||
            next_sequence > kMaxSequence || !valid_placement(placement_request) ||
            (!travel_request.is_empty() && (!travel_request.has("world_id") || !OVNativePeerState::text_value(travel_request["world_id"], 128) ||
                    !OVNativePeerState::text_value(travel_request.get("poi_id", Variant("")), 128, true) || !has_only(travel_request, {"world_id", "poi_id"})))) return false;
    Array json_steps;
    if (steps.is_empty()) {
        Dictionary step;
        step["move"] = Array{move.x, move.y};
        step["look"] = Array{look.x, look.y};
        step["jump"] = jump;
        step["sprint"] = sprint;
        step["seconds"] = 0.032;
        step["duration_us"] = kCommandDurationUs;
        json_steps.push_back(step);
    } else {
        if (steps.size() > kMaxCommandsPerBatch) return false;
        for (int64_t i = 0; i < steps.size(); ++i) {
            if (steps[i].get_type() != Variant::DICTIONARY) return false;
            Dictionary source = steps[i];
            if (!source.has("move") || !source.has("look") || !source.has("jump")) return false;
            const int64_t duration = int64_t(source.get("duration_us", Variant(kCommandDurationUs)));
            if (duration != kCommandDurationUs) return false;
            if (source.has("seconds") && (!is_number(source["seconds"]) || !std::isfinite(double(source["seconds"])) || std::abs(double(source["seconds"]) - 0.032) > 0.000001)) return false;
            Dictionary step;
            step["move"] = source["move"];
            step["look"] = source["look"];
            step["jump"] = source["jump"];
            step["sprint"] = source.get("sprint", Variant(sprint));
            step["seconds"] = 0.032;
            step["duration_us"] = duration;
            if (!copy_noclip(source, step)) return false;
            json_steps.push_back(step);
        }
    }
    Dictionary body;
    body["session_id"] = session_id;
    body["session_token"] = session_token;
    body["sequence"] = next_sequence;
    body["timestamp"] = Time::get_singleton()->get_unix_time_from_system();
    body["move"] = Array{move.x, move.y};
    body["look"] = Array{look.x, look.y};
    body["jump"] = jump;
    body["sprint"] = sprint;
    body["steps"] = json_steps;
    body["overlay_ack"] = overlay_cursor;
    body["travel_request"] = travel_request.is_empty() ? Variant() : Variant(travel_request);
    body["placement_request"] = placement_request.is_empty() ? Variant() : Variant(placement_request);
    if (!send_packet("input", body)) return false;
    ++next_sequence;
    command_count += json_steps.size();
    if (!travel_request.is_empty() && !travel(String(travel_request["world_id"]), String(travel_request.get("poi_id", Variant(""))))) {
        fail_readiness("travel_send_failed");
        return false;
    }
    return true;
}

bool OVNativeV2WebSocketTransport::send_heartbeat() {
    if (!authenticated || next_sequence > kMaxSequence) return false;
    Dictionary body;
    body["session_id"] = session_id;
    body["session_token"] = session_token;
    body["sequence"] = next_sequence;
    body["timestamp"] = Time::get_singleton()->get_unix_time_from_system();
    body["move"] = Array{0.0, 0.0};
    body["look"] = Array{0.0, 0.0};
    body["jump"] = false;
    body["sprint"] = false;
    body["steps"] = Array();
    body["overlay_ack"] = overlay_cursor;
    body["travel_request"] = Variant();
    body["placement_request"] = Variant();
    if (!send_packet("input", body)) return false;
    ++next_sequence;
    return true;
}

void OVNativeV2WebSocketTransport::close() {
    if (socket.is_valid()) socket->close();
    socket.unref();
    OVNativeV2Transport::close();
}

void OVNativeV2Transport::fail_readiness(const String &reason) {
    Array ignored;
    transport_failure_native(reason, ignored);
}

void OVNativeV2Transport::reset_world(int64_t next_generation, bool preserve_overlay) {
    if (peer_state.is_null()) peer_state.instantiate();
    peer_state->clear(next_generation);
    peer_state->enable_motion_checkpoints(motion_checkpoints_enabled);
    peer_state->set_motion_session_epoch(binding > 0 ? connection_binding() : String());
    if (!preserve_overlay) {
        overlay_world = "";
        overlay_cursor = 0;
    }
    overlay_pending.clear();
    action_id = 0;
    command_count = 0;
    world_transition_pending = false;
    resume_overlay_on_transition = false;
    emit_signal("context_reset", next_generation);
}

Array OVNativeV2Transport::receive_native_packet(const PackedByteArray &bytes, int64_t channel,
        int64_t flags, int64_t now_us) {
    if (now_us < 0) now_us = Time::get_singleton()->get_ticks_usec();
    if (peer_state.is_null()) peer_state.instantiate();
    Dictionary decoded = OVNativeCodec::decode_packet(bytes, true);
    if (!bool(decoded.get("ok", false)))
        return reject_native(String(decoded.get("error", "")) == "protocol_version_mismatch" ? "protocol_version_mismatch" : "native_decode_rejected", now_us);
    const String kind = decoded["type"];
    const bool hot_snapshot = kind == "snapshot_chunk";
    const int64_t expected_channel = hot_snapshot ? kSnapshotChannel : (kind == "input_ack" ? kInputChannel : kControlChannel);
    const int64_t expected_flags = hot_snapshot ? 0 : FLAG_RELIABLE;
    if (channel != expected_channel || flags != expected_flags) return reject_native("native_channel_rejected", now_us);
    Dictionary body = decoded["body"];
    int64_t generation = decoded["world_generation"];
    if (kind == "response" && body.get("kind", Variant()) == Variant("auth_response")) {
        Variant auth_value = body.get("body", Variant());
        if (authenticated || auth_value.get_type() != Variant::DICTIONARY)
            return reject_native("auth_response_rejected", now_us);
        Dictionary auth = auth_value;
        if (auth.get("ok", Variant()).get_type() != Variant::BOOL)
            return reject_native("auth_response_rejected", now_us);
        if (!bool(auth["ok"])) {
            if (int64_t(decoded["binding"]) != 0 || generation != 0) return reject_native("auth_failure_binding_rejected", now_us);
            Array packets; packets.push_back(decoded); return packets;
        }
        const int64_t response_binding = decoded["binding"];
        char binding_text[17]{};
        std::snprintf(binding_text, sizeof(binding_text), "%016llx", static_cast<unsigned long long>(response_binding));
        if (generation != 0 || response_binding <= 0 || String(auth.get("connection_binding", "")) != String(binding_text))
            return reject_native("auth_binding_rejected", now_us);
        if (!OVNativePeerState::text_value(auth.get("session_id", Variant()), 128) ||
                !OVNativePeerState::text_value(auth.get("session_token", Variant()), 2048) ||
                !OVNativePeerState::uint_value(auth.get("expires_at", Variant()), kMaxSafeInteger) ||
                !OVNativePeerState::uint_value(auth.get("last_input_sequence", Variant(0)), 4294967294LL))
            return reject_native("auth_fields_rejected", now_us);
        binding = response_binding;
        if (!accept_auth_response(auth)) {
            binding = 0;
            return reject_native("auth_session_rejected", now_us);
        }
        peer_state->set_motion_session_epoch(connection_binding());
        Array packets; packets.push_back(decoded); return packets;
    }
    if (!authenticated || int64_t(decoded["binding"]) != binding)
        return reject_native("connection_binding_rejected", now_us);
    const int64_t current_generation = world_generation();
    if (generation < current_generation) return Array();
    const bool is_world_response = kind == "response" &&
            (body.get("kind", Variant()) == Variant("join_response") || body.get("kind", Variant()) == Variant("travel_response") || body.get("kind", Variant()) == Variant("world_ready_response"));
    if (is_world_response) {
        Variant payload_value = body.get("body", Variant());
        if (payload_value.get_type() != Variant::DICTIONARY) return reject_native("world_response_rejected", now_us);
        Dictionary payload = payload_value;
        if (payload.get("ok", Variant()).get_type() != Variant::BOOL ||
                (bool(payload.get("ok", false)) && !OVNativePeerState::text_value(payload.get("world_id", Variant()), 128)))
            return reject_native("world_response_rejected", now_us);
        if (motion_checkpoints_enabled && bool(payload.get("ok", false)) && payload.has("motion_revision") &&
                !OVLegacyProtocol::motion_identity_error(payload, connection_binding(), generation).is_empty())
            return reject_native("motion_identity_rejected", now_us);
        if (payload.has("spawn")) {
            if (payload["spawn"].get_type() != Variant::ARRAY) return reject_native("spawn_rejected", now_us);
            Array spawn = payload["spawn"];
            if (spawn.size() != 3) return reject_native("spawn_rejected", now_us);
            for (int64_t i = 0; i < 3; ++i)
                if (!is_number(spawn[i]) || !std::isfinite(double(spawn[i])) || std::abs(double(spawn[i])) > position_limit) return reject_native("spawn_rejected", now_us);
        }
    }
    if (generation > current_generation) {
        const bool transition = kind == "world_state" || (is_world_response && bool(Dictionary(body["body"]).get("ok", false)));
        if (!transition) return reject_native("unknown_world_generation", now_us);
        String next_world;
        if (kind == "world_state") {
            Ref<OVNativePeerState> candidate;
            candidate.instantiate();
            candidate->clear(generation);
            candidate->enable_motion_checkpoints(motion_checkpoints_enabled);
            if (!candidate->valid_world(body)) return reject_native("world_state_rejected", now_us);
            next_world = body.get("world_id", "");
        } else next_world = String(Dictionary(body["body"]).get("world_id", ""));
        reset_world(generation, resume_overlay_on_transition && next_world == overlay_world);
    }
    if (world_transition_pending && (kind == "roster" || kind == "snapshot_chunk" || kind == "overlay" || kind == "input_ack")) return Array();
    if ((kind == "roster" || kind == "snapshot_chunk" || kind == "world_state" || kind == "overlay" || kind == "input_ack") && generation == 0)
        return reject_native("world_not_joined", now_us);
    if (kind == "roster" || kind == "snapshot_chunk" || kind == "world_state") {
        if (kind == "snapshot_chunk" && int64_t(body["accepted_input_seq"]) >= next_sequence)
            return reject_native("snapshot_ack_unsent_sequence", now_us);
        if (kind == "world_state" && body.get("world_ready", Variant(true)).get_type() == Variant::BOOL && !bool(body["world_ready"])) {
            if (!peer_state->valid_world(body)) return reject_native("world_state_rejected", now_us);
            reset_world(generation);
        }
        Dictionary received = peer_state->receive(kind, body, now_us);
        if (!bool(received.get("ok", false))) {
            if (kind == "roster") emit_signal("context_reset", generation);
            return reject_native(String(received.get("error", "state_rejected")), now_us);
        }
        if (kind == "world_state") overlay_world = String(body.get("world_id", ""));
        Array packets = received.get("packets", Array());
        for (int64_t packet_index = 0; packet_index < packets.size(); ++packet_index) {
            Dictionary packet = packets[packet_index];
            Dictionary outer = packet["body"];
            Dictionary snapshot = outer["body"];
            Array players = snapshot.get("players", Array());
            for (int64_t player_index = 0; player_index < players.size(); ++player_index) {
                Dictionary player = players[player_index];
                if (player.get("session_id", Variant()) == Variant(session_id) && int64_t(player.get("sequence", 0)) >= next_sequence)
                    return reject_native("actor_ack_unsent_sequence", now_us);
            }
        }
        return packets;
    }
    if (kind == "response" && body.get("kind", Variant()) == Variant("motion_checkpoint")) {
        if (!motion_checkpoints_enabled) return Array();
        Variant payload_value = body.get("body", Variant());
        if (payload_value.get_type() != Variant::DICTIONARY) return reject_native("motion_checkpoint_shape_rejected", now_us);
        Dictionary payload = payload_value;
        int64_t checkpoint_generation = payload.get("world_generation", int64_t(-1));
        if (checkpoint_generation != generation || checkpoint_generation != world_generation()) return reject_native("motion_checkpoint_generation_rejected", now_us);
        Dictionary received = peer_state->receive_motion_checkpoint(payload, now_us);
        if (!bool(received.get("ok", false))) return reject_native(String(received.get("error", "motion_checkpoint_rejected")), now_us);
        return received.get("packets", Array());
    }
    if (kind == "input_ack") {
        const int64_t sequence = body["sequence"];
        if (sequence >= next_sequence) return reject_native("ack_unsent_sequence", now_us);
        Dictionary accepted_body; accepted_body["accepted_input_sequence"] = sequence;
        Dictionary outer; outer["kind"] = "input_accepted"; outer["body"] = accepted_body;
        Dictionary packet; packet["ok"] = true; packet["type"] = "response"; packet["body"] = outer;
        Array packets; packets.push_back(packet); return packets;
    }
    if (kind == "overlay") return receive_overlay(body, now_us);
    if (kind == "response") {
        const String response_kind = body.get("kind", "");
        static const char *accepted[] = {"join_response", "travel_response", "world_ready_response", "chat_message", "request_rejected", "packet_rejected", "action_response", "placement_response", "transport_error", "reward_committed", "motion_checkpoint", "io_effect", "object_state", "io_response", "graph_patch_response", "graph_updated"};
        bool recognized = false;
        for (const char *candidate : accepted) recognized = recognized || response_kind == String(candidate);
        if (!recognized || body.get("body", Variant()).get_type() != Variant::DICTIONARY)
            return reject_native("response_kind_rejected", now_us);
        Dictionary payload = body["body"];
        if (response_kind == "motion_checkpoint") return Array();
        if (response_kind == "reward_committed") {
            if (!valid_reward_receipt(payload)) return reject_native("reward_receipt_rejected", now_us);
            emit_signal("reward_committed", payload.duplicate(true));
        }
        if (response_kind == "transport_error") {
            Array packets;
            transport_failure_native(String(payload.get("error", "authority_unavailable")), packets);
            return packets;
        }
        if (response_kind == "world_ready_response" && !bool(payload.get("ok", true))) reset_world(generation);
        if ((response_kind == "join_response" || response_kind == "travel_response" || response_kind == "world_ready_response") && bool(payload.get("ok", false)))
            overlay_world = String(payload.get("world_id", Variant(overlay_world)));
        if (response_kind == "request_rejected" && String(payload.get("request_type", "")) == "travel") world_transition_pending = false;
        if (response_kind == "chat_message") emit_chat_event(decoded);
        Array packets; packets.push_back(decoded); return packets;
    }
    return reject_native("native_opcode_rejected", now_us);
}

Array OVNativeV2Transport::reject_native(const String &reason, int64_t now_us) {
    last_packet_error = reason;
    while (!violations.is_empty() && now_us - int64_t(violations[0]) > kViolationWindowUs) violations.pop_front();
    violations.push_back(now_us);
    if (violations.size() >= kViolationLimit) {
        Array packets;
        transport_failure_native("native_peer_violations", packets);
        return packets;
    }
    return Array();
}

Array OVNativeV2Transport::receive_overlay(const Dictionary &body, int64_t now_us) {
    if (!OVNativePeerState::text_value(body.get("world_id", Variant()), 128) || body["world_id"] != Variant(overlay_world) ||
            body.get("overlay_events", Variant()).get_type() != Variant::ARRAY || body.get("overlay_cursor", Variant()).get_type() != Variant::DICTIONARY)
        return reject_native("overlay_shape_rejected", now_us);
    Dictionary cursor = body["overlay_cursor"];
    if (!cursor.has("after_seq") || !cursor.has("through_seq") || !cursor.has("head_seq") || cursor.get("complete", Variant()).get_type() != Variant::BOOL)
        return reject_native("overlay_cursor_rejected", now_us);
    for (const char *key : {"after_seq", "through_seq", "head_seq"})
        if (!OVNativePeerState::uint_value(cursor[key], kMaxSafeInteger)) return reject_native("overlay_cursor_rejected", now_us);
    const int64_t through = cursor["through_seq"];
    if (through <= overlay_cursor) return Array();
    if (int64_t(cursor["after_seq"]) != overlay_cursor || through > int64_t(cursor["head_seq"])) return reject_native("overlay_order_rejected", now_us);
    if (!overlay_pending.is_empty()) return cursor == overlay_pending ? Array() : reject_native("overlay_window_outstanding", now_us);
    int64_t previous = cursor["after_seq"];
    Array events = body["overlay_events"];
    for (int64_t i = 0; i < events.size(); ++i) {
        if (events[i].get_type() != Variant::DICTIONARY) return reject_native("overlay_event_rejected", now_us);
        Dictionary event = events[i];
        const int64_t sequence = event.get("seq", 0);
        if (!OVNativePeerState::uint_value(event.get("seq", Variant()), kMaxSafeInteger) || sequence <= previous || sequence > through ||
                (String(event.get("op", "")) != "place" && String(event.get("op", "")) != "remove") ||
                !OVNativePeerState::text_value(event.get("entry_id", event.get("object_id", Variant())), 128) ||
                String(event.get("world_id", Variant(overlay_world))) != overlay_world)
            return reject_native("overlay_event_rejected", now_us);
        if (String(event["op"]) == "place") {
            if (event.get("position", Variant()).get_type() != Variant::ARRAY) return reject_native("overlay_position_rejected", now_us);
            Array position = event["position"];
            if (position.size() != 3) return reject_native("overlay_position_rejected", now_us);
            for (int64_t j = 0; j < 3; ++j)
                if (!is_number(position[j]) || !std::isfinite(double(position[j])) || std::abs(double(position[j])) > position_limit)
                    return reject_native("overlay_position_rejected", now_us);
        }
        previous = sequence;
    }
    if (previous != through) return reject_native("overlay_through_rejected", now_us);
    overlay_pending = cursor.duplicate(true);
    Dictionary snapshot = body.duplicate(true);
    snapshot["overlay_only"] = true;
    Dictionary outer; outer["kind"] = "snapshot"; outer["body"] = snapshot;
    Dictionary packet; packet["ok"] = true; packet["type"] = "response"; packet["body"] = outer;
    Array packets; packets.push_back(packet); return packets;
}

bool OVNativeV2Transport::valid_reward_receipt(const Dictionary &receipt, bool allow_json_numbers) const {
    if (!OVNativePeerState::text_value(receipt.get("operation_id", Variant()), 64) ||
            !OVNativePeerState::text_value(receipt.get("pickup_id", Variant()), 64) ||
            receipt.get("wallet", Variant()).get_type() != Variant::DICTIONARY) return false;
    return OVNativePeerState::valid_wallet(receipt["wallet"], allow_json_numbers);
}

int64_t OVNativeV2Transport::world_generation() const { return peer_state.is_valid() ? peer_state->get_generation() : 0; }
void OVNativeV2Transport::enable_motion_checkpoints(bool enabled) {
    motion_checkpoints_enabled = enabled;
    if (peer_state.is_valid()) {
        peer_state->enable_motion_checkpoints(enabled);
        peer_state->set_motion_session_epoch(binding > 0 ? connection_binding() : String());
    }
}
bool OVNativeV2Transport::accepts_motion_snapshot(const Dictionary &body) const {
    if (!motion_checkpoints_enabled || binding <= 0 || world_generation() <= 0 || peer_state.is_null()) return false;
    if (bool(body.get("overlay_only", false))) return false;
    if (!body.has("players") && body.has("world_id")) {
        return OVLegacyProtocol::motion_identity_error(body, connection_binding(), world_generation()).is_empty() &&
                OVNativePeerState::text_value(body.get("world_id", Variant()), 128);
    }
    if (!json_uint(body.get("checkpoint_profile", Variant()), 1) || int64_t(body["checkpoint_profile"]) != 1 ||
            !OVLegacyProtocol::motion_identity_error(body, connection_binding(), world_generation()).is_empty()) return false;
    Dictionary world = peer_state->get_world();
    const String expected_world = world.is_empty() ? overlay_world : String(world.get("world_id", ""));
    if (expected_world.is_empty() || body.get("world_id", Variant()) != Variant(expected_world) ||
            body.get("collision_revision", Variant()).get_type() != Variant::STRING || String(body["collision_revision"]).is_empty()) return false;
    Variant tick = body.get("state_tick", Variant());
    if (!is_number(tick) || !std::isfinite(double(tick)) || std::floor(double(tick)) != double(tick) || double(tick) < 0.0 || double(tick) >= 9007199254740991.0 ||
            (body.has("server_tick") && body.get("state_tick", Variant()) != body.get("server_tick", Variant())) ||
            (body.has("simulation_tick") && body.get("state_tick", Variant()) != body.get("simulation_tick", Variant()))) return false;
    Variant players_value = body.get("players", Variant()); if (players_value.get_type() != Variant::ARRAY) return false;
    Array players = players_value; Dictionary roster = peer_state->get_roster();
    if (!roster.is_empty() && players.size() != roster.size()) return false;
    Dictionary seen;
    for (int64_t i = 0; i < players.size(); ++i) {
        if (players[i].get_type() != Variant::DICTIONARY) return false;
        Dictionary player = players[i];
        Variant handle = player.get("actor_handle", Variant());
        if (!json_uint(handle, 64) || int64_t(handle) == 0 || seen.has(handle) ||
                player.get("world_id", Variant()) != body.get("world_id", Variant())) return false;
        seen[handle] = true;
        if (!roster.is_empty()) {
            if (!roster.has(handle)) return false;
            Dictionary identity = roster[handle];
            for (const char *field : {"session_id", "player_id", "display_name", "skin_asset_id", "hair_asset_id", "world_id"})
                if (player.get(field, Variant()) != identity.get(field, Variant())) return false;
            if (player.get("roles", Variant()) != identity.get("roles", Variant())) return false;
        }
        auto vector_ok = [&](const Variant &value, bool bounded) {
            if (value.get_type() != Variant::ARRAY) return false;
            Array vector = value; if (vector.size() != 3) return false;
            for (int64_t axis = 0; axis < 3; ++axis) {
                if (!is_number(vector[axis]) || !std::isfinite(double(vector[axis]))) return false;
                real_t narrowed = static_cast<real_t>(double(vector[axis]));
                if (!std::isfinite(double(narrowed)) || (bounded && std::abs(double(narrowed)) > position_limit)) return false;
            }
            return true;
        };
        if (!vector_ok(player.get("position", Variant()), true) || !vector_ok(player.get("velocity", Variant()), false)) return false;
        Variant rotation_value = player.get("rotation", Variant()); if (rotation_value.get_type() != Variant::ARRAY) return false;
        Array rotation = rotation_value; if (rotation.size() != 4) return false;
        double norm = 0.0;
        for (int64_t c = 0; c < 4; ++c) {
            if (!is_number(rotation[c]) || !std::isfinite(double(rotation[c]))) return false;
            real_t narrowed = static_cast<real_t>(double(rotation[c]));
            if (!std::isfinite(double(narrowed))) return false;
            norm += double(rotation[c]) * double(rotation[c]);
        }
        if (!std::isfinite(norm) || norm < 1.0e-12 || std::abs(norm - 1.0) > 0.001 ||
                !is_number(player.get("vertical_velocity", Variant())) || !std::isfinite(double(player["vertical_velocity"])) ||
                player.get("grounded", Variant()).get_type() != Variant::BOOL ||
                !json_uint(player.get("sequence", Variant()), kMaxSequence)) return false;
        Variant contact_value = player.get("contact_state", Variant()), cursor_value = player.get("input_cursor", Variant());
        if (contact_value.get_type() != Variant::DICTIONARY || cursor_value.get_type() != Variant::DICTIONARY) return false;
        Dictionary contact = contact_value, cursor = cursor_value;
        for (const char *field : {"static_grounded", "player_grounded", "ceiling"})
            if (contact.get(field, Variant()).get_type() != Variant::BOOL) return false;
        if (contact.get("support_session_id", Variant()).get_type() != Variant::STRING ||
                !json_uint(cursor.get("sequence", Variant()), kMaxSequence) ||
                !json_uint(cursor.get("step_index", Variant()), 15) ||
                !is_number(cursor.get("seconds", Variant())) || !std::isfinite(double(cursor["seconds"])) ||
                double(cursor["seconds"]) < 0.0 || double(cursor["seconds"]) > 0.05 ||
                cursor.get("complete", Variant()).get_type() != Variant::BOOL || int64_t(cursor["sequence"]) < int64_t(player["sequence"]) ||
                (bool(cursor["complete"]) && int64_t(cursor["sequence"]) != int64_t(player["sequence"]))) return false;
    }
    return true;
}
String OVNativeV2Transport::connection_binding() const {
    char text[17]{};
    std::snprintf(text, sizeof(text), "%016llx", static_cast<unsigned long long>(binding));
    return String(text);
}
int64_t OVNativeV2Transport::last_sent_sequence() const { return next_sequence - 1; }
int64_t OVNativeV2Transport::overlay_ack() const { return overlay_cursor; }
String OVNativeV2Transport::get_last_packet_error() const { return last_packet_error; }

} // namespace godot
