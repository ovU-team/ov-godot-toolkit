extends RefCounted
## Native-v2 records only. No JSON/Variant-object fallback is accepted.
## The caller binds headers to its authenticated peer and validates world scope.

const HEADER: int = 20
const MAX_CONTROL: int = 16384
const MAX_HOT: int = 352
const MAX_SAFE: int = 9007199254740991
const U32_MAX: int = 4294967295
const FLOAT32_MAX: float = 3.402823e38
const OPCODES: Dictionary = {"auth": 1, "join": 2, "world_ready": 3, "travel": 4,
	"chat_send": 5, "action": 6, "response": 7, "roster": 8, "overlay": 9,
	"world_state": 10, "input": 16, "input_ack": 17, "snapshot_chunk": 18}
const FROM_SERVER: Array[String] = ["response", "roster", "overlay", "world_state", "input_ack", "snapshot_chunk"]
const HOT: Array[String] = ["input", "input_ack", "snapshot_chunk"]

class Stream:
	extends RefCounted
	var data: PackedByteArray = PackedByteArray()
	var at: int = 0
	var values: int = 0
	var valid: bool = true

	func room(width: int) -> bool:
		if not valid or width < 0 or at > data.size() - width:
			valid = false
			return false
		return true

	func grow(width: int) -> int:
		var start: int = data.size()
		if not valid or width < 0 or start > 16384 - width:
			valid = false
			return -1
		data.resize(start + width)
		return start

	func put_uint(value: int, width: int) -> void:
		var start: int = grow(width)
		if start < 0:
			return
		match width:
			1: data.encode_u8(start, value)
			2: data.encode_u16(start, value)
			4: data.encode_u32(start, value)
			8: data.encode_u64(start, value)

	func get_uint(width: int) -> int:
		if not room(width):
			return 0
		var value: int = 0
		match width:
			1: value = data.decode_u8(at)
			2: value = data.decode_u16(at)
			4: value = data.decode_u32(at)
			8: value = data.decode_u64(at)
		at += width
		if value < 0:
			valid = false
		return value

	func put_float(value: float, width: int) -> void:
		if not is_finite(value) or (width == 4 and absf(value) > 3.402823e38):
			valid = false
			return
		var start: int = grow(width)
		if start < 0:
			return
		if width == 4:
			data.encode_float(start, value)
		else:
			data.encode_double(start, value)

	func get_float(width: int) -> float:
		if not room(width):
			return 0.0
		var value: float = data.decode_float(at) if width == 4 else data.decode_double(at)
		at += width
		if not is_finite(value):
			valid = false
		return value

	static func valid_utf8(bytes: PackedByteArray) -> bool:
		var cursor: int = 0
		while cursor < bytes.size():
			var lead: int = bytes[cursor]
			if lead < 128:
				cursor += 1
				continue
			var count: int = 0
			var low: int = 128
			var high: int = 191
			if lead >= 194 and lead <= 223:
				count = 1
			elif lead >= 224 and lead <= 239:
				count = 2
				if lead == 224: low = 160
				if lead == 237: high = 159
			elif lead >= 240 and lead <= 244:
				count = 3
				if lead == 240: low = 144
				if lead == 244: high = 143
			else:
				return false
			if cursor + count >= bytes.size() or bytes[cursor + 1] < low or bytes[cursor + 1] > high:
				return false
			for index: int in range(2, count + 1):
				if bytes[cursor + index] < 128 or bytes[cursor + index] > 191:
					return false
			cursor += count + 1
		return true

	func put_value(value: Variant, depth: int = 0) -> void:
		values += 1
		if not valid or depth > 8 or values > 2048:
			valid = false
			return
		match typeof(value):
			TYPE_NIL: put_uint(0, 1)
			TYPE_BOOL: put_uint(2 if value else 1, 1)
			TYPE_INT:
				put_uint(3, 1)
				var start: int = grow(8)
				if start >= 0: data.encode_s64(start, value)
			TYPE_FLOAT:
				put_uint(4, 1)
				put_float(value, 8)
			TYPE_STRING:
				if value.length() > 4096:
					valid = false
					return
				for index: int in range(value.length()):
					var scalar: int = value.unicode_at(index)
					if scalar > 1114111 or (scalar >= 55296 and scalar <= 57343):
						valid = false
						return
				var bytes: PackedByteArray = value.to_utf8_buffer()
				if bytes.size() > 4096:
					valid = false
					return
				put_uint(5, 1)
				put_uint(bytes.size(), 2)
				if grow(bytes.size()) >= 0:
					data.resize(data.size() - bytes.size())
					data.append_array(bytes)
			TYPE_ARRAY:
				if value.size() > 256:
					valid = false
					return
				put_uint(6, 1)
				put_uint(value.size(), 2)
				for child: Variant in value:
					put_value(child, depth + 1)
					if not valid: return
			TYPE_DICTIONARY:
				if value.size() > 64:
					valid = false
					return
				var keys: Array[String] = []
				for key: Variant in value:
					if not (key is String):
						valid = false
						return
					keys.append(key)
				keys.sort()
				put_uint(7, 1)
				put_uint(keys.size(), 2)
				for key: String in keys:
					put_value(key, depth + 1)
					put_value(value[key], depth + 1)
					if not valid: return
			_:
				valid = false

	func get_value(depth: int = 0) -> Variant:
		values += 1
		if not valid or depth > 8 or values > 2048:
			valid = false
			return null
		var tag: int = get_uint(1)
		if not valid: return null
		match tag:
			0: return null
			1: return false
			2: return true
			3:
				if not room(8): return null
				var number: int = data.decode_s64(at)
				at += 8
				return number
			4: return get_float(8)
			5:
				var size: int = get_uint(2)
				if size > 4096 or not room(size):
					valid = false
					return null
				var bytes: PackedByteArray = data.slice(at, at + size)
				at += size
				if not valid_utf8(bytes):
					valid = false
					return null
				return bytes.get_string_from_utf8()
			6:
				var count: int = get_uint(2)
				if count > 256 or not room(count):
					valid = false
					return null
				var result: Array = []
				for index: int in range(count):
					result.append(get_value(depth + 1))
					if not valid: return null
				return result
			7:
				var count: int = get_uint(2)
				if count > 64 or not room(count * 2):
					valid = false
					return null
				var result: Dictionary = {}
				var previous: String = ""
				for index: int in range(count):
					var key: Variant = get_value(depth + 1)
					if not valid or not (key is String) or (index > 0 and key <= previous):
						valid = false
						return null
					previous = key
					result[key] = get_value(depth + 1)
					if not valid: return null
				return result
			_:
				valid = false
				return null

