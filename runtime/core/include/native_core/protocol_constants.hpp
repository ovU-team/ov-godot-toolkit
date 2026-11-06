#pragma once

#include <cstdint>

/**
 * Protocol values shared by the native core, the Godot binding and consumers
 * outside Godot. This header is the only definition site: the build also emits
 * these values as protocol_constants.json (tools/native/protocol_constants_gen.cpp)
 * for the backend, so a value never has to be restated elsewhere.
 */
namespace native_core::protocol {

/// Wire format version, carried as the JSON envelope "v" and as byte 2 of every
/// native packet header; peers of another version are refused with
/// "protocol_version_mismatch" (native) or "protocol_version_or_shape_rejected"
/// (JSON). 3 adds the per-command noclip flag and fly axis to native input; the
/// native header previously carried 2 and the JSON envelope 1, so 3 is new to both.
inline constexpr std::int64_t version = 3;
inline constexpr std::int64_t motion_revision = 1;
inline constexpr const char *motion_policy = "onv.fixed-motion.v1";
/// Largest packet of any kind, in bytes.
inline constexpr std::int64_t max_packet_bytes = 16384;
/// Space an overlay-event window must leave free inside a max_packet_bytes packet.
inline constexpr std::int64_t overlay_packet_reserve_bytes = 512;
/// Largest hot-path native packet including its header, in bytes.
inline constexpr std::int64_t max_hot_packet_bytes = 352;
inline constexpr std::int64_t native_channels = 3;
/// Client input send period and the duration one input command covers.
inline constexpr std::int64_t input_interval_us = 32000;

/// Player contact box: full width (x), height (y) and depth (z) in metres; two boxes
/// overlap when their centres are closer than these sizes on every axis.
inline constexpr double player_contact_size_x = 0.42;
inline constexpr double player_contact_size_y = 1.8;
inline constexpr double player_contact_size_z = 0.42;
inline constexpr double player_contact_epsilon = 0.00001;

} // namespace native_core::protocol
