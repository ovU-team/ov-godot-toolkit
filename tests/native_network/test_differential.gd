extends SceneTree

var failures: int = 0
var native_legacy: Object
var native_codec: Object

## Run with OV_PROTOCOL_REFERENCE_DIR set to a temporary directory containing
## unmodified sli010_protocol.gd and native_codec.gd reference fixtures from the
## client backend; skips when it is unset.
func _initialize() -> void:
	var reference_root: String = OS.get_environment("OV_PROTOCOL_REFERENCE_DIR")
	if reference_root.is_empty():
		print("SKIP: set OV_PROTOCOL_REFERENCE_DIR to a directory with the client backend's sli010_protocol.gd and native_codec.gd")
		quit(0)
		return
	var legacy: Script = load(reference_root.path_join("sli010_protocol.gd"))
	var native: Script = load(reference_root.path_join("native_codec.gd"))
	if legacy == null or native == null:
		push_error("protocol reference fixtures could not be loaded")
		quit(2)
		return
	if not ClassDB.class_exists("OVLegacyProtocol") or not ClassDB.class_exists("OVNativeCodec"):
		push_error("native protocol classes are not registered in the loaded extension")
		quit(2)
		return
	native_legacy = ClassDB.instantiate("OVLegacyProtocol")
	native_codec = ClassDB.instantiate("OVNativeCodec")
	_test_json(legacy)
	_test_native(native)
	if failures == 0:
		print("NATIVE_PROTOCOL_DIFFERENTIAL_OK")
	quit(1 if failures > 0 else 0)

func _test_json(reference: Script) -> void:
	var valid_body: Dictionary = {"user": "Alyssa", "nested": [1, true, null, "世界"]}
	for kind: String in ["auth", "join", "world_ready", "input", "travel", "chat_send", "snapshot", "response"]:
		var expected: PackedByteArray = reference.encode_packet(kind, valid_body)
		var actual: PackedByteArray = native_legacy.call("encode_packet", kind, valid_body)
		_assert(actual == expected, "JSON encoding differs for " + kind)
		_assert(native_legacy.call("encoded_size", kind, valid_body) == reference.encoded_size(kind, valid_body), "JSON size differs for " + kind)
		_assert(native_legacy.call("decode_packet", expected) == reference.decode_packet(expected), "JSON decode differs for " + kind)
	_assert(native_legacy.call("encode_packet", "unknown", {}) == PackedByteArray(), "unknown JSON kind accepted")
	for bytes: PackedByteArray in [PackedByteArray(), PackedByteArray([0xff]), PackedByteArray([123, 34, 120, 34, 58, 125]), PackedByteArray([123, 34, 118, 34, 58, 50, 125])]:
		_assert(native_legacy.call("decode_packet", bytes) == reference.decode_packet(bytes), "malformed JSON behavior differs")
	var identity: Dictionary = {"motion_revision": 1, "session_epoch": "session-a", "world_epoch": 7}
	for session: String in ["session-a", "session-b", ""]:
		for world: int in [7, 8]:
			_assert(native_legacy.call("motion_identity_error", identity, session, world) == reference.motion_identity_error(identity, session, world), "motion identity result differs")
	for bad_identity: Dictionary in [{}, {"motion_revision": 2, "session_epoch": "session-a", "world_epoch": 7}, {"motion_revision": 1, "session_epoch": "session-b", "world_epoch": 7}, {"motion_revision": 1, "session_epoch": "session-a", "world_epoch": 8}]:
		_assert(native_legacy.call("motion_identity_error", bad_identity, "session-a", 7) == reference.motion_identity_error(bad_identity, "session-a", 7), "invalid identity was accepted differently")

