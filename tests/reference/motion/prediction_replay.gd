extends RefCounted
## Bounded chronological prediction history. The caller supplies an already
## validated authoritative checkpoint and current-world peer context. Replay
## uses the actual controller's silent physics entry, not position rebasing.
const MAX_RECORDS: int = 256
const Checkpoint = preload("authoritative_checkpoint.gd")
var records: Array[Dictionary] = []
var pending_snapshot: Dictionary = {}
var _identity: Array = []
var last_state_tick: int = -1
var last_resolved_sequence: int = -1
var diagnostic: String = ""
var _history_evicted: bool = false
var _last_cursor: Dictionary = {"sequence": 0, "step_index": 0, "seconds": 0.0, "complete": true}

func clear() -> void:
	records.clear()
	pending_snapshot.clear()
	_identity.clear()
	last_state_tick = -1
	last_resolved_sequence = -1
	diagnostic = ""
	_history_evicted = false
	_last_cursor = {"sequence": 0, "step_index": 0, "seconds": 0.0, "complete": true}

func record(command: Dictionary, checkpoint: Dictionary) -> void:
	records.append({"sequence": 0, "step_index": 0, "command": command.duplicate(true), "checkpoint": checkpoint.duplicate(true)})
	if records.size() > MAX_RECORDS:
		records.pop_front()
		_history_evicted = true

func accepts_identity(snapshot: Dictionary) -> bool:
	return _identity.is_empty() or _identity == [snapshot.get("motion_revision"), snapshot.get("session_epoch"), snapshot.get("world_epoch"), snapshot.get("world_id"), snapshot.get("collision_revision")]

## Discarded unsent controls cannot be replayed. The caller must first wait for
## its admitted cursor to drain before applying the next authoritative baseline.
func require_baseline() -> void:
	_history_evicted = true

## Pure admission check for callers that also own peer/presentation mutations.
## No restore, replay, cursor retirement or pending-snapshot write occurs here.
func validate_snapshot(snapshot: Dictionary, player: Dictionary, body: Node3D) -> Dictionary:
	var parsed: Dictionary = Checkpoint.parse(snapshot, player, body.call("capture_motion_checkpoint"))
	if not parsed.get("ok", false):
		return parsed
	if not pending_snapshot.is_empty():
		var pending_tick: int = pending_snapshot["snapshot"]["state_tick"]
		if int(parsed["state_tick"]) < pending_tick or (int(parsed["state_tick"]) == pending_tick and (snapshot != pending_snapshot["snapshot"] or player != pending_snapshot["player"])):
			return {"ok": true, "applied": false, "pending": true}
	var identity: Array = [snapshot["motion_revision"], snapshot["session_epoch"], snapshot["world_epoch"], snapshot["world_id"], snapshot["collision_revision"]]
	if not _identity.is_empty() and _identity != identity:
		return {"ok": false, "error": "prediction_identity_mismatch"}
	if int(parsed["state_tick"]) <= last_state_tick:
		parsed["applied"] = false
		return parsed
	if int(parsed["resolved_sequence"]) < last_resolved_sequence:
		return {"ok": false, "error": "stale_resolved_sequence"}
	var cursor_error: String = _cursor_error(parsed["cursor"])
	if not cursor_error.is_empty():
		return {"ok": false, "error": cursor_error}
	parsed["applied"] = true
	return parsed

func apply_snapshot(snapshot: Dictionary, player: Dictionary, body: Node3D) -> Dictionary:
	var parsed: Dictionary = validate_snapshot(snapshot, player, body)
	if not parsed.get("ok", false) or not parsed.get("applied", false):
		return parsed
	var result: Dictionary = reconcile(body, parsed["checkpoint"], parsed["state_tick"], parsed["resolved_sequence"], parsed["cursor"])
	if result.get("ok", false) and result.get("applied", false):
		_identity = [snapshot["motion_revision"], snapshot["session_epoch"], snapshot["world_epoch"], snapshot["world_id"], snapshot["collision_revision"]]
		pending_snapshot.clear()
	elif result.get("error") in ["motion_collision_revision_mismatch", "collision_geometry_unavailable"]:
		if pending_snapshot.is_empty() or int(snapshot["state_tick"]) >= int(pending_snapshot["snapshot"]["state_tick"]):
			pending_snapshot = {"snapshot": snapshot.duplicate(true), "player": player.duplicate(true)}
	return result

func retry_pending(body: Node3D) -> Dictionary:
	if pending_snapshot.is_empty():
		return {"ok": true, "applied": false}
	return apply_snapshot(pending_snapshot["snapshot"], pending_snapshot["player"], body)