static func _uint(value: Variant, maximum: int) -> bool:
	return value is int and value >= 0 and value <= maximum

static func _keys(value: Dictionary, names: Array[String]) -> bool:
	if value.size() != names.size(): return false
	for name: String in names:
		if not value.has(name): return false
	return true

static func _axes(value: Variant, count: int, unit: bool = false) -> bool:
	if not (value is Array) or value.size() != count: return false
	for component: Variant in value:
		if not (component is int or component is float) or not is_finite(float(component)):
			return false
		if unit and absf(float(component)) > 1.0: return false
	return true

static func _input_valid(body: Dictionary) -> bool:
	if not _keys(body, ["sequence", "client_send_monotonic_us", "overlay_ack", "commands"]): return false
	if not _uint(body["sequence"], U32_MAX) or not _uint(body["client_send_monotonic_us"], MAX_SAFE) or not _uint(body["overlay_ack"], MAX_SAFE): return false
	if not (body["commands"] is Array) or body["commands"].size() > 16: return false
	for command: Variant in body["commands"]:
		if not (command is Dictionary) or not _keys(command, ["duration_us", "move", "look", "jump", "sprint"]): return false
		if not _uint(command["duration_us"], 65535) or not _axes(command["move"], 2, true) or not _axes(command["look"], 2, true): return false
		if float(command["move"][0]) ** 2 + float(command["move"][1]) ** 2 > 1.000001: return false
		if not (command["jump"] is bool) or not (command["sprint"] is bool): return false
	return true

static func _write_input(stream: Stream, body: Dictionary) -> void:
	stream.put_uint(body["sequence"], 4)
	stream.put_uint(body["client_send_monotonic_us"], 8)
	stream.put_uint(body["overlay_ack"], 8)
	stream.put_uint(body["commands"].size(), 1)
	for command: Dictionary in body["commands"]:
		stream.put_uint(command["duration_us"], 2)
		for component: Variant in command["move"]: stream.put_float(float(component), 4)
		for component: Variant in command["look"]: stream.put_float(float(component), 4)
		stream.put_uint((1 if command["jump"] else 0) | (2 if command["sprint"] else 0), 1)

