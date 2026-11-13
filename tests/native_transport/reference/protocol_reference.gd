extends RefCounted
"""Versioned, bounded JSON envelope shared by the world catalog server and client.

server/protocol.gd (dedicated-server project) and net/sli010_protocol.gd
(exported client project) must stay byte-identical; tests enforce this because
Godot exports skip the nested res://server project.
"""

const VERSION: int = 1
const NativeCodec = preload("native_codec.gd")
const NATIVE_CHANNELS: int = 3
const MAX_NATIVE_HOT_BYTES: int = 352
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
	if not NativeCodec.valid_utf8(bytes):
		return {"ok": false, "error": "malformed_packet"}
	var document: JSON = JSON.new()
	if document.parse(bytes.get_string_from_utf8()) != OK:
		return {"ok": false, "error": "malformed_packet"}
	var parsed: Variant = document.data
	if not (parsed is Dictionary):
		return {"ok": false, "error": "malformed_packet"}
	var packet: Dictionary = parsed
	var body: Variant = packet.get("body")
	var kind: String = str(packet.get("type", ""))
	if int(packet.get("v", -1)) != VERSION or not ALLOWED_TYPES.has(kind) or not (body is Dictionary):
		return {"ok": false, "error": "protocol_version_or_shape_rejected"}
	return {"ok": true, "type": kind, "body": body}

static func encode_native_packet(kind: String, body: Dictionary, binding: int, world_generation: int) -> PackedByteArray:
	return NativeCodec.encode_packet(kind, body, binding, world_generation)

static func decode_native_packet(bytes: PackedByteArray, from_server: bool) -> Dictionary:
	return NativeCodec.decode_packet(bytes, from_server)
