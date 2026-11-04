extends SceneTree

const ReferenceParser = preload("res://tests/native_transport/reference_framed_stream.gd")
var failures: Array[String] = []
var assertions: int = 0
var listener: TCPServer
var sender: StreamPeerTCP
var receiver: StreamPeerTCP
var transport: Object
var ports: Array[int] = []

func _initialize() -> void:
	_run.call_deferred()

func _check(condition: bool, name: String) -> void:
	assertions += 1
	if not condition:
		failures.append(name)

func _open_pair(max_queue_bytes: int = 262160, max_queue_frames: int = 64) -> bool:
	listener = TCPServer.new()
	var selected_port: int = 0
	for candidate: int in range(39100, 39200):
		if listener.listen(candidate, "127.0.0.1") == OK:
			selected_port = candidate
			break
	if selected_port == 0:
		return false
	ports.append(selected_port)
	sender = StreamPeerTCP.new()
	if sender.connect_to_host("127.0.0.1", selected_port) != OK:
		return false
	for _attempt in range(120):
		sender.poll()
		if listener.is_connection_available():
			receiver = listener.take_connection()
			break
		await process_frame
	if receiver == null or receiver.get_status() != StreamPeerTCP.STATUS_CONNECTED:
		return false
	transport = ClassDB.instantiate("OVFramedStream")
	return transport != null and transport.configure_limits(65536, max_queue_bytes, max_queue_frames) and transport.adopt(receiver)

func _shutdown_pair() -> void:
	if transport != null:
		transport.close()
		transport = null
	if sender != null:
		sender.disconnect_from_host()
		sender = null
	if listener != null:
		listener.stop()
		listener = null

func _write_sender(bytes: PackedByteArray) -> bool:
	return sender.put_data(bytes) == OK

func _pump(calls: Array[String], target_calls: int, admit: Callable = Callable()) -> Array:
	var frames: Array = []
	for _attempt in range(20):
		sender.poll()
		var handler: Callable = admit
		if not handler.is_valid():
			handler = func(payload: PackedByteArray) -> Dictionary: return _admit(payload, calls)
		var received: Array = transport.poll(handler)
		frames.append_array(received)
		if calls.size() >= target_calls or transport.is_closed():
			break
		await process_frame
	return frames

func _admit(payload: PackedByteArray, calls: Array[String]) -> Dictionary:
	var value: String = payload.get_string_from_utf8()
	calls.append(value)
	return {"ok": true, "error": "", "emit": value != "hello", "frame": {"payload": value}}

