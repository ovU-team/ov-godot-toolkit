extends SceneTree

const MARKER: String = "NATIVE_V2_CODEC_ADMISSION_FIXTURE_COMPLETE"
var checks: int = 0
var failures: Array[String] = []

func _initialize() -> void:
	if not ClassDB.class_exists("OVNativeV2Transport"):
		_fail("OVNativeV2Transport is not registered")
		_finish()
		return
	var client: Object = ClassDB.instantiate("OVNativeV2Transport")
	_check(not client.is_authenticated(), "native-v2 transport starts unauthenticated")
	_check(client.uses_native_protocol(), "native-v2 lineage is explicit")
	_check(not client.send_input(Vector2.ZERO, Vector2.ZERO, false), "input is blocked before session authentication")
	var malformed: PackedByteArray = PackedByteArray([79, 78, 2, 255])
	_check(client.receive_native_packet(malformed, 0, 1, 1000000).is_empty(), "malformed native opcode is rejected")
	_check(client.get_last_packet_error() == "native_decode_rejected", "malformed packet records rejection reason")
	var response: Dictionary = {"kind": "ordinary_response", "body": {}}
	var packet: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "response", response, 0, 0)
	var decoded: Dictionary = ClassDB.class_call_static("OVNativeCodec", "decode_packet", packet, true)
	_check(decoded.get("ok", false) and decoded.get("type") == "response", "native response fixture encodes and decodes")
	_check(client.receive_native_packet(packet, 0, 1, 1000001).is_empty(), "unauthenticated response is rejected")
	_check(client.get_last_packet_error() == "connection_binding_rejected", "binding rejection is explicit")
	var wrong_channel: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "input_ack", {"sequence": 0}, 8, 2)
	_check(client.receive_native_packet(wrong_channel, 0, 1, 1000002).is_empty(), "ack on wrong channel is rejected")
	_check(client.get_last_packet_error() == "native_channel_rejected", "channel rejection is explicit")
	for move: Array in [[1.0, 1.0], [-1.0, 1.0], [0.0, -1.0]]:
		var diagonal: Dictionary = _input_packet(move)
		_check(diagonal.get("ok", false), "codec decodes per-axis move %s" % [move])
	for move: Array in [[1.0001, 0.0], [1.0, -1.0001], [NAN, 0.0]]:
		_check(not _input_packet(move).get("ok", false), "codec rejects move %s" % [move])
	_check_noclip_commands()
	_check_interaction_and_graph_packets()
	_check_protocol_version(client)
	client.close()
	_check(client.get_transport_state() == "closed", "close returns transport to closed state")
	_finish()

## Protects: native input carries development noclip per command in the flag
## byte (bit 2 noclip, bit 3 fly up, bit 4 fly down, fly only with noclip) with
## no extra bytes, so 16 flying commands still fit a hot packet; every other
## combination or value is refused on encode and decode, and an ordinary
## command keeps its five keys.
## Truth: hand-derived wire layout: 20-byte header, then sequence (4),
## monotonic time (8), overlay ack (8), command count (1), and per command
## duration (2), move (8), look (8), flags (1), so the first command's flag
## byte is byte 59; the hot-packet limit is 352 bytes. Noclip has no 2015
## counterpart (recorded ovU development deviation).
func _check_noclip_commands() -> void:
	var plain: Dictionary = _input_command({})
	var decoded_plain: Dictionary = _decode_input(_encode_input([plain]))
	_check(decoded_plain.get("ok", false) and decoded_plain["body"]["commands"][0].keys().size() == 5, "ordinary command keeps its five keys")
	for case: Array in [[1, 12], [-1, 20], [0, 4]]:
		var command: Dictionary = _input_command({"noclip": true, "fly": case[0]})
		var packet: PackedByteArray = _encode_input([command])
		_check(packet.size() == 60 and packet[59] == case[1], "noclip fly %d encodes flag byte %d in a 60-byte packet: %s" % [case[0], case[1], packet.slice(56)])
		var decoded: Dictionary = _decode_input(packet)
		_check(decoded.get("ok", false) and decoded["body"]["commands"][0] == command, "noclip fly %d round-trips" % case[0])
	var flying: Array = []
	for _index: int in 16:
		flying.append(_input_command({"noclip": true, "fly": 1}))
	_check(_encode_input(flying).size() == 345, "sixteen flying commands fit a hot packet")
	for fields: Dictionary in [{"fly": 1}, {"noclip": false, "fly": 0}, {"noclip": true, "fly": 2}, {"noclip": true, "fly": 0.5}, {"noclip": true}, {"noclip": 1, "fly": 0}]:
		_check(_encode_input([_input_command(fields)]).is_empty(), "codec refuses noclip fields %s" % [fields])
	var valid: PackedByteArray = _encode_input([plain])
	for flags: int in [8, 16, 4 | 8 | 16, 32]:
		var tampered: PackedByteArray = valid.duplicate()
		tampered[59] = flags
		_check(not _decode_input(tampered).get("ok", false), "decoder refuses flag byte %d" % flags)

## Protects: packets carry the protocol version and a peer of another version
## is refused with an explicit reason on both the codec and the transport.
## Truth: byte 2 of the 20-byte native header is the version; protocol 3 adds
## the noclip input fields (the native header previously carried 2).
func _check_protocol_version(client: Object) -> void:
	var packet: PackedByteArray = _encode_input([_input_command({})])
	_check(packet[2] == 3 and OVLegacyProtocol.VERSION == 3, "packets carry protocol version 3")
	packet[2] = 2
	_check(_decode_input(packet).get("error", "") == "protocol_version_mismatch", "codec names a version mismatch")
	var response: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "response", {"kind": "ordinary_response", "body": {}}, 0, 0)
	response[2] = 2
	_check(client.receive_native_packet(response, 0, 1, 1000003).is_empty() and client.get_last_packet_error() == "protocol_version_mismatch", "transport names a version mismatch")

