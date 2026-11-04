extends RefCounted
## Owns one player's admitted control intervals, not physical state.
## Admission is atomic. Only consume() advances the resolved watermark.
## A bounded future queue replaces cumulative wall-clock credit, so idle time
## cannot finance more simulated movement than the fixed world clock permits.

const MAX_QUEUED_SECONDS: float = 0.25
const MAX_QUEUED_STEPS: int = 64
const EPSILON: float = 0.000000001

var admitted_sequence: int = 0
var resolved_sequence: int = 0
var queued_seconds: float = 0.0
var _queue: Array[Dictionary] = []
var _jump_held: bool = false
var _look: Vector2 = Vector2.ZERO
var _progress_sequence: int = 0
var _progress_step: int = 0
var _progress_seconds: float = 0.0

## Exact consumed prefix within a not-yet-complete batch. Sequence gaps and
## held idle time do not change command identity or fabricate elapsed input.
func cursor() -> Dictionary:
	return {"sequence": maxi(resolved_sequence, _progress_sequence), "step_index": _progress_step, "seconds": _progress_seconds, "complete": _progress_sequence <= resolved_sequence}

func held_jump() -> bool:
	return _jump_held

func admit(body: Dictionary) -> Dictionary:
	var raw_sequence: Variant = body.get("sequence")
	if not (raw_sequence is int or raw_sequence is float):
		return {"ok": false, "error": "input_sequence_invalid"}
	var sequence_value: float = float(raw_sequence)
	if not is_finite(sequence_value) or sequence_value != floorf(sequence_value) or sequence_value < 1.0 or sequence_value >= 9007199254740991.0:
		return {"ok": false, "error": "input_sequence_invalid"}
	var sequence: int = int(sequence_value)
	if sequence <= admitted_sequence:
		return {"ok": false, "error": "stale_input_sequence"}
	var raw_steps: Variant = body.get("steps")
	if not (raw_steps is Array) or raw_steps.is_empty() or raw_steps.size() > 16:
		return {"ok": false, "error": "input_steps_invalid"}
	var commands: Array[Dictionary] = []
	var total: float = 0.0
	for raw_step: Variant in raw_steps:
		if not (raw_step is Dictionary):
			return {"ok": false, "error": "input_steps_invalid"}
		var seconds: Variant = raw_step.get("seconds")
		if not (seconds is int or seconds is float) or not is_finite(float(seconds)) or float(seconds) <= 0.0 or float(seconds) > 0.05:
			return {"ok": false, "error": "input_duration_invalid"}
		var move_raw: Variant = raw_step.get("move")
		var look_raw: Variant = raw_step.get("look")
		if not (move_raw is Array) or move_raw.size() != 2 or not (look_raw is Array) or look_raw.size() != 2:
			return {"ok": false, "error": "input_vector_shape_rejected"}
		for value: Variant in [move_raw[0], move_raw[1], look_raw[0], look_raw[1]]:
			if not (value is int or value is float) or not is_finite(float(value)) or absf(float(value)) > 1.0:
				return {"ok": false, "error": "input_non_finite_or_out_of_range"}
		var jump: Variant = raw_step.get("jump", false)
		var sprint: Variant = raw_step.get("sprint", false)
		if not (jump is bool) or not (sprint is bool):
			return {"ok": false, "error": "input_flag_type_rejected"}
		var move: Vector2 = Vector2(float(move_raw[0]), float(move_raw[1]))
		if move.length_squared() > 1.000001:
			return {"ok": false, "error": "movement_envelope_exceeded"}
		commands.append({"sequence": sequence, "step_index": commands.size(), "duration_seconds": float(seconds), "consumed_seconds": 0.0, "seconds": float(seconds), "move": move,
			"look": Vector2(float(look_raw[0]), float(look_raw[1])), "jump": jump, "sprint": sprint})
		total += float(seconds)
	if total > 0.2 + EPSILON:
		return {"ok": false, "error": "input_duration_exceeded"}
	if queued_seconds + total > MAX_QUEUED_SECONDS + EPSILON or _queue.size() + commands.size() > MAX_QUEUED_STEPS:
		return {"ok": false, "error": "input_time_budget_exceeded"}
	commands.back()["batch_end"] = true
	_queue.append_array(commands)
	queued_seconds += total
	admitted_sequence = sequence
	return {"ok": true}

## Consumes at most one world's fixed-step duration, including idle remainder.
## Jump presses are consumed even while airborne; holding cannot re-arm them.
func consume(seconds: float) -> Array[Dictionary]:
	var result: Array[Dictionary] = []
	var remaining: float = seconds
	while remaining > 0.0 and not _queue.is_empty():
		var command: Dictionary = _queue[0]
		var duration: float = minf(remaining, float(command["seconds"]))
		_progress_sequence = int(command["sequence"])
		_progress_step = int(command["step_index"])
		_progress_seconds = minf(float(command["duration_seconds"]), float(command["consumed_seconds"]) + duration)
		command["consumed_seconds"] = _progress_seconds
		var jump: bool = bool(command["jump"]) and not _jump_held
		_jump_held = bool(command["jump"])
		_look = command["look"]
		result.append({"seconds": duration, "move": command["move"], "look": _look,
			"jump": jump, "sprint": command["sprint"], "sequence": command["sequence"],
			"batch_end": bool(command.get("batch_end", false)) and _progress_seconds == float(command["duration_seconds"])})
		remaining = maxf(0.0, remaining - duration)
		queued_seconds = maxf(0.0, queued_seconds - duration)
		command["seconds"] = maxf(0.0, float(command["duration_seconds"]) - _progress_seconds)
		if float(command["seconds"]) <= 0.0:
			_queue.pop_front()
			if bool(command.get("batch_end", false)):
				resolved_sequence = int(command["sequence"])
		else:
			_queue[0] = command
	if _queue.is_empty():
		queued_seconds = 0.0
	if remaining > 0.0:
		result.append({"seconds": remaining, "move": Vector2.ZERO, "look": _look,
			"jump": false, "sprint": false})
	return result