static func _read_input(stream: Stream) -> Dictionary:
	var body: Dictionary = {"sequence": stream.get_uint(4), "client_send_monotonic_us": stream.get_uint(8), "overlay_ack": stream.get_uint(8), "commands": []}
	var count: int = stream.get_uint(1)
	if count > 16 or not stream.room(count * 19):
		stream.valid = false
		return {}
	for index: int in range(count):
		var command: Dictionary = {"duration_us": stream.get_uint(2), "move": [stream.get_float(4), stream.get_float(4)], "look": [stream.get_float(4), stream.get_float(4)]}
		var flags: int = stream.get_uint(1)
		if flags & ~3:
			stream.valid = false
			return {}
		command["jump"] = bool(flags & 1)
		command["sprint"] = bool(flags & 2)
		body["commands"].append(command)
	return body

static func _snapshot_valid(body: Dictionary) -> bool:
	if not _keys(body, ["snapshot_id", "simulation_tick", "simulation_time_us", "roster_revision", "accepted_input_seq", "total_actor_count", "chunk_index", "chunk_count", "world_ready", "actors"]): return false
	for key: String in ["snapshot_id", "roster_revision", "accepted_input_seq"]:
		if not _uint(body[key], U32_MAX): return false
	for key: String in ["simulation_tick", "simulation_time_us"]:
		if not _uint(body[key], MAX_SAFE): return false
	if not _uint(body["total_actor_count"], 64) or not (body["world_ready"] is bool): return false
	if not (body["actors"] is Array): return false
	var total: int = body["total_actor_count"]
	var chunks: int = maxi(1, ceili(float(total) / 6.0))
	if not _uint(body["chunk_index"], chunks - 1) or body["chunk_count"] != chunks or not (body["chunk_count"] is int): return false
	if body["actors"].size() != mini(6, total - int(body["chunk_index"]) * 6): return false
	var handles: Dictionary = {}
	for actor: Variant in body["actors"]:
		if not (actor is Dictionary) or not _keys(actor, ["actor_handle", "position", "yaw_radians", "velocity", "accepted_input_seq", "state_flags", "animation"]): return false
		if not _uint(actor["actor_handle"], 64) or actor["actor_handle"] == 0 or handles.has(actor["actor_handle"]): return false
		handles[actor["actor_handle"]] = true
		if not _axes(actor["position"], 3) or not _axes(actor["velocity"], 3): return false
		if not (actor["yaw_radians"] is int or actor["yaw_radians"] is float) or not is_finite(float(actor["yaw_radians"])): return false
		if absf(float(actor["yaw_radians"])) > FLOAT32_MAX: return false
		for component: Variant in actor["velocity"]:
			if absf(float(component)) > FLOAT32_MAX: return false
		if not _uint(actor["accepted_input_seq"], U32_MAX) or not _uint(actor["state_flags"], 7) or not _uint(actor["animation"], 4): return false
	return true

static func _write_snapshot(stream: Stream, body: Dictionary) -> void:
	stream.put_uint(body["snapshot_id"], 4)
	stream.put_uint(body["simulation_tick"], 8)
	stream.put_uint(body["simulation_time_us"], 8)
	stream.put_uint(body["roster_revision"], 4)
	stream.put_uint(body["accepted_input_seq"], 4)
	stream.put_uint(body["total_actor_count"], 2)
	stream.put_uint(body["chunk_index"], 1)
	stream.put_uint(body["chunk_count"], 1)
	stream.put_uint(body["actors"].size(), 1)
	stream.put_uint(1 if body["world_ready"] else 0, 1)
	stream.put_uint(0, 2)
	for actor: Dictionary in body["actors"]:
		stream.put_uint(actor["actor_handle"], 2)
		for component: Variant in actor["position"]: stream.put_float(float(component), 8)
		stream.put_float(float(actor["yaw_radians"]), 4)
		for component: Variant in actor["velocity"]: stream.put_float(float(component), 4)
		stream.put_uint(actor["accepted_input_seq"], 4)
		stream.put_uint(actor["state_flags"], 1)
		stream.put_uint(actor["animation"], 1)

