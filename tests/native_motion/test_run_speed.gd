extends SceneTree
## UNB-014: raw move input through OVWorldMovementStep and OVMovementStep runs
## the core's original ground run rule, and agrees exactly with the intent API
## given the same target. tests/native/run_speed_test.cpp holds the full
## parity table against the 2015 client.

const SECONDS: float = 0.032
## [move, expected speed, winning axis]; +y is forward.
const TABLE: Array = [
	[Vector2(0, 1), 6.0, "forward"], [Vector2(0, -1), 5.0, "backward"],
	[Vector2(1, 0), 6.0, "side"], [Vector2(-1, 0), 6.0, "side"],
	[Vector2(1, 1), 6.0, "side"], [Vector2(-1, 1), 6.0, "side"],
	[Vector2(1, -1), 6.0, "side"], [Vector2(-1, -1), 6.0, "side"],
	[Vector2(0.5, 0.5), 3.0, "side"], [Vector2(0.25, 0.75), 4.5, "forward"],
	[Vector2(0.3, -0.6), 3.0, "backward"], [Vector2(0, 0), 0.0, "none"],
]

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	for yaw: float in [0.0, 0.5, -2.0]:
		for row: Array in TABLE:
			_check_target(row[0], yaw, row[1], row[2])
			for start: Vector3 in [Vector3.ZERO, -Vector3(OVWorldMovementStep.run_target(row[0], yaw)["velocity"])]:
				_check_world_step(row[0], yaw, start)
				_check_movement_step(row[0], yaw, start)
	_check_forward_from_rest()
	_check_rejections()
	print(JSON.stringify({"scope": "native_motion_run_speed", "checks": checks, "failures": failures, "ok": failures == 0}))
	if failures == 0:
		print("NATIVE_MOTION_RUN_SPEED_OK")
	quit(0 if failures == 0 else 1)

func _check_target(move: Vector2, yaw: float, speed: float, axis: String) -> void:
	var target: Dictionary = OVWorldMovementStep.run_target(move, yaw)
	var velocity: Vector3 = target["velocity"]
	_check(absf(float(target["speed"]) - speed) < 1e-6 and target["axis"] == axis, "run_target_speed_axis_%s" % move)
	var expected: Vector3 = Vector3.ZERO
	if move != Vector2.ZERO:
		expected = Basis(Vector3.UP, yaw) * (Vector3(move.x, 0, -move.y).normalized() * speed)
	_check(velocity.distance_to(expected) < 1e-5 and velocity.y == 0.0, "run_target_direction_%s_%s" % [move, yaw])

func _state(velocity: Vector3) -> OVMotionState:
	var state: OVMotionState = OVMotionState.new()
	state.velocity = velocity
	state.grounded = true
	state.static_grounded = true
	return state

func _check_world_step(move: Vector2, yaw: float, start: Vector3) -> void:
	var queries: Dictionary = {"a": Callable(self, "_ground")}
	var intent: Vector3 = OVWorldMovementStep.run_target(move, yaw)["velocity"]
	# A sprint flag on the command is ignored: it never changes the run speed.
	var raw_state: OVMotionState = _state(start)
	var before: Dictionary = raw_state.snapshot()
	var raw: Dictionary = OVWorldMovementStep.advance({"a": raw_state}, {"a": {"interval_start": true, "interval_seconds": SECONDS, "move": move, "yaw": yaw, "jump": false, "sprint": true}}, queries, SECONDS, {}, -1, true)
	var built: Dictionary = OVWorldMovementStep.advance({"a": _state(start)}, {"a": {"interval_start": true, "interval_seconds": SECONDS, "intent": intent, "jump": false}}, queries, SECONDS, {}, -1, true)
	_check(raw.get("ok", false) and built.get("ok", false), "world_step_ok_%s" % move)
	if not (raw.get("ok", false) and built.get("ok", false)):
		return
	_check(raw["states"]["a"].snapshot() == built["states"]["a"].snapshot(), "world_step_move_equals_intent_%s_%s" % [move, yaw])
	_check(raw["prepared"] == built["prepared"], "world_step_prepared_equal_%s" % move)
	_check(raw_state.snapshot() == before, "world_step_input_unchanged_%s" % move)
	var limit: float = 360.0 / 9.0 * SECONDS
	var change: Vector3 = Vector3(raw["prepared"]["a"]) - start
	change.y = 0.0
	var expected: Vector3 = (intent - start).limit_length(limit)
	_check(change.distance_to(expected) < 1e-4, "world_step_change_clamped_to_run_force_%s" % move)
	var d: Dictionary = raw["diagnostics"]["actors"]["a"]
	var b: Dictionary = built["diagnostics"]["actors"]["a"]
	_check(d["run_speed"]["present"] and d["run_speed_axis"]["value"] == OVWorldMovementStep.run_target(move, yaw)["axis"], "world_step_records_run_cap_%s" % move)
	_check(not b["run_speed"]["present"] and not b["run_speed_axis"]["present"], "intent_caller_has_no_run_cap_%s" % move)
	_check(absf(float(d["run_acceleration_limit"]["value"]) - 40.0) < 1e-9, "world_step_records_run_limit_%s" % move)
	_check(Vector3(d["input_intent"]["value"]) == intent, "world_step_records_target_%s" % move)

