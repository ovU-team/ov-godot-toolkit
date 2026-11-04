extends SceneTree

const MARKER: String = "NATIVE_WEBSOCKET_ENDPOINT_COMPLETE"

var endpoint: Object
var client: WebSocketPeer
var failures: Array[String] = []
var assertions: int = 0

func _initialize() -> void:
	call_deferred("_run")

func _expect(condition: bool, message: String) -> void:
	assertions += 1
	if not condition:
		failures.append(message)

func _pump(iterations: int = 30) -> void:
	for _index: int in range(iterations):
		if client != null:
			client.poll()
		if endpoint != null:
			endpoint.call("poll")
		await process_frame

func _connect_client() -> bool:
	client = WebSocketPeer.new()
	var error: Error = client.connect_to_url("ws://127.0.0.1:%d/fixture" % int(endpoint.call("get_local_port")))
	if error != OK:
		return false
	for _index: int in range(120):
		client.poll()
		endpoint.call("poll")
		if client.get_ready_state() == WebSocketPeer.STATE_OPEN:
			return true
		await process_frame
	return false

func _packet_events(events: Array) -> Array:
	var packets: Array = []
	for event_value: Variant in events:
		if event_value is Dictionary and event_value.get("kind") == "packet":
			packets.append(event_value.get("bytes", PackedByteArray()))
	return packets

func _run() -> void:
	_expect(ClassDB.class_exists("OVWebSocketEndpoint"), "native endpoint class registered")
	if failures.is_empty():
		endpoint = ClassDB.instantiate("OVWebSocketEndpoint") as Object
	_expect(endpoint != null, "native endpoint instance created")
	if endpoint == null:
		_finish()
		return
	_expect(not bool(endpoint.call("configure_limits", 0, 32, 16, 10000)), "rejects zero peer limit")
	_expect(not bool(endpoint.call("configure_limits", 1, 32, 0, 10000)), "rejects zero drain limit")
	_expect(bool(endpoint.call("configure_limits", 4, 32, 16, 10000)), "accepts bounded endpoint limits")
	_expect(int(endpoint.call("listen", 0, "127.0.0.1")) == ERR_INVALID_PARAMETER, "rejects invalid port")
	var requested_port: int = OS.get_environment("OV_WEBSOCKET_PORT").to_int()
	_expect(requested_port > 1024, "runner supplies an unprivileged loopback test port")
	_expect(int(endpoint.call("listen", requested_port, "127.0.0.1")) == OK, "loopback endpoint listens on requested port")
	var port: int = int(endpoint.call("get_local_port"))
	_expect(port == requested_port, "listener reports the selected port")
	if port <= 0:
		_finish()
		return
	_expect(await _connect_client(), "native endpoint completes a real loopback WebSocket handshake")
	for index: int in range(20):
		_expect(client.send_text("frame-%02d" % index) == OK, "client sends ordered text frame " + str(index))
	var first_poll: Array = endpoint.call("poll")
	var first_packets: Array = _packet_events(first_poll)
	_expect(first_packets.size() <= 16, "poll drains at most the configured message cap")
	for _index: int in range(20):
		client.poll()
		var extra: Array = endpoint.call("poll")
		first_packets.append_array(_packet_events(extra))
		if first_packets.size() == 20:
			break
		await process_frame
	_expect(first_packets.size() == 20, "all queued loopback packets eventually drain")
	var order_ok: bool = true
	for index: int in range(first_packets.size()):
		if (first_packets[index] as PackedByteArray).get_string_from_utf8() != "frame-%02d" % index:
			order_ok = false
	_expect(order_ok, "packet event order matches client send order")
	_expect(int(endpoint.call("get_peer_count")) == 1, "endpoint retains the open peer")
	client.close()
	for _index: int in range(30):
		client.poll()
		var events: Array = endpoint.call("poll")
		if events.any(func(value: Variant) -> bool: return value is Dictionary and value.get("kind") == "disconnect"):
			break
		await process_frame
	_expect(int(endpoint.call("get_peer_count")) == 0, "closed peer is removed after polling")
	client = null
	_expect(await _connect_client(), "second loopback WebSocket connection opens")
	_expect(int(endpoint.call("get_peer_count")) == 1, "second connection is tracked")
	endpoint.call("stop")
	_expect(int(endpoint.call("get_peer_count")) == 0, "stop clears owned peers")
	_expect(bool(endpoint.call("configure_limits", 4, 32, 16, 10000)),
		"stopped endpoint can reconfigure limits")
	endpoint.call("stop")
	if client != null:
		client.close()
		client = null
	endpoint = null
	var result: Dictionary = {"ok": failures.is_empty(), "assertions": assertions, "failures": failures,
		"limits": {"peers": 4, "packet_bytes": 32, "messages_per_poll": 16, "timeout_msec": 10000},
		"unforced": ["empty frame behavior", "peer saturation"]}
	print(JSON.stringify({"fixture": "native_websocket_endpoint", "marker": MARKER, "result": result}))
	quit(0 if failures.is_empty() else 1)

func _finish() -> void:
	var result: Dictionary = {"ok": failures.is_empty(), "assertions": assertions, "failures": failures}
	print(JSON.stringify({"fixture": "native_websocket_endpoint", "marker": MARKER, "result": result}))
	quit(0 if failures.is_empty() else 1)
