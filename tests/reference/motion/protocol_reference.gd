extends RefCounted
"""Versioned, bounded JSON envelope shared by the world catalog server and client.

server/protocol.gd (dedicated-server project) and net/sli010_protocol.gd
(exported client project) must stay byte-identical; tests enforce this because
Godot exports skip the nested res://server project.
"""

const VERSION: int = 1
const MOTION_REVISION: int = 1
const MOTION_POLICY: String = "onv.fixed-motion.v1"

## Required on gameplay messages after session admission; JSON numbers may be floats.
static func motion_identity_error(body: Dictionary, session_epoch: String, world_epoch: int) -> String:
	var revision: Variant = body.get("motion_revision")
	if not (revision is int or revision is float) or not is_finite(float(revision)) or float(revision) != float(MOTION_REVISION):
		return "motion_upgrade_required"
	if session_epoch.is_empty() or not (body.get("session_epoch") is String) or body["session_epoch"] != session_epoch:
		return "stale_motion_session"
	var epoch: Variant = body.get("world_epoch")
	if not (epoch is int or epoch is float) or not is_finite(float(epoch)) or float(epoch) != float(world_epoch):
		return "stale_motion_world"
	return ""
const MAX_PACKET_BYTES: int = 16384
const ALLOWED_TYPES: Array[String] = ["auth", "join", "world_ready", "input", "travel", "chat_send", "snapshot", "response"]
# Snapshot overlay events stream after the client's overlay cursor and never
# push an encoded packet past MAX_PACKET_BYTES; this reserve keeps headroom.
const OVERLAY_PACKET_RESERVE_BYTES: int = 512

static func encode_packet(kind: String, body: Dictionary) -> PackedByteArray:
	if not ALLOWED_TYPES.has(kind):
		return PackedByteArray()
	var bytes: PackedByteArray = JSON.stringify({"v": VERSION, "type": kind, "body": body}, "", false, true).to_utf8_buffer()
	return bytes if bytes.size() <= MAX_PACKET_BYTES else PackedByteArray()

static func encoded_size(kind: String, body: Dictionary) -> int:
	return JSON.stringify({"v": VERSION, "type": kind, "body": body}, "", false, true).to_utf8_buffer().size()

static func decode_packet(bytes: PackedByteArray) -> Dictionary:
	if bytes.is_empty() or bytes.size() > MAX_PACKET_BYTES:
		return {"ok": false, "error": "packet_size_rejected"}
	var parsed: Variant = JSON.parse_string(bytes.get_string_from_utf8())
	if not (parsed is Dictionary):
		return {"ok": false, "error": "malformed_packet"}
	var packet: Dictionary = parsed
	var body: Variant = packet.get("body")
	var kind: String = str(packet.get("type", ""))
	if int(packet.get("v", -1)) != VERSION or not ALLOWED_TYPES.has(kind) or not (body is Dictionary):
		return {"ok": false, "error": "protocol_version_or_shape_rejected"}
	return {"ok": true, "type": kind, "body": body}
