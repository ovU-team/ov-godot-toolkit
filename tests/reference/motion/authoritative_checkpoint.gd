extends RefCounted
## Parse a wire player record into native checkpoint values before any restore.
## Live input levels/configuration/effect flags remain from the local template;
## only authoritative physical state is replaced.
const Protocol = preload("protocol_reference.gd")
static func parse(snapshot: Dictionary, player: Dictionary, template: Dictionary) -> Dictionary:
	var identity_error: String = snapshot_identity_error(snapshot)
	if not identity_error.is_empty():
		return {"ok": false, "error": identity_error}
	var checkpoint: Dictionary = template.duplicate(true)
	for field: String in ["position", "velocity"]:
		var decoded: Dictionary = parse_vector3(player.get(field))
		if not decoded["ok"]:
			return {"ok": false, "error": "authoritative_" + field + "_invalid"}
		checkpoint[field] = decoded["value"]
	var rotation: Array = _numbers(player.get("rotation"), 4)
	if rotation.is_empty():
		return {"ok": false, "error": "authoritative_rotation_invalid"}
	var norm: float = 0.0
	for value: float in rotation:
		norm += value * value
	if norm < 1e-12 or not is_finite(norm) or absf(norm - 1.0) > 0.001:
		return {"ok": false, "error": "authoritative_rotation_invalid"}
	var quaternion: Quaternion = Quaternion(float(rotation[0]), float(rotation[1]), float(rotation[2]), float(rotation[3]))
	if not is_finite(quaternion.x) or not is_finite(quaternion.y) or not is_finite(quaternion.z) or not is_finite(quaternion.w):
		return {"ok": false, "error": "authoritative_rotation_invalid"}
	quaternion = quaternion.normalized()
	if not is_finite(quaternion.x) or not is_finite(quaternion.y) or not is_finite(quaternion.z) or not is_finite(quaternion.w):
		return {"ok": false, "error": "authoritative_rotation_invalid"}
	checkpoint["rotation"] = quaternion
	var vertical: Variant = player.get("vertical_velocity")
	if not (vertical is float or vertical is int) or not is_finite(float(vertical)) or not (player.get("grounded") is bool):
		return {"ok": false, "error": "authoritative_vertical_state_invalid"}
	checkpoint["vertical_velocity"] = float(vertical)
	checkpoint["grounded"] = player["grounded"]
	var flags: Variant = player.get("contact_state")
	if not (flags is Dictionary):
		return {"ok": false, "error": "authoritative_contact_state_invalid"}
	for field: String in ["static_grounded", "player_grounded", "ceiling"]:
		if not (flags.get(field) is bool):
			return {"ok": false, "error": "authoritative_contact_state_invalid"}
		checkpoint[field] = flags[field]
	if not (flags.get("support_session_id") is String):
		return {"ok": false, "error": "authoritative_support_identity_invalid"}
	checkpoint["support_session_id"] = flags["support_session_id"]
	checkpoint["collision_revision"] = snapshot["collision_revision"]
	checkpoint["contact_time"] = 0.0
	var cursor: Variant = player.get("input_cursor")
	if not (cursor is Dictionary) or not is_integer(player.get("sequence")):
		return {"ok": false, "error": "authoritative_input_cursor_invalid"}
	if not is_integer(cursor.get("sequence")) or not is_integer(cursor.get("step_index")) or int(cursor["step_index"]) >= 16 or not (cursor.get("complete") is bool):
		return {"ok": false, "error": "authoritative_input_cursor_invalid"}
	var consumed: Variant = cursor.get("seconds")
	if not (consumed is float or consumed is int) or not is_finite(float(consumed)) or float(consumed) < 0.0 or float(consumed) > 0.05:
		return {"ok": false, "error": "authoritative_input_cursor_invalid"}
	if int(cursor["sequence"]) < int(player["sequence"]) or (bool(cursor["complete"]) and int(cursor["sequence"]) != int(player["sequence"])):
		return {"ok": false, "error": "authoritative_input_cursor_invalid"}
	return {"ok": true, "checkpoint": checkpoint, "state_tick": int(snapshot["state_tick"]), "resolved_sequence": int(player["sequence"]), "cursor": cursor.duplicate(true)}

static func snapshot_identity_error(snapshot: Dictionary) -> String:
	if snapshot.get("motion_revision") != Protocol.MOTION_REVISION:
		return "motion_upgrade_required"
	if not (snapshot.get("collision_revision") is String) or str(snapshot["collision_revision"]).is_empty():
		return "authoritative_collision_revision_missing"
	for field: String in ["state_tick", "world_epoch"]:
		if not is_integer(snapshot.get(field)):
			return "authoritative_snapshot_identity_invalid"
	if not (snapshot.get("session_epoch") is String) or str(snapshot["session_epoch"]).is_empty():
		return "authoritative_snapshot_identity_invalid"
	return ""

static func parse_vector3(raw: Variant) -> Dictionary:
	var values: Array = _numbers(raw, 3)
	if values.is_empty():
		return {"ok": false}
	var vector: Vector3 = Vector3(float(values[0]), float(values[1]), float(values[2]))
	return {"ok": vector.is_finite(), "value": vector}

static func is_integer(value: Variant) -> bool:
	return (value is int or value is float) and is_finite(float(value)) and float(value) >= 0.0 and float(value) < 9007199254740991.0 and floorf(float(value)) == float(value)

static func _numbers(raw: Variant, size: int) -> Array:
	if not (raw is Array) or raw.size() != size:
		return []
	for value: Variant in raw:
		if not (value is int or value is float) or not is_finite(float(value)):
			return []
	return raw