func _run() -> void:
	_check(ClassDB.class_exists("OVFramedStream"), "native_framed_stream_registered")
	_check(not ClassDB.instantiate("OVFramedStream").configure_limits(0, 1, 1), "limits_reject_invalid")
	var pending_transport: Object = ClassDB.instantiate("OVFramedStream")
	_check(pending_transport.adopt(StreamPeerTCP.new()), "adopt_not_yet_connected_peer")
	var pending_frames: Array = pending_transport.poll(func(_payload: PackedByteArray) -> Dictionary:
		return {"ok": true, "emit": false, "frame": {}})
	_check(pending_frames.is_empty() and pending_transport.is_closed() and pending_transport.get_failure() == "channel_lost",
		"unconnected_peer_fails_on_poll")
	var reference = ReferenceParser.new()
	var reference_calls: Array[String] = []
	var reference_wire: PackedByteArray = ReferenceParser.encode("hello".to_utf8_buffer())
	reference_wire.append_array(ReferenceParser.encode("world".to_utf8_buffer()))
	var reference_frames: Array[Dictionary] = reference.feed(reference_wire, func(payload: PackedByteArray) -> Dictionary:
		return _admit(payload, reference_calls))
	_check(reference_calls == ["hello", "world"] and reference_frames == [{"payload": "world"}], "reference_order_and_emit")

	_check(await _open_pair(), "loopback_pair_connected_and_adopted")
	if transport != null:
		var calls: Array[String] = []
		var hello: PackedByteArray = ReferenceParser.encode("hello".to_utf8_buffer())
		_check(_write_sender(hello.slice(0, 2)), "partial_header_write")
		var frames: Array = await _pump(calls, 1)
		_check(frames.is_empty() and calls.is_empty(), "partial_header_waits")
		_check(transport.get_expected_length() == 0 and transport.get_read_buffer() == hello.slice(0, 2), "partial_header_read_cursor")
		var detached: PackedByteArray = transport.get_read_buffer()
		detached[0] = 255
		_check(transport.get_read_buffer() == hello.slice(0, 2), "read_cursor_snapshot_cannot_mutate_transport")
		_check(_write_sender(hello.slice(2, 4)), "header_remainder_write")
		await _pump(calls, 1)
		_check(calls.is_empty(), "complete_header_waits_for_payload")
		_check(_write_sender(hello.slice(4, 6)), "partial_payload_write")
		await _pump(calls, 1)
		_check(calls.is_empty(), "partial_payload_waits")
		_check(transport.get_expected_length() == hello.size() - 4 and transport.get_read_buffer() == hello.slice(4, 6), "partial_payload_read_cursor")
		_check(_write_sender(hello.slice(6)), "payload_remainder_write")
		var world_wire: PackedByteArray = ReferenceParser.encode("world".to_utf8_buffer())
		_check(_write_sender(world_wire), "coalesced_frame_write")
		frames = await _pump(calls, 2)
		_check(calls == ["hello", "world"] and frames == [{"payload": "world"}], "native_admission_order_and_emit")
		_check(not transport.is_closed(), "valid_frames_keep_channel_open")

		var outgoing: PackedByteArray = ReferenceParser.encode("reply".to_utf8_buffer())
		_check(transport.queue_encoded_frame(outgoing), "queue_complete_prefixed_wire_frame")
		transport.poll(func(payload: PackedByteArray) -> Dictionary: return {"ok": true, "emit": false, "frame": {}})
		sender.poll()
		var read: Array = sender.get_partial_data(sender.get_available_bytes())
		_check(read[0] == OK and read[1] == outgoing, "bounded_write_flush_exact_bytes")
		_check(not transport.queue_encoded_frame(PackedByteArray([0, 0, 0, 0, 1])), "reject_zero_length_outbound")
		_check(not transport.queue_encoded_frame(PackedByteArray([0, 0, 0, 1, 1, 2])), "reject_mismatched_outbound_length")
	_shutdown_pair()

	_check(await _open_pair(), "length_pair_connected")
	if transport != null:
		var calls: Array[String] = []
		_check(_write_sender(PackedByteArray([0, 0, 0, 0])), "zero_length_send")
		var frames: Array = transport.poll(func(payload: PackedByteArray) -> Dictionary: return _admit(payload, calls))
		_check(frames.is_empty() and transport.is_closed() and transport.get_failure() == "frame_length", "zero_length_closes")
	_shutdown_pair()

	_check(await _open_pair(), "oversize_pair_connected")
	if transport != null:
		_check(_write_sender(PackedByteArray([0, 1, 0, 1])), "oversize_length_send")
		transport.poll(func(_payload: PackedByteArray) -> Dictionary: return {"ok": true, "emit": false, "frame": {}})
		_check(transport.is_closed() and transport.get_failure() == "frame_length", "max_plus_one_closes")
	_shutdown_pair()

	_check(await _open_pair(), "callback_failure_pair_connected")
	if transport != null:
		var failed: PackedByteArray = ReferenceParser.encode("bad".to_utf8_buffer())
		_check(_write_sender(failed), "callback_failure_frame_send")
		var failed_calls: Array[String] = []
		var callback = func(_payload: PackedByteArray) -> Dictionary:
			failed_calls.append("called")
			return {"ok": false, "error": "unauthorized", "emit": false, "frame": {}}
		var no_emissions: Array[String] = []
		var frames: Array = await _pump(no_emissions, 1, callback)
		_check(frames.is_empty() and failed_calls.size() == 1 and transport.is_closed() and transport.get_failure() == "unauthorized",
			"callback_failure_fails_closed:" + str(failed_calls) + ":" + str(transport.is_closed()) + ":" + str(transport.get_failure()))
		_shutdown_pair()

	_check(await _open_pair(), "budget_pair_connected")
	if transport != null:
		var burst: PackedByteArray = PackedByteArray()
		for index in range(40):
			burst.append_array(ReferenceParser.encode(str(index).to_utf8_buffer()))
		_check(_write_sender(burst), "budget_burst_write")
		for _attempt in range(30):
			sender.poll()
			receiver.poll()
			if receiver.get_available_bytes() >= burst.size():
				break
			await process_frame
		var budget_calls: Array[String] = []
		var first_batch: Array = transport.poll(func(payload: PackedByteArray) -> Dictionary:
			return _admit(payload, budget_calls))
		_check(budget_calls.size() == 32 and first_batch.size() == 32, "read_budget_counts_header_steps")
		var second_batch: Array = transport.poll(func(payload: PackedByteArray) -> Dictionary:
			return _admit(payload, budget_calls))
		_check(budget_calls.size() == 40 and second_batch.size() == 8, "next_poll_preserves_remaining_order")
		_check(budget_calls[0] == "0" and budget_calls[31] == "31" and budget_calls[39] == "39", "budget_order_exact")
		_shutdown_pair()

	_check(await _open_pair(8, 2), "queue_bounds_pair_connected")
	if transport != null:
		var five: PackedByteArray = ReferenceParser.encode("x".to_utf8_buffer())
		_check(transport.queue_encoded_frame(five), "queue_first_frame")
		_check(not transport.queue_encoded_frame(five), "queue_byte_bound")
		_shutdown_pair()

	_check(await _open_pair(16, 1), "frame_count_pair_connected")
	if transport != null:
		var five: PackedByteArray = ReferenceParser.encode("x".to_utf8_buffer())
		_check(transport.queue_encoded_frame(five), "frame_count_first_frame")
		_check(not transport.queue_encoded_frame(five), "queue_frame_count_bound")
		_check(not transport.configure_limits(16, 16, 1), "cannot_reconfigure_open_channel")
		_shutdown_pair()

	var max_wire_size: int = 65540
	_check(await _open_pair(max_wire_size * 64, 64), "partial_write_pair_connected")
	if transport != null:
		var large_payload: PackedByteArray = PackedByteArray()
		large_payload.resize(65536)
		large_payload.fill(65)
		var large_wire: PackedByteArray = ReferenceParser.encode(large_payload)
		var expected_wire: PackedByteArray = PackedByteArray()
		for _index in range(64):
			_check(transport.queue_encoded_frame(large_wire), "backpressure_frame_queued")
			expected_wire.append_array(large_wire)
		_check(transport.get_queued_bytes() == expected_wire.size() and transport.get_queued_frames() == 64,
			"backpressure_queue_observes_full_bounds")
		var received_wire: PackedByteArray = PackedByteArray()
		var partial_write_observed: bool = false
		for _attempt in range(240):
			transport.poll(func(_payload: PackedByteArray) -> Dictionary: return {"ok": true, "emit": false, "frame": {}})
			var queued_now: int = transport.get_queued_bytes()
			if queued_now > 0 and queued_now < expected_wire.size() and queued_now % max_wire_size != 0:
				partial_write_observed = true
			sender.poll()
			var available_now: int = sender.get_available_bytes()
			if available_now > 0:
				var chunk: Array = sender.get_partial_data(available_now)
				if chunk[0] == OK:
					received_wire.append_array(chunk[1])
			if transport.is_closed() or (queued_now == 0 and received_wire.size() == expected_wire.size()):
				break
			await process_frame
		_check(not transport.is_closed(), "backpressure_write_keeps_channel_open:" + str(transport.get_failure()))
		_check(transport.get_queued_bytes() == 0 and transport.get_queued_frames() == 0, "backpressure_queue_drained")
		_check(received_wire == expected_wire, "backpressure_wire_order_and_bytes_exact")
		if partial_write_observed:
			_check(true, "partial_write_cursor_branch_observed")
		else:
			failures.append("partial_write_cursor_branch_not_observed")
			assertions += 1
		_shutdown_pair()

	_check(await _open_pair(), "drop_pair_connected")
	if transport != null:
		var retained_peer: StreamPeerTCP = receiver
		transport = null
		for _attempt in range(20):
			retained_peer.poll()
			if retained_peer.get_status() != StreamPeerTCP.STATUS_CONNECTED:
				break
			await process_frame
		_check(retained_peer.get_status() != StreamPeerTCP.STATUS_CONNECTED, "dropping_transport_closes_owned_peer")
		receiver = null
		retained_peer = null
		_shutdown_pair()

	_check(await _open_pair(), "disconnect_pair_connected")
	if transport != null:
		sender.disconnect_from_host()
		for _attempt in range(30):
			sender.poll()
			transport.poll(func(_payload: PackedByteArray) -> Dictionary: return {"ok": true, "emit": false, "frame": {}})
			if transport.is_closed():
				break
			await process_frame
		_check(transport.is_closed() and transport.get_failure() == "channel_lost", "disconnect_closes_channel")
		var empty_after_close: Array = transport.poll(func(_payload: PackedByteArray) -> Dictionary: return {})
		_check(empty_after_close.is_empty(), "closed_poll_is_empty")
		_shutdown_pair()

	print(JSON.stringify({"ok": failures.is_empty(), "assertions": assertions, "failures": failures, "ports": ports}))
	quit(0 if failures.is_empty() else 1)
