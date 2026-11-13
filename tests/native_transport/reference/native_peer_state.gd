extends RefCounted
## Connection-local world state. Only complete, matching roster/motion sets leave
## this boundary. Losing a disposable chunk never changes the visible actor set.

const Protocol = preload("res://tests/native_transport/reference/protocol_reference.gd")
const SET_LIFETIME_US: int = 153847
var generation: int = 0
var world: Dictionary = {}
var roster: Dictionary = {}
var roster_revision: int = 0
var latest_snapshot: int = -1
var position_limit: float = 100000.0
var _roster_transfer: Dictionary = {}
var _snapshots: Dictionary = {}

func clear(next_generation: int = 0) -> void:
	generation = next_generation
	world.clear()
	roster.clear()
	roster_revision = 0
	latest_snapshot = -1
	_roster_transfer.clear()
	_snapshots.clear()

func expire(now_us: int) -> void:
	for id: int in _snapshots.keys():
		if now_us - int(_snapshots[id]["received_us"]) > SET_LIFETIME_US:
			_snapshots.erase(id)

func receive(kind: String, body: Dictionary, now_us: int) -> Dictionary:
	expire(now_us)
	match kind:
		"world_state":
			if not _valid_world(body):
				return _rejected("world_state_rejected")
			if not world.is_empty() and body["world_id"] != world["world_id"]:
				return _rejected("world_generation_required")
			world = body.duplicate(true)
			for id: int in _snapshots.keys():
				if int(_snapshots[id]["header"]["roster_revision"]) < int(world["roster_revision"]):
					_snapshots.erase(id)
		"roster":
			if not _receive_roster(body):
				_roster_transfer.clear()
				_snapshots.clear()
				if not world.is_empty():
					world["world_ready"] = false
				return _rejected("roster_rejected")
		"snapshot_chunk":
			if not _receive_motion(body, now_us):
				return _rejected("snapshot_set_rejected")
		_:
			return _rejected("unknown_state_record")
	return _completed()

func _valid_world(body: Dictionary) -> bool:
	if not text(body.get("world_id"), 128) or body.get("world_generation") != generation:
		return false
	if not (body.get("world_ready") is bool) or not uint(body.get("roster_revision"), 4294967295) or int(body["roster_revision"]) < roster_revision:
		return false
	for key: String in ["tick_interval", "input_step_seconds", "simulation_step_seconds", "movement_speed"]:
		var value: Variant = body.get(key)
		if not (value is float or value is int) or not is_finite(float(value)) or float(value) <= 0.0:
			return false
	return absf(float(body["input_step_seconds"]) - 0.032) <= 0.000001 and absf(float(body["simulation_step_seconds"]) - 1.0 / 60.0) <= 0.000001

func _receive_roster(body: Dictionary) -> bool:
	if body.size() != 5 or not body.has_all(["revision", "chunk_index", "chunk_count", "total_actor_count", "actors"]):
		return false
	if not uint(body["revision"], 4294967295) or int(body["revision"]) < roster_revision:
		return false
	if not uint(body["total_actor_count"], 64) or not uint(body["chunk_index"], 63):
		return false
	var total: int = body["total_actor_count"]
	if not uint(body["chunk_count"], 64) or body["chunk_count"] != maxi(1, total) or int(body["chunk_index"]) >= int(body["chunk_count"]):
		return false
	if not (body["actors"] is Array) or body["actors"].size() != mini(1, total):
		return false
	for actor: Variant in body["actors"]:
		if not _valid_identity(actor):
			return false
	if not _roster_transfer.is_empty() and int(body["revision"]) < int(_roster_transfer["revision"]):
		return true
	if _roster_transfer.is_empty() or body["revision"] != _roster_transfer["revision"]:
		_roster_transfer = {"revision": body["revision"], "total": total, "chunks": {}, "bytes": 0}
	if total != int(_roster_transfer["total"]):
		return false
	var chunks: Dictionary = _roster_transfer["chunks"]
	var index: int = body["chunk_index"]
	if chunks.has(index):
		return chunks[index] == body
	var size: int = Protocol.encode_native_packet("roster", body, 1, generation).size()
	if size == 0 or int(_roster_transfer["bytes"]) + size > 262144:
		return false
	chunks[index] = body.duplicate(true)
	_roster_transfer["bytes"] += size
	if chunks.size() != int(body["chunk_count"]):
		return true
	var assembled: Dictionary = {}
	var sessions: Dictionary = {}
	for chunk: Dictionary in chunks.values():
		for actor: Dictionary in chunk["actors"]:
			var handle: int = actor["actor_handle"]
			if assembled.has(handle) or sessions.has(actor["session_id"]):
				_roster_transfer.clear()
				return false
			assembled[handle] = actor
			sessions[actor["session_id"]] = true
	if int(body["revision"]) == roster_revision and assembled != roster:
		_roster_transfer.clear()
		return false
	roster = assembled
	roster_revision = body["revision"]
	_roster_transfer.clear()
	for id: int in _snapshots.keys():
		if int(_snapshots[id]["header"]["roster_revision"]) < roster_revision:
			_snapshots.erase(id)
	return true

