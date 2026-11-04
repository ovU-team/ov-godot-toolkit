extends SceneTree

const MARKER: String = "NATIVE_TRANSPORT_LIVE_FIXTURE_COMPLETE"

var client: Object
var deadline_msec: int = 0
var failures: Array[String] = []
var received_auth: bool = false
var submitted_input: bool = false
var got_valid_snapshot: bool = false
var got_chat_signal: bool = false
var got_disconnect: bool = false
var accepted_packet_kinds: Array[String] = []
var result_printed: bool = false

func _initialize() -> void:
	if not ClassDB.class_exists("OVWebSocketTransport"):
		_fail("OVWebSocketTransport is not registered")
		_finish()
		return
	var port_text: String = OS.get_environment("OV_TRANSPORT_FIXTURE_PORT")
	if port_text.is_empty():
		print("SKIP: set OV_TRANSPORT_FIXTURE_PORT to the port of a running loopback websocket fixture server")
		quit(0)
		return
	client = ClassDB.instantiate("OVWebSocketTransport")
	client.chat_received.connect(_on_chat_received)
	var port: int = port_text.to_int()
	var connected: Dictionary = client.connect_url("ws://127.0.0.1:%d/fixture" % port)
	_check(bool(connected.get("ok", false)), "loopback websocket connect accepted")
	_check(client.get_transport_state() == "connecting", "connection starts in connecting state")
	_check(client.authenticate("fixture-user", "fixture-password"), "auth queues before open")
	deadline_msec = Time.get_ticks_msec() + 12000
	call_deferred("_drive_fixture")

func _drive_fixture() -> void:
	while not result_printed and Time.get_ticks_msec() < deadline_msec:
		var packets: Array = client.poll()
		for packet_value: Variant in packets:
			if packet_value is Dictionary:
				var packet: Dictionary = packet_value
				var outer: Dictionary = packet.get("body", {})
				var kind: String = str(outer.get("kind", ""))
				accepted_packet_kinds.append(kind)
				if kind == "auth_response":
					received_auth = client.accept_auth_response(outer.get("body", {}))
					_check(received_auth, "auth response carries accepted motion identity")
					_check(client.acknowledge_world_ready("Hub2012"), "world-ready cursor request sent")
					var steps: Array = [{"seconds": 0.016, "move": [0.0, 1.0], "look": [0.25, 0.0], "jump": false, "sprint": true}]
					submitted_input = client.send_input(Vector2(0, 1), Vector2(0.25, 0), false, {}, {}, true, steps)
					_check(submitted_input, "first input batch sends")
				elif kind == "snapshot":
					got_valid_snapshot = true
					_check(client.overlay_ack() == 17, "overlay cursor advances from matching-world snapshot")
				elif kind == "transport_error":
					got_disconnect = str(outer.get("body", {}).get("error", "")) == "websocket_disconnected"
					_check(got_disconnect and client.get_transport_state() == "failed", "remote close becomes terminal disconnect")
			if got_disconnect:
				_check(accepted_packet_kinds == ["auth_response", "snapshot", "chat_message", "transport_error"], "malformed and stale snapshots are rejected")
				_finish()
				return
		await process_frame
	if not result_printed:
		_fail("loopback transport timed out; accepted packets: " + str(accepted_packet_kinds))
		_finish()

func _on_chat_received(message: Dictionary) -> void:
	got_chat_signal = str(message.get("text", "")) == "loopback chat received"
	_check(got_chat_signal, "chat event is emitted through native signal")

func _check(condition: bool, label: String) -> void:
	if not condition:
		_fail(label)

func _fail(message: String) -> void:
	failures.append(message)

func _finish() -> void:
	if result_printed:
		return
	result_printed = true
	if client != null:
		client.close()
	var ok: bool = failures.is_empty() and received_auth and submitted_input and got_valid_snapshot and got_chat_signal and got_disconnect
	print(JSON.stringify({"fixture": "native_transport_live_websocket", "ok": ok, "checks": 10 - failures.size(), "failures": failures, "accepted_packet_kinds": accepted_packet_kinds, "marker": MARKER}))
	quit(0 if ok else 1)
