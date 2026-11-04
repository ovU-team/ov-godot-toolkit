#include "framed_stream.hpp"

#include <godot_cpp/core/class_db.hpp>

#include <algorithm>

namespace godot {

void OVFramedStream::_bind_methods() {
    ClassDB::bind_method(D_METHOD("configure_limits", "max_bytes", "max_queue_bytes", "max_queue_frames"),
            &OVFramedStream::configure_limits, DEFVAL(DEFAULT_MAX_BYTES), DEFVAL(DEFAULT_MAX_QUEUE_BYTES),
            DEFVAL(DEFAULT_MAX_QUEUE_FRAMES));
    ClassDB::bind_method(D_METHOD("adopt", "peer"), &OVFramedStream::adopt);
    ClassDB::bind_method(D_METHOD("close"), &OVFramedStream::close);
    ClassDB::bind_method(D_METHOD("is_closed"), &OVFramedStream::is_closed);
    ClassDB::bind_method(D_METHOD("get_failure"), &OVFramedStream::get_failure);
    ClassDB::bind_method(D_METHOD("get_queued_bytes"), &OVFramedStream::get_queued_bytes);
    ClassDB::bind_method(D_METHOD("get_queued_frames"), &OVFramedStream::get_queued_frames);
    ClassDB::bind_method(D_METHOD("queue_encoded_frame", "wire_bytes"), &OVFramedStream::queue_encoded_frame);
    ClassDB::bind_method(D_METHOD("poll", "admit"), &OVFramedStream::poll);
    ClassDB::bind_method(D_METHOD("get_read_buffer"), &OVFramedStream::get_read_buffer);
    ClassDB::bind_method(D_METHOD("get_expected_length"), &OVFramedStream::get_expected_length);
}

OVFramedStream::~OVFramedStream() {
    close();
}

bool OVFramedStream::configure_limits(int64_t p_max_bytes, int64_t p_max_queue_bytes,
        int64_t p_max_queue_frames) {
    if (!closed || p_max_bytes < 1 || p_max_bytes > DEFAULT_MAX_BYTES ||
            p_max_queue_bytes < 4 || p_max_queue_frames < 1 || p_max_queue_frames > DEFAULT_MAX_QUEUE_FRAMES) {
        return false;
    }
    max_bytes = p_max_bytes;
    max_queue_bytes = p_max_queue_bytes;
    max_queue_frames = p_max_queue_frames;
    return true;
}

bool OVFramedStream::adopt(const Ref<StreamPeerTCP> &p_peer) {
    close();
    if (p_peer.is_null()) {
        failure = "invalid_peer";
        return false;
    }
    const StreamPeerTCP::Status status = p_peer->get_status();
    if (status != StreamPeerTCP::STATUS_NONE && status != StreamPeerTCP::STATUS_CONNECTING &&
            status != StreamPeerTCP::STATUS_CONNECTED) {
        failure = "invalid_peer";
        return false;
    }
    peer = p_peer;
    closed = false;
    failure = String();
    return true;
}

void OVFramedStream::close() {
    if (peer.is_valid()) {
        const StreamPeerTCP::Status status = peer->get_status();
        if (status == StreamPeerTCP::STATUS_CONNECTED || status == StreamPeerTCP::STATUS_CONNECTING) {
            peer->disconnect_from_host();
        }
    }
    peer.unref();
    incoming.clear();
    writes.clear();
    expected_length = 0;
    queued_bytes = 0;
    failure = String();
    closed = true;
}

PackedByteArray OVFramedStream::get_read_buffer() const {
    return incoming;
}

int64_t OVFramedStream::get_expected_length() const {
    return expected_length;
}

bool OVFramedStream::is_closed() const {
    return closed;
}

String OVFramedStream::get_failure() const {
    return failure;
}

int64_t OVFramedStream::get_queued_bytes() const {
    return queued_bytes;
}

int64_t OVFramedStream::get_queued_frames() const {
    return writes.size();
}

bool OVFramedStream::queue_encoded_frame(const PackedByteArray &wire_bytes) {
    if (closed || peer.is_null() || wire_bytes.size() < 5 || writes.size() >= max_queue_frames ||
            wire_bytes.size() > max_queue_bytes - queued_bytes) {
        return false;
    }
    const uint32_t length = (static_cast<uint32_t>(wire_bytes[0]) << 24) |
            (static_cast<uint32_t>(wire_bytes[1]) << 16) |
            (static_cast<uint32_t>(wire_bytes[2]) << 8) |
            static_cast<uint32_t>(wire_bytes[3]);
    if (length == 0 || length > static_cast<uint64_t>(max_bytes) ||
            static_cast<uint64_t>(wire_bytes.size() - 4) != length) {
        return false;
    }
    writes.push_back(wire_bytes);
    queued_bytes += wire_bytes.size();
    return true;
}

Array OVFramedStream::poll(const Callable &admit) {
    Array emitted;
    if (closed) {
        return emitted;
    }
    if (peer.is_null() || peer->poll() != OK || !peer_ready()) {
        fail("channel_lost");
        return emitted;
    }
    const StreamPeerTCP::Status status = peer->get_status();
    if (status == StreamPeerTCP::STATUS_CONNECTING) {
        return emitted;
    }
    if (!admit.is_valid()) {
        fail("invalid_admission");
        return emitted;
    }

    for (int64_t step = 0; step < MAX_POLL_STEPS; ++step) {
        const int64_t needed = expected_length == 0 ? 4 : expected_length;
        const int64_t available = std::min(needed - incoming.size(),
                static_cast<int64_t>(peer->get_available_bytes()));
        if (available <= 0) {
            break;
        }
        const Array result = peer->get_partial_data(available);
        if (result.size() != 2 || int64_t(result[0]) != OK ||
                result[1].get_type() != Variant::PACKED_BYTE_ARRAY) {
            fail("read_failed");
            return Array();
        }
        const PackedByteArray part = result[1];
        if (part.size() > available) {
            fail("read_failed");
            return Array();
        }
        if (part.is_empty()) {
            // A successful zero-byte read is no progress, not a channel failure.
            break;
        }
        incoming.append_array(part);
        if (incoming.size() < needed) {
            break;
        }

        if (expected_length == 0) {
            expected_length = (static_cast<int64_t>(incoming[0]) << 24) |
                    (static_cast<int64_t>(incoming[1]) << 16) |
                    (static_cast<int64_t>(incoming[2]) << 8) |
                    static_cast<int64_t>(incoming[3]);
            incoming.clear();
            if (expected_length < 1 || expected_length > max_bytes) {
                fail("frame_length");
                return Array();
            }
            continue;
        }

        const PackedByteArray payload = incoming;
        incoming.clear();
        expected_length = 0;
        const Variant decision_value = admit.call(payload);
        if (closed || peer.is_null()) {
            return Array();
        }
        if (decision_value.get_type() != Variant::DICTIONARY) {
            fail("invalid_admission");
            return Array();
        }
        const Dictionary decision = decision_value;
        const Variant ok_value = decision.get("ok", Variant());
        if (ok_value.get_type() != Variant::BOOL) {
            fail("invalid_admission");
            return Array();
        }
        if (!bool(ok_value)) {
            const Variant error_value = decision.get("error", Variant());
            const String error = error_value.get_type() == Variant::STRING ? String(error_value) : String();
            fail(error.is_empty() ? String("invalid_frame") : error);
            return Array();
        }
        const Variant emit_value = decision.get("emit", Variant());
        if (emit_value.get_type() != Variant::BOOL) {
            fail("invalid_admission");
            return Array();
        }
        if (bool(emit_value)) {
            const Variant frame_value = decision.get("frame", Variant());
            if (frame_value.get_type() != Variant::DICTIONARY) {
                fail("invalid_admission");
                return Array();
            }
            emitted.push_back(frame_value);
        }
    }

    if (!peer_ready() || peer->get_status() != StreamPeerTCP::STATUS_CONNECTED) {
        fail("channel_lost");
        return Array();
    }
    for (int64_t step = 0; step < MAX_POLL_STEPS; ++step) {
        if (writes.is_empty()) {
            break;
        }
        const PackedByteArray front = writes[0];
        const Array sent = peer->put_partial_data(front);
        if (sent.size() != 2 || int64_t(sent[0]) != OK || sent[1].get_type() != Variant::INT) {
            fail("write_failed");
            return Array();
        }
        const int64_t count = sent[1];
        if (count < 0 || count > front.size()) {
            fail("write_failed");
            return Array();
        }
        if (count == 0) {
            break;
        }
        queued_bytes -= count;
        if (count < front.size()) {
            writes[0] = front.slice(count);
            break;
        }
        writes.pop_front();
    }
    return emitted;
}

bool OVFramedStream::peer_ready() const {
    if (peer.is_null()) {
        return false;
    }
    const StreamPeerTCP::Status status = peer->get_status();
    return status == StreamPeerTCP::STATUS_CONNECTED || status == StreamPeerTCP::STATUS_CONNECTING;
}

void OVFramedStream::fail(const String &reason) {
    if (closed) {
        return;
    }
    failure = reason;
    close();
    failure = reason;
}

} // namespace godot