static func _read_snapshot(stream: Stream) -> Dictionary:
	var body: Dictionary = {"snapshot_id": stream.get_uint(4), "simulation_tick": stream.get_uint(8), "simulation_time_us": stream.get_uint(8), "roster_revision": stream.get_uint(4), "accepted_input_seq": stream.get_uint(4), "total_actor_count": stream.get_uint(2), "chunk_index": stream.get_uint(1), "chunk_count": stream.get_uint(1), "actors": []}
	var count: int = stream.get_uint(1)
	var ready: int = stream.get_uint(1)
	var reserved: int = stream.get_uint(2)
	if count > 6 or ready > 1 or reserved != 0 or not stream.room(count * 48):
		stream.valid = false
		return {}
	body["world_ready"] = bool(ready)
	for index: int in range(count):
		body["actors"].append({"actor_handle": stream.get_uint(2), "position": [stream.get_float(8), stream.get_float(8), stream.get_float(8)], "yaw_radians": stream.get_float(4), "velocity": [stream.get_float(4), stream.get_float(4), stream.get_float(4)], "accepted_input_seq": stream.get_uint(4), "state_flags": stream.get_uint(1), "animation": stream.get_uint(1)})
	return body

static func encode_packet(kind: String, body: Dictionary, binding: int, generation: int) -> PackedByteArray:
	if not OPCODES.has(kind) or binding < 0 or not _uint(generation, U32_MAX): return PackedByteArray()
	if kind == "auth":
		if binding != 0 or generation != 0: return PackedByteArray()
	elif binding == 0 and kind != "response":
		return PackedByteArray()
	var stream: Stream = Stream.new()
	if kind == "input":
		if not _input_valid(body): return PackedByteArray()
		_write_input(stream, body)
	elif kind == "input_ack":
		if not _keys(body, ["sequence"]) or not _uint(body["sequence"], U32_MAX): return PackedByteArray()
		stream.put_uint(body["sequence"], 4)
	elif kind == "snapshot_chunk":
		if not _snapshot_valid(body): return PackedByteArray()
		_write_snapshot(stream, body)
	else:
		stream.put_value(body)
	var size: int = HEADER + stream.data.size()
	if not stream.valid or size > (MAX_HOT if HOT.has(kind) else MAX_CONTROL): return PackedByteArray()
	var bytes: PackedByteArray = PackedByteArray()
	bytes.resize(HEADER)
	bytes[0] = 79
	bytes[1] = 78
	bytes[2] = 2
	bytes[3] = OPCODES[kind]
	bytes.encode_u16(6, stream.data.size())
	bytes.encode_u64(8, binding)
	bytes.encode_u32(16, generation)
	bytes.append_array(stream.data)
	return bytes

static func decode_packet(bytes: PackedByteArray, from_server: bool) -> Dictionary:
	var rejected: Dictionary = {"ok": false, "error": "native_packet_rejected"}
	if bytes.size() < HEADER or bytes.size() > MAX_CONTROL: return rejected
	if bytes[0] != 79 or bytes[1] != 78 or bytes[2] != 2 or bytes.decode_u16(4) != 0: return rejected
	if bytes.decode_u16(6) != bytes.size() - HEADER: return rejected
	var kind: String = ""
	for candidate: String in OPCODES:
		if OPCODES[candidate] == bytes[3]: kind = candidate
	if kind.is_empty() or FROM_SERVER.has(kind) != from_server: return rejected
	if HOT.has(kind) and bytes.size() > MAX_HOT: return rejected
	var binding: int = bytes.decode_u64(8)
	var generation: int = bytes.decode_u32(16)
	if binding < 0 or (kind == "auth" and (binding != 0 or generation != 0)): return rejected
	if kind != "auth" and kind != "response" and binding == 0: return rejected
	var stream: Stream = Stream.new()
	stream.data = bytes
	stream.at = HEADER
	var body: Variant = null
	if kind == "input":
		body = _read_input(stream)
		if not _input_valid(body): return rejected
	elif kind == "input_ack":
		body = {"sequence": stream.get_uint(4)}
	elif kind == "snapshot_chunk":
		body = _read_snapshot(stream)
		if not _snapshot_valid(body): return rejected
	else:
		body = stream.get_value()
	if not stream.valid or stream.at != bytes.size() or not (body is Dictionary): return rejected
	return {"ok": true, "type": kind, "body": body, "binding": binding, "world_generation": generation}

static func valid_utf8(bytes: PackedByteArray) -> bool:
	return Stream.valid_utf8(bytes)