func _valid_identity(actor: Variant) -> bool:
	if not (actor is Dictionary) or actor.size() != 8 or not actor.has_all(["actor_handle", "session_id", "player_id", "display_name", "roles", "skin_asset_id", "hair_asset_id", "world_id"]):
		return false
	if not uint(actor["actor_handle"], 64) or actor["actor_handle"] == 0:
		return false
	for key: String in ["session_id", "player_id", "world_id"]:
		if not text(actor[key], 128):
			return false
	if not text(actor["display_name"], 64) or not text(actor["skin_asset_id"], 4096, true) or not text(actor["hair_asset_id"], 4096, true):
		return false
	if not world.is_empty() and actor["world_id"] != world["world_id"]:
		return false
	if not (actor["roles"] is Array) or actor["roles"].size() > 32:
		return false
	for role: Variant in actor["roles"]:
		if not text(role, 128) or role.to_utf8_buffer().size() > 128:
			return false
	var encoded: PackedByteArray = Protocol.encode_native_packet("roster", actor, 1, generation)
	return not encoded.is_empty() and encoded.size() - 20 <= 4096

func _receive_motion(body: Dictionary, now_us: int) -> bool:
	var id: int = body["snapshot_id"]
	if id <= latest_snapshot or int(body["roster_revision"]) < maxi(roster_revision, int(world.get("roster_revision", 0))):
		return true
	var header: Dictionary = body.duplicate(true)
	header.erase("actors")
	header.erase("chunk_index")
	if not _snapshots.has(id):
		if _snapshots.size() == 2:
			var oldest: int = int(_snapshots.keys().min())
			if id < oldest:
				return true
			_snapshots.erase(oldest)
		_snapshots[id] = {"header": header, "chunks": {}, "received_us": now_us}
	var pending: Dictionary = _snapshots[id]
	if pending["header"] != header:
		_snapshots.erase(id)
		return false
	var chunks: Dictionary = pending["chunks"]
	var index: int = body["chunk_index"]
	if chunks.has(index):
		if chunks[index] != body["actors"]:
			_snapshots.erase(id)
			return false
		return true
	for actor: Dictionary in body["actors"]:
		for component: Variant in actor["position"]:
			if absf(float(component)) > position_limit:
				_snapshots.erase(id)
				return false
		for existing: Array in chunks.values():
			for prior: Dictionary in existing:
				if prior["actor_handle"] == actor["actor_handle"]:
					_snapshots.erase(id)
					return false
	chunks[index] = body["actors"].duplicate(true)
	return true