func _test_native(reference: Script) -> void:
	var input_body: Dictionary = {"sequence": 4, "client_send_monotonic_us": 1234, "overlay_ack": 8, "commands": [{"duration_us": 16000, "move": [0.5, -0.5], "look": [0.25, 1.0], "jump": true, "sprint": false}]}
	var snapshot: Dictionary = {"snapshot_id": 2, "simulation_tick": 90, "simulation_time_us": 1500000, "roster_revision": 3, "accepted_input_seq": 4, "total_actor_count": 1, "chunk_index": 0, "chunk_count": 1, "world_ready": true, "actors": [{"actor_handle": 5, "position": [1.0, 2.0, 3.0], "yaw_radians": 0.5, "velocity": [0.1, 0.2, 0.3], "accepted_input_seq": 4, "state_flags": 1, "animation": 2}]}
	var packets: Array[Dictionary] = [
		{"type": "auth", "body": {"ticket": "t", "nested": [1, true, null, -2, -0.5]} , "binding": 0, "generation": 0, "from_server": false},
		{"type": "input", "body": input_body, "binding": 71, "generation": 9, "from_server": false},
		{"type": "input_ack", "body": {"sequence": 4}, "binding": 71, "generation": 9, "from_server": true},
		{"type": "snapshot_chunk", "body": snapshot, "binding": 71, "generation": 9, "from_server": true},
	]
	for packet: Dictionary in packets:
		var expected: PackedByteArray = reference.encode_packet(packet.type, packet.body, packet.binding, packet.generation)
		var actual: PackedByteArray = native_codec.call("encode_packet", packet.type, packet.body, packet.binding, packet.generation)
		_assert(actual == expected, "binary encoding differs for " + packet.type)
		_assert(native_codec.call("decode_packet", expected, packet.from_server) == reference.decode_packet(expected, packet.from_server), "binary decode differs for " + packet.type)
	for invalid: Dictionary in [
		{"type": "input", "body": {"sequence": 1, "client_send_monotonic_us": 1, "overlay_ack": 0, "commands": [{"duration_us": 1, "move": [1.0, 1.0], "look": [0.0, 0.0], "jump": false, "sprint": false}]}, "binding": 71, "generation": 9},
		{"type": "snapshot_chunk", "body": snapshot, "binding": 0, "generation": 9},
	]:
		_assert(native_codec.call("encode_packet", invalid.type, invalid.body, invalid.binding, invalid.generation) == reference.encode_packet(invalid.type, invalid.body, invalid.binding, invalid.generation), "binary validation differs")
	for packet: Dictionary in packets:
		var bytes: PackedByteArray = reference.encode_packet(packet.type, packet.body, packet.binding, packet.generation)
		for cut: int in [0, 1, 19, bytes.size() - 1]:
			var truncated: PackedByteArray = bytes.slice(0, cut)
			_assert(native_codec.call("decode_packet", truncated, packet.from_server) == reference.decode_packet(truncated, packet.from_server), "truncated binary rejection differs")
	var malformed: PackedByteArray = reference.encode_packet("auth", {"text": "x"}, 0, 0)
	malformed[malformed.size() - 1] = 255
	_assert(native_codec.call("decode_packet", malformed, false) == reference.decode_packet(malformed, false), "invalid UTF-8 behavior differs")
	var bad_header: PackedByteArray = reference.encode_packet("auth", {}, 0, 0)
	bad_header[3] = 255
	_assert(native_codec.call("decode_packet", bad_header, false) == reference.decode_packet(bad_header, false), "unknown opcode behavior differs")
	var trailing: PackedByteArray = reference.encode_packet("auth", {}, 0, 0)
	trailing.append(0)
	_assert(native_codec.call("decode_packet", trailing, false) == reference.decode_packet(trailing, false), "trailing bytes behavior differs")
	var oversized: PackedByteArray = PackedByteArray()
	oversized.resize(16385)
	_assert(native_codec.call("decode_packet", oversized, false) == reference.decode_packet(oversized, false), "oversized binary packet behavior differs")
	var invalid_utf8: PackedByteArray = PackedByteArray([0xc0, 0x80, 0xed, 0xa0, 0x80, 0xf4, 0x90, 0x80, 0x80])
	_assert(native_codec.call("valid_utf8", invalid_utf8) == reference.valid_utf8(invalid_utf8), "UTF-8 validator differs")

func _assert(condition: bool, message: String) -> void:
	if not condition:
		failures += 1
		push_error(message)