func _cursor_error(cursor: Dictionary) -> String:
	var sequence: int = cursor["sequence"]
	if sequence < int(_last_cursor["sequence"]):
		return "stale_input_cursor"
	if sequence == int(_last_cursor["sequence"]) and not bool(cursor["complete"]):
		if bool(_last_cursor["complete"]) or int(cursor["step_index"]) < int(_last_cursor["step_index"]) or (int(cursor["step_index"]) == int(_last_cursor["step_index"]) and float(cursor["seconds"]) < float(_last_cursor["seconds"])):
			return "stale_input_cursor"
	if bool(cursor["complete"]):
		return ""
	var known_sequence: bool = false
	for frame: Dictionary in records:
		if int(frame["sequence"]) != sequence:
			continue
		known_sequence = true
		if int(frame["step_index"]) == int(cursor["step_index"]):
			return "input_cursor_out_of_range" if float(cursor["seconds"]) > float(frame["command"]["seconds"]) else ""
	if known_sequence and not _history_evicted and cursor != _last_cursor:
		return "input_cursor_out_of_range"
	return ""

func mark_sent(sequence: int) -> void:
	var step_index: int = 0
	for frame: Dictionary in records:
		if int(frame["sequence"]) == 0:
			frame["sequence"] = sequence
			frame["step_index"] = step_index
			step_index += 1

## A newer state tick is authoritative even when its command watermark repeats.
## Unknown/evicted prefixes take an explicit baseline instead of refusing the
## correction. A failed replay restores the baseline and clears uncertain history.
func reconcile(body: Node3D, checkpoint: Dictionary, state_tick: int, resolved_sequence: int, cursor: Dictionary) -> Dictionary:
	if state_tick <= last_state_tick:
		return {"ok": true, "applied": false, "replayed": 0}
	if resolved_sequence < last_resolved_sequence:
		return {"ok": false, "error": "stale_resolved_sequence"}
	var cursor_error: String = _cursor_error(cursor)
	if not cursor_error.is_empty():
		return {"ok": false, "error": cursor_error}
	if not (body.get("static_query") as Callable).is_valid():
		return {"ok": false, "error": "collision_geometry_unavailable"}
	var original: Dictionary = body.call("capture_motion_checkpoint")
	var restored: Dictionary = body.call("restore_motion_checkpoint", checkpoint)
	if not restored.get("ok", false):
		return restored
	var baseline: Dictionary = body.call("capture_motion_checkpoint")
	var sequence: int = int(cursor["sequence"])
	var known: bool = sequence == 0 or sequence == int(_last_cursor["sequence"])
	var compatible: bool = true
	for frame: Dictionary in records:
		known = known or int(frame["sequence"]) == sequence
		compatible = compatible and frame["checkpoint"]["configuration"] == checkpoint["configuration"] and frame["checkpoint"]["collision_revision"] == checkpoint["collision_revision"]
	if not known or _history_evicted or not compatible:
		records.clear()
		_history_evicted = false
		diagnostic = "prediction_baseline_resynchronized" if compatible else "prediction_history_revision_changed"
		last_state_tick = state_tick
		last_resolved_sequence = resolved_sequence
		_last_cursor = cursor.duplicate(true)
		return {"ok": true, "applied": true, "replayed": 0, "baseline": true, "correction": body.global_position - (original["position"] as Vector3)}
	var pending: Array[Dictionary] = []
	for frame: Dictionary in records:
		var record_sequence: int = frame["sequence"]
		var step_index: int = frame["step_index"]
		if record_sequence != 0 and record_sequence < sequence:
			continue
		var command: Dictionary = frame["command"].duplicate(true)
		if record_sequence == sequence and record_sequence != 0:
			if bool(cursor["complete"]) or step_index < int(cursor["step_index"]):
				continue
			if step_index == int(cursor["step_index"]):
				var consumed: float = float(cursor["seconds"])
				if consumed >= float(command["seconds"]):
					continue
				command["seconds"] = float(command["seconds"]) - consumed
				if consumed > 0.0:
					command["jump"] = false
		var replayed: Dictionary = body.call("replay_motion", command)
		if not replayed.get("ok", false):
			body.call("restore_motion_checkpoint", baseline)
			records.clear()
			diagnostic = "prediction_replay_rejected:" + str(replayed.get("error", "unknown"))
			last_state_tick = state_tick
			last_resolved_sequence = resolved_sequence
			_last_cursor = cursor.duplicate(true)
			return {"ok": true, "applied": true, "replayed": 0, "baseline": true, "correction": body.global_position - (original["position"] as Vector3)}
		var retained: Dictionary = frame.duplicate(true)
		# Keep the original command duration/identity: a later cursor reports
		# absolute consumed time, not time relative to this replayed suffix.
		retained["checkpoint"] = body.call("capture_motion_checkpoint")
		pending.append(retained)
	records = pending
	diagnostic = ""
	last_state_tick = state_tick
	last_resolved_sequence = resolved_sequence
	_last_cursor = cursor.duplicate(true)
	return {"ok": true, "applied": true, "replayed": pending.size(), "baseline": false, "correction": body.global_position - (original["position"] as Vector3)}