func _completed() -> Dictionary:
	var packets: Array[Dictionary] = []
	var ids: Array = _snapshots.keys()
	ids.sort()
	for id: int in ids:
		var pending: Dictionary = _snapshots[id]
		var header: Dictionary = pending["header"]
		var chunks: Dictionary = pending["chunks"]
		if world.is_empty() or int(header["roster_revision"]) != roster_revision or chunks.size() != int(header["chunk_count"]):
			continue
		if int(header["total_actor_count"]) != roster.size():
			_snapshots.erase(id)
			return _rejected("snapshot_roster_count_mismatch")
		var players: Array[Dictionary] = []
		for index: int in range(int(header["chunk_count"])):
			for actor: Dictionary in chunks[index]:
				var handle: int = actor["actor_handle"]
				if not roster.has(handle):
					_snapshots.erase(id)
					return _rejected("snapshot_unknown_handle")
				if roster[handle]["world_id"] != world["world_id"]:
					_snapshots.erase(id)
					return _rejected("snapshot_world_mismatch")
				var player: Dictionary = roster[handle].duplicate(true)
				var rotation: Quaternion = Quaternion(Vector3.UP, float(actor["yaw_radians"]))
				player.merge({"position": actor["position"], "rotation": [rotation.x, rotation.y, rotation.z, rotation.w],
					"velocity": actor["velocity"], "sequence": actor["accepted_input_seq"],
					"grounded": bool(int(actor["state_flags"]) & 1), "moving": bool(int(actor["state_flags"]) & 2),
					"sprinting": bool(int(actor["state_flags"]) & 4),
					"animation": ["idle", "walk", "run", "jump", "fall"][int(actor["animation"])]}, true)
				players.append(player)
		var snapshot: Dictionary = world.duplicate(true)
		snapshot.merge({"players": players, "snapshot_id": id, "server_tick": header["simulation_tick"],
			"server_time": float(header["simulation_time_us"]) / 1000000.0,
			"roster_revision": header["roster_revision"],
			"accepted_input_sequence": header["accepted_input_seq"], "world_ready": header["world_ready"],
			"chunk_requirements": [], "overlay_events": []}, true)
		packets.append({"ok": true, "type": "response", "body": {"kind": "snapshot", "body": snapshot}})
		latest_snapshot = id
		_snapshots.erase(id)
	for id: int in _snapshots.keys():
		if id <= latest_snapshot:
			_snapshots.erase(id)
	return {"ok": true, "packets": packets}

static func uint(value: Variant, maximum: int) -> bool:
	return value is int and value >= 0 and value <= maximum

static func valid_wallet(value: Variant, allow_json_numbers: bool = false) -> bool:
	if not (value is Dictionary):
		return false
	var wallet: Dictionary = value
	if wallet.size() != 5 or not wallet.has_all(["subject", "CC", "PP", "revision", "inventory"]) or not text(wallet["subject"], 128):
		return false
	for field: String in ["CC", "PP", "revision"]:
		if allow_json_numbers and wallet[field] is float and is_finite(wallet[field]) and wallet[field] == floor(wallet[field]) and wallet[field] >= 0.0 and wallet[field] <= 9007199254740991.0:
			wallet[field] = int(wallet[field])
		if not uint(wallet[field], 9007199254740991):
			return false
	if not (wallet["inventory"] is Array) or wallet["inventory"].size() > 64:
		return false
	var ids: Dictionary = {}
	for item: Variant in wallet["inventory"]:
		if not (item is Dictionary) or item.size() != 2 or not text(item.get("item_id"), 128):
			return false
		var quantity: Variant = item.get("quantity")
		if allow_json_numbers and quantity is float and is_finite(quantity) and quantity == floor(quantity) and quantity >= 1.0 and quantity <= 9007199254740991.0:
			item["quantity"] = int(quantity)
		if not uint(item.get("quantity"), 9007199254740991) or item["quantity"] == 0 or ids.has(item["item_id"]):
			return false
		ids[item["item_id"]] = true
	return true

static func text(value: Variant, maximum: int, empty: bool = false) -> bool:
	if not (value is String) or value.length() > maximum or (value.is_empty() and not empty):
		return false
	for index: int in range(value.length()):
		var scalar: int = value.unicode_at(index)
		if scalar < 32 or (scalar >= 127 and scalar < 160):
			return false
	return true

func _rejected(reason: String) -> Dictionary:
	return {"ok": false, "error": reason, "packets": []}
