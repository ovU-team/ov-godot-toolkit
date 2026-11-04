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
	client.close()
	_check(client.get_transport_state() == "closed", "close returns transport to closed state")
	_finish()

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