## Protects: native DTLS codec encodes/decodes `io_command` (opcode 11) and `graph_patch` (opcode 12), and
## `OVNativeV2Transport.receive_native_packet` admits authoritative `io_effect`, `object_state`, `io_response`,
## `graph_patch_response`, and `graph_updated` response envelopes with full parity against WebSocket.
## Truth: opcodes 1..10 and 16..18 are preserved in `ov_native_codec.cpp`, opcodes 11 and 12 carry client-to-server
## interaction commands and behaviour graph patches, and server responses arrive inside the `response` envelope.
func _check_interaction_and_graph_packets() -> void:
	var io_body: Dictionary = {
		"session_id": "s1",
		"session_token": "t1",
		"object_id": "cannon_1",
		"verb": "ride",
		"value": 1,
	}
	var io_bytes: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "io_command", io_body, 0x1234, 2)
	_check(not io_bytes.is_empty() and io_bytes[3] == 11, "io_command encodes with opcode 11")
	var io_dec: Dictionary = ClassDB.class_call_static("OVNativeCodec", "decode_packet", io_bytes, false)
	_check(io_dec.get("ok", false) and io_dec.get("type") == "io_command" and io_dec["body"]["verb"] == "ride" and int(io_dec["body"]["value"]) == 1, "io_command round-trips cleanly")
	_check(not ClassDB.class_call_static("OVNativeCodec", "decode_packet", io_bytes, true).get("ok", false), "io_command is rejected as a server-originated packet")

	var patch_body: Dictionary = {
		"session_id": "s1",
		"session_token": "t1",
		"id": "pu_1",
		"object_id": "pu_1",
		"base_version": 1,
		"ops": [{"op": "set_var", "name": "powerupData", "value": "SpeedBoostPowerup"}],
	}
	var patch_bytes: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "graph_patch", patch_body, 0x1234, 2)
	_check(not patch_bytes.is_empty() and patch_bytes[3] == 12, "graph_patch encodes with opcode 12")
	var patch_dec: Dictionary = ClassDB.class_call_static("OVNativeCodec", "decode_packet", patch_bytes, false)
	_check(patch_dec.get("ok", false) and patch_dec.get("type") == "graph_patch" and patch_dec["body"]["id"] == "pu_1", "graph_patch round-trips cleanly")

	# Authenticate a fresh native-v2 transport and verify all 5 interaction/graph server response kinds are admitted.
	var transport: Object = ClassDB.instantiate("OVNativeV2Transport")
	var auth_body: Dictionary = {
		"kind": "auth_response",
		"body": {
			"ok": true,
			"session_id": "s1",
			"session_token": "t1",
			"connection_binding": "0000000000001234",
			"expires_at": int(Time.get_unix_time_from_system()) + 600,
			"last_input_sequence": 0,
		},
	}
	var auth_bytes: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "response", auth_body, 0x1234, 0)
	var auth_res: Array = transport.receive_native_packet(auth_bytes, 0, 1, 2000000)
	_check(auth_res.size() == 1 and transport.is_authenticated(), "fixture transport authenticates for interaction response checks")

	for kind: String in ["io_effect", "object_state", "io_response", "graph_patch_response", "graph_updated"]:
		var env: Dictionary = {"kind": kind, "body": {"ok": true, "object_id": "pu_1"}}
		var resp_bytes: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "response", env, 0x1234, 0)
		var out: Array = transport.receive_native_packet(resp_bytes, 0, 1, 2000010)
		_check(out.size() == 1 and out[0]["body"]["kind"] == kind, "native transport admits %s response" % kind)
	transport.close()

func _input_command(fields: Dictionary) -> Dictionary:
	var command: Dictionary = {"duration_us": 32000, "move": [0.0, 1.0], "look": [0.25, 0.0], "jump": false, "sprint": false}
	command.merge(fields, true)
	return command

func _encode_input(commands: Array) -> PackedByteArray:
	var body: Dictionary = {"sequence": 0, "client_send_monotonic_us": 1, "overlay_ack": 0, "commands": commands}
	return ClassDB.class_call_static("OVNativeCodec", "encode_packet", "input", body, 1, 1)

func _decode_input(packet: PackedByteArray) -> Dictionary:
	if packet.is_empty():
		return {"ok": false}
	return ClassDB.class_call_static("OVNativeCodec", "decode_packet", packet, false)

func _input_packet(move: Array) -> Dictionary:
	var body: Dictionary = {"sequence": 0, "client_send_monotonic_us": 1, "overlay_ack": 0, "commands": [{"duration_us": 32000, "move": move, "look": [0.0, 0.0], "jump": false, "sprint": false}]}
	var packet: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "input", body, 1, 1)
	if packet.is_empty():
		return {"ok": false}
	return ClassDB.class_call_static("OVNativeCodec", "decode_packet", packet, false)

func _check(ok: bool, label: String) -> void:
	checks += 1
	if not ok:
		_fail(label)

func _fail(message: String) -> void:
	failures.append(message)

func _finish() -> void:
	var ok: bool = failures.is_empty()
	print(JSON.stringify({"fixture": "native_v2_codec_admission", "ok": ok, "checks": checks, "failures": failures, "marker": MARKER}))
	quit(0 if ok else 1)