func _check_movement_step(move: Vector2, yaw: float, start: Vector3) -> void:
	var step: OVMovementStep = OVMovementStep.new()
	var intent: Vector3 = OVWorldMovementStep.run_target(move, yaw)["velocity"]
	var query: Callable = Callable(self, "_ground")
	var raw: Dictionary = step.advance_move(_state(start), move, yaw, false, SECONDS, [], query)
	var built: Dictionary = step.advance(_state(start), intent, false, SECONDS, [], query)
	_check(raw.get("ok", false) and built.get("ok", false), "movement_step_ok_%s" % move)
	if not (raw.get("ok", false) and built.get("ok", false)):
		return
	_check(raw["state"].snapshot() == built["state"].snapshot(), "movement_step_move_equals_intent_%s_%s" % [move, yaw])
	_check(raw["intent_velocity"] == built["intent_velocity"], "movement_step_reports_target_%s" % move)

## Measured speed from rest with forward held: 1.28 m/s per tick up to 6.
func _check_forward_from_rest() -> void:
	var step: OVMovementStep = OVMovementStep.new()
	var state: OVMotionState = _state(Vector3.ZERO)
	var speeds: Array[float] = []
	for index: int in 8:
		var result: Dictionary = step.advance_move(state, Vector2(0, 1), 0.0, false, SECONDS, [], Callable(self, "_ground"))
		if not result.get("ok", false):
			_check(false, "forward_from_rest_step_ok")
			return
		state = result["state"]
		speeds.append(-state.velocity.z)
	var expected: Array[float] = [1.28, 2.56, 3.84, 5.12, 6.0, 6.0, 6.0, 6.0]
	for index: int in expected.size():
		_check(absf(speeds[index] - expected[index]) < 0.001, "forward_from_rest_tick_%d" % index)

func _check_rejections() -> void:
	var queries: Dictionary = {"a": Callable(self, "_ground")}
	for command: Dictionary in [
		{"interval_start": true, "interval_seconds": SECONDS, "move": Vector2(NAN, 1), "jump": false},
		{"interval_start": true, "interval_seconds": SECONDS, "move": Vector2(0, 1), "yaw": INF, "jump": false},
		{"interval_start": true, "interval_seconds": SECONDS, "move": [0.0, 1.0], "jump": false},
		{"interval_start": true, "interval_seconds": SECONDS, "move": Vector2(0, 1), "intent": Vector3(6, 0, 0), "jump": false},
	]:
		var state: OVMotionState = _state(Vector3(1, 0, 0))
		var before: Dictionary = state.snapshot()
		var result: Dictionary = OVWorldMovementStep.advance({"a": state}, {"a": command}, queries, SECONDS, {})
		_check(not result.get("ok", true) and result.get("error") == "movement_input_invalid", "world_step_rejects_%s" % str(command.keys()))
		_check(state.snapshot() == before, "rejected_input_leaves_state")
	var bad: Dictionary = OVMovementStep.new().advance_move(_state(Vector3.ZERO), Vector2(INF, 0), 0.0, false, SECONDS, [], Callable(self, "_ground"))
	_check(not bad.get("ok", true) and bad.get("error") == "movement_input_invalid", "movement_step_rejects_non_finite_move")
	var clamped: Dictionary = OVWorldMovementStep.run_target(Vector2(0, 4), 0.0)
	_check(float(clamped["speed"]) == 6.0, "run_target_clamps_input")

func _ground(origin: Vector3, motion: Vector3, _grounded: bool) -> Dictionary:
	var target: Vector3 = origin + motion
	var grounded: bool = target.y <= 0.0
	if grounded:
		target.y = 0.0
	return {"ok": true, "position": target, "grounded": grounded, "normal": Vector3.UP}

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("NATIVE_MOTION_ASSERTION_FAILED " + label)
