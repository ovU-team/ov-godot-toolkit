#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/classes/stream_peer_tcp.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/callable.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/** Main-thread, bounded length-framed transport over one adopted TCP peer.
 *
 * A successful adopt transfers peer ownership until close or terminal failure.
 * poll() must run on the main loop: it invokes the caller's admission callback
 * synchronously while processing each complete frame, never retaining it or
 * dispatching work to another thread. The caller remains responsible for
 * loopback admission, decoding, authentication, request identity and policy.
 * Each poll allows at most 64 read steps (a header consumes one step) followed
 * by at most 64 write attempts. Any transport or admission failure closes the
 * peer and discards queued bytes; poll then returns an empty array. Releasing
 * the last reference also closes the adopted peer, even if another Ref keeps
 * the StreamPeerTCP object alive.
 */
class OVFramedStream : public RefCounted {
    GDCLASS(OVFramedStream, RefCounted)
protected:
    static void _bind_methods();

    Ref<StreamPeerTCP> peer;
    PackedByteArray incoming;
    Array writes;
    int64_t expected_length = 0;
    int64_t queued_bytes = 0;
    int64_t max_bytes = 65536;
    int64_t max_queue_bytes = 262160;
    int64_t max_queue_frames = 64;
    String failure;
    bool closed = true;

    void fail(const String &reason);
    bool peer_ready() const;

public:
    ~OVFramedStream() override;

    static constexpr int64_t DEFAULT_MAX_BYTES = 65536;
    static constexpr int64_t DEFAULT_MAX_QUEUE_BYTES = 262160;
    static constexpr int64_t DEFAULT_MAX_QUEUE_FRAMES = 64;
    static constexpr int64_t MAX_POLL_STEPS = 64;

    /** Set positive payload/queue limits; maximum frame queue count is 64.
     * Limits can be changed only while closed, preventing queue re-interpretation.
     */
    bool configure_limits(int64_t p_max_bytes = DEFAULT_MAX_BYTES,
            int64_t p_max_queue_bytes = DEFAULT_MAX_QUEUE_BYTES,
            int64_t p_max_queue_frames = DEFAULT_MAX_QUEUE_FRAMES);

    /** Adopt a peer in NONE, CONNECTING or CONNECTED state; non-null peers only.
     * Product code must perform any endpoint policy check before calling this.
     */
    bool adopt(const Ref<StreamPeerTCP> &p_peer);
    void close();
    bool is_closed() const;
    String get_failure() const;
    int64_t get_queued_bytes() const;
    int64_t get_queued_frames() const;

    /** Queue complete wire bytes: 4-byte big-endian payload length then payload. */
    bool queue_encoded_frame(const PackedByteArray &wire_bytes);

    /** Admit complete payloads synchronously; emitted frames retain read order. */
    Array poll(const Callable &admit);

    /** Snapshot the unfinished header or payload for compatibility diagnostics.
     * Returned bytes use copy-on-write storage; callers cannot alter the cursor.
     * A zero expected length means the pending bytes belong to the four-byte header.
     */
    PackedByteArray get_read_buffer() const;
    int64_t get_expected_length() const;
};

} // namespace godot
