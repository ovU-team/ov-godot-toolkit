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
