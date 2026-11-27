extends SceneTree

const SourceCheckpoint = preload("res://tests/reference/motion/authoritative_checkpoint.gd")
const SourceState = preload("res://tests/reference/motion/movement_state.gd")
const SourceStep = preload("res://tests/reference/motion/movement_step.gd")
const SourceWorld = preload("res://tests/reference/motion/world_movement_step.gd")

class ReplayBody extends Node3D:
	var checkpoint: Dictionary = {}
	var static_query: Callable

	func capture_motion_checkpoint() -> Dictionary:
		return checkpoint.duplicate(true)

	func restore_motion_checkpoint(value: Dictionary) -> Dictionary:
		if value.get("collision_revision") != "fixture":
			return {"ok": false, "error": "motion_collision_revision_mismatch"}
		checkpoint = value.duplicate(true)
		global_position = checkpoint.get("position", Vector3.ZERO)
		return {"ok": true}

	func replay_motion(_command: Dictionary) -> Dictionary:
		return {"ok": true}

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var native_checkpoint: RefCounted = ClassDB.instantiate("OVAuthoritativeCheckpoint") as RefCounted
	var native_state: RefCounted = ClassDB.instantiate("OVMotionState") as RefCounted
	var native_peer: RefCounted = ClassDB.instantiate("OVPeerMotionContext") as RefCounted
	var native_replay: RefCounted = ClassDB.instantiate("OVPredictionReplay") as RefCounted
	_check(native_checkpoint != null and native_state != null and native_peer != null and native_replay != null, "native_motion_classes_registered")
	if native_checkpoint == null or native_state == null or native_peer == null or native_replay == null:
		_finish()
		return

	var template: Dictionary = {"configuration": [4.0], "position": Vector3.ZERO, "contact_time": 0.25, "jump_requested": true}
	var snapshot: Dictionary = _wire(4, "epoch-a", 1, {"sequence": 2, "step_index": 0, "seconds": 0.01, "complete": false})
	var source: Dictionary = SourceCheckpoint.parse(snapshot, snapshot["players"][0], template)
	var native: Dictionary = native_checkpoint.call("parse", snapshot, snapshot["players"][0], template)
	_check(native == source, "checkpoint_parse_exact_source_differential")
	var json_snapshot: Dictionary = JSON.parse_string(JSON.stringify(snapshot))
	var json_parsed: Dictionary = native_checkpoint.call("parse", json_snapshot, json_snapshot["players"][0], template)
	_check(json_parsed.get("ok", false), "checkpoint_accepts_exact_json_revision")
	json_snapshot["motion_revision"] = true
	_check(native_checkpoint.call("snapshot_identity_error", json_snapshot) == "motion_upgrade_required", "checkpoint_rejects_boolean_revision")
	_check(template["position"] == Vector3.ZERO and template["jump_requested"], "checkpoint_template_untouched")

	var invalid_rotation: Dictionary = _wire(5, "epoch-a", 2, _complete(2))
	invalid_rotation["players"][0]["rotation"] = [0.0, 0.0, 0.0, 0.0]
	var source_rotation_error: Dictionary = SourceCheckpoint.parse(invalid_rotation, invalid_rotation["players"][0], template)
	var native_rotation_error: Dictionary = native_checkpoint.call("parse", invalid_rotation, invalid_rotation["players"][0], template)
	_check(native_rotation_error == source_rotation_error and native_rotation_error["error"] == "authoritative_rotation_invalid", "invalid_rotation_exact_source_differential")

	var stale_epoch: Dictionary = snapshot.duplicate(true)
	stale_epoch["session_epoch"] = "epoch-b"
	var body: ReplayBody = ReplayBody.new()
	root.add_child(body)
	body.checkpoint = template.duplicate(true)
	body.checkpoint["collision_revision"] = "fixture"
	body.static_query = Callable(self, "_floor")
	var model: Object = native_replay
	var accepted: Dictionary = model.call("validate_snapshot", snapshot, snapshot["players"][0], body)
	model.call("record", {"seconds": 0.02, "jump": false}, template)
	model.call("mark_sent", 2)
	var before: Dictionary = body.checkpoint
	var bad_cursor_wire: Dictionary = _wire(5, "epoch-a", 2, {"sequence": 2, "step_index": 15, "seconds": 0.0, "complete": false})
	var bad_cursor: Dictionary = model.call("validate_snapshot", bad_cursor_wire, bad_cursor_wire["players"][0], body)
	_check(accepted["ok"] and accepted["applied"], "new_snapshot_cursor_admitted")
	_check(not bad_cursor["ok"] and bad_cursor["error"] == "input_cursor_out_of_range", "partial_cursor_range_rejected")
	_check(body.checkpoint == before and model.get("last_state_tick") == -1, "rejected_snapshot_does_not_mutate_body_or_history")
	_check(model.call("accepts_identity", stale_epoch), "validation_without_commit_does_not_bind_identity")
	var committed: Dictionary = model.call("apply_snapshot", snapshot, snapshot["players"][0], body)
	_check(committed.get("ok", false) and committed.get("applied", false), "baseline_snapshot_committed")
	_check(not model.call("accepts_identity", stale_epoch), "committed_session_epoch_change_rejected")

	# Protects: OVMotionState snapshot/restore keeps every field, the jump counters included.
	# Truth: hand-written values; the snapshot must return exactly what was restored.
	var state_values: Dictionary = {"position": Vector3(1, 2, 3), "velocity": Vector3(4, 5, 6), "vertical_velocity": -2.0, "grounded": true, "static_grounded": false, "player_grounded": true, "ceiling": false, "contact_time": 0.25, "support_session_id": "support-a", "jump_delay": 4, "jump_since_contact": 2, "jump_presses": 1, "jump_contact_timer": 3}
	native_state.call("restore", state_values)
	_check(native_state.call("snapshot") == state_values, "motion_state_round_trip_exact")
	var peer_positions: Array[Vector3] = [Vector3(1, 0, 0)]
	var peer_ids: Array[String] = ["peer-a"]
	var peer_states: Array = [native_state]
	native_peer.call("replace", peer_positions, peer_ids, peer_states, 7)
	_check(native_peer.call("remaining") == 0.2, "peer_horizon_starts_at_full_budget")
	native_peer.call("commit", peer_positions, peer_states, 0.125)
	_check(native_peer.call("remaining") == 0.2 - 0.125, "peer_horizon_consumes_command_duration")
	native_peer.call("replace", [], [], [], 6)
	_check(native_peer.call("get_state_tick") == 7, "stale_peer_epoch_tick_is_ignored")
	var peer_copy: Dictionary = native_peer.call("snapshot")
	var restored_peer: RefCounted = ClassDB.instantiate("OVPeerMotionContext") as RefCounted
	restored_peer.call("restore", peer_copy)
	_check(restored_peer.call("snapshot") == peer_copy, "peer_context_checkpoint_round_trip")

	var presentation: RefCounted = ClassDB.instantiate("OVSupportPresentation") as RefCounted
	var motion: Dictionary = {"samples": [{"time": 1.0, "position": Vector3.ZERO, "rotation": Quaternion.IDENTITY, "velocity": Vector3(2, 0, 0)}, {"time": 2.0, "position": Vector3(2, 0, 0), "rotation": Quaternion.IDENTITY, "velocity": Vector3(2, 0, 0)}]}
	var sampled: Dictionary = presentation.call("sample", motion, 1.5, 0.0, Vector3.ZERO)
	_check(sampled["position"] == Vector3(1, 0, 0) and sampled["velocity"] == Vector3(2, 0, 0), "support_presentation_interpolation")

	var world: RefCounted = ClassDB.instantiate("OVWorldMovementStep") as RefCounted
	var unsupported: Dictionary = world.call("advance", {}, {}, {}, 0.032, {})
	_check(unsupported.get("ok", false), "empty_world_step_completes")
	_test_world_steps(world)
	_test_single_mover()
	_test_air_jump(world)
	_test_jump_impulse(world)
	body.free()
	_check_noclip_step()
	_finish()

func _wire(tick: int, session: String, resolved: int, cursor: Dictionary) -> Dictionary:
	return {"state_tick": tick, "motion_revision": 1, "session_epoch": session, "world_epoch": 1, "world_id": "Hub2012", "collision_revision": "fixture", "players": [{"position": [1.0, 2.0, 3.0], "velocity": [4.0, 5.0, 6.0], "rotation": [0.0, 0.0, 0.0, 1.0], "vertical_velocity": -2.0, "grounded": true, "sequence": resolved, "contact_state": {"static_grounded": false, "player_grounded": true, "ceiling": false, "support_session_id": "peer-a"}, "input_cursor": cursor}]}

func _complete(sequence: int) -> Dictionary:
	return {"sequence": sequence, "step_index": 0, "seconds": 0.0, "complete": true}

func _floor(origin: Vector3, motion: Vector3, _grounded: bool) -> Dictionary:
	return {"ok": true, "position": origin + motion, "grounded": false}

func _ground(origin: Vector3, motion: Vector3, _grounded: bool) -> Dictionary:
	var target: Vector3 = origin + motion
	var grounded: bool = target.y <= 0.0
	if grounded:
		target.y = 0.0
	return {"ok": true, "position": target, "grounded": grounded}

## Protects: OVWorldMovementStep.advance matches the GDScript reference step exactly, including
## the jump rule and the jump counters it writes into the next state, from a new actor's counters
## (jump_since_contact 15: no jump on its first tick), settled counters (zeros: the edge-grace
## jump of an airborne actor), a running jump delay and a spent grace.
## Truth: tests/reference/motion/world_movement_step.gd, whose jump_tick() is written from the
## 2015 rule (Player::updateMove 0x4945c2..0x495b3f, canJump 0x48a12f..0x48a172), not from the
## native code.
func _test_world_steps(world: Object) -> void:
	var counter_presets: Array[Dictionary] = [{}, {"jump_since_contact": 0}, {"jump_delay": 3, "jump_since_contact": 0},
		{"jump_since_contact": 8, "jump_presses": 1, "jump_contact_timer": 4}]
	for positions: Array in [[Vector3.ZERO], [Vector3(0, 2, 0)], [Vector3.ZERO, Vector3(1, 0, 0)], [Vector3.ZERO, Vector3(0, 1.8, 0)]]:
		for counters: Dictionary in counter_presets:
			for jump: bool in [false, true]:
				_world_step_case(world, positions, counters, jump)

func _world_step_case(world: Object, positions: Array, counters: Dictionary, jump: bool) -> void:
		var original: Dictionary = {}
		var native: Dictionary = {}
		var commands: Dictionary = {}
		var queries: Dictionary = {}
		for index: int in positions.size():
			var id: String = "actor-%d" % index
			var state = SourceState.new()
			state.position = positions[index]
			state.grounded = state.position.y == 0.0
			state.static_grounded = state.grounded
			for field: String in counters:
				state.set(field, int(counters[field]))
			original[id] = state
			var native_state = ClassDB.instantiate("OVMotionState")
			native_state.restore(state.snapshot())
			native[id] = native_state
			commands[id] = {"interval_start": true, "interval_seconds": 0.032, "intent": Vector3(4, 0, 0), "jump": jump}
			queries[id] = Callable(self, "_ground")
		var expected: Dictionary = SourceWorld.advance(original, commands, queries, 0.032, {})
		var actual: Dictionary = world.call("advance", native, commands, queries, 0.032, {})
		_check(actual.get("ok", false) == expected.get("ok", false), "world_step_status_matches")
		if not expected.get("ok", false) or not actual.get("ok", false):
			_check(actual == expected, "world_step_error_matches")
			return
		for id: String in original:
			_check(actual.states[id].snapshot() == expected.states[id].snapshot(), "world_step_state_exact_" + id)
			_check(original[id].snapshot() == native[id].snapshot(), "world_step_inputs_untouched_" + id)
		for key: String in ["prepared", "support_ids", "launched", "events", "impact_velocities"]:
			_check(actual.get(key) == expected.get(key), "world_step_result_exact_" + key)

## Protects: the jump gate of the mid-air jump on both the native step and the GDScript reference:
## with jump_count 2 a new actor on the ground holding the key does not jump on its first tick
## (canJump needs since_contact below 8, a new actor has 15), jumps on tick 2, and jumps once more
## in the air only after releasing the key and 10 more airborne ticks; with jump_count 1 it never
## jumps in the air. The native and reference states agree on every tick.
## Truth: hand-derived from canJump (0x48a147..0x48a172: presses non-zero and even, presses below
## 2 * jump_count, since_contact - 8 >= delay) with the new-actor start of 0x48c994 and the update
## order of Player::updateMove (release bump 0x495b2e, airborne count 0x495b28, jump 0x4959a5..0x4959cb).
## Ticks (1-based), key held on 1, 2, then released on 3, held from 4:
##   tick 1: contact, since 15 is not below 8: no jump; the contact tick sets since 0.
##   tick 2: delay 0, since 0 below 8: ground jump; delay 10, since 8, presses 1.
##   tick 3: airborne, key released: no jump (presses odd); since 9, presses 2.
##   tick 3 + k (k >= 1): since before the check is 8 + k; the air jump needs 8 + k - 8 >= 10,
##   so k = 10: tick 13 (tick 12 has 9 < 10 and is refused). Then presses 3: no further jump.
## The jump lasts 2 * (85 / 9) / 20 / 0.032 = 29.5 ticks, so the actor is airborne on tick 13.
func _test_air_jump(world: Object) -> void:
	for count: int in [2, 1]:
		var original: Dictionary = {"a": SourceState.new()}
		original["a"].grounded = true
		original["a"].static_grounded = true
		var native_state: Object = ClassDB.instantiate("OVMotionState")
		native_state.restore(original["a"].snapshot())
		var native: Dictionary = {"a": native_state}
		var expected_ticks: Array[int] = []
		var actual_ticks: Array[int] = []
		var airborne_at_13: bool = false
		for tick: int in range(1, 17):
			var held: bool = tick != 3
			var command: Dictionary = {"interval_start": true, "interval_seconds": 0.032, "intent": Vector3.ZERO, "jump": held,
				"jump_delay_ticks": 10, "jump_skip_contacts_max": 8, "jump_count": count}
			var commands: Dictionary = {"a": command}
			var queries: Dictionary = {"a": Callable(self, "_ground")}
			var expected: Dictionary = SourceWorld.advance(original, commands, queries, 0.032, {})
			var actual: Dictionary = world.call("advance", native, commands, queries, 0.032, {})
			_check(expected.get("ok", false) and actual.get("ok", false), "air_jump_step_ok_%d_%d" % [count, tick])
			if not (expected.get("ok", false) and actual.get("ok", false)):
				return
			_check(actual.states["a"].snapshot() == expected.states["a"].snapshot(), "air_jump_state_exact_%d_%d" % [count, tick])
			if bool(expected.launched["a"]):
				expected_ticks.append(tick)
			if bool(actual.launched["a"]):
				actual_ticks.append(tick)
			if tick == 13:
				airborne_at_13 = (expected.states["a"] as Object).position.y > 0.0
			original = expected.states
			native = actual.states
		var want: Array[int] = [2]
		if count == 2:
			want.append(13)
		_check(airborne_at_13, "air_jump_actor_is_airborne_on_tick_13_%d" % count)
		_check(expected_ticks == want, "air_jump_reference_ticks_%d: %s" % [count, str(expected_ticks)])
		_check(actual_ticks == want, "air_jump_native_ticks_%d: %s" % [count, str(actual_ticks)])

## A ground whose surface normal is (0.6, 0.8, 0) wherever the actor stands on it.
func _slope(origin: Vector3, motion: Vector3, _grounded: bool) -> Dictionary:
	var target: Vector3 = origin + motion
	var grounded: bool = target.y <= 0.0
	if grounded:
		target.y = 0.0
	var result: Dictionary = {"ok": true, "position": target, "grounded": grounded}
	if grounded:
		result["normal"] = Vector3(0.6, 0.8, 0.0)
	return result

## Protects: the original jump impulse rule on the native step and the GDScript reference, which agree
## exactly: every ground jump includes the tick's gravity term, a slope jump adds the horizontal part only
## into the normal, an edge-grace jump with the key held since the ground keeps a downward vy, a mid-air
## jump (presses > 0 before the jump) starts from vy 0, a held key above maxJumpSpeed that canJump refuses
## runs the counter block, and one that canJump allows is refused and keeps every counter.
## Truth: hand-derived from Player::updateMove 0x494566..0x494591, 0x494bef..0x494c27, 0x4954b6..0x4954f7,
## 0x4955fe, 0x49560a, 0x495953..0x495977, 0x494bbf, 0x494be2 -> 0x495ae2, 0x494c0a -> 0x495b47 (impulse 85 / 9, gravity term
## 20 * 0.032 = 0.64, run step 360 / 9 * 0.032 = 1.28):
##   flat from rest: vy = 0 - 0.64 + 85/9.   slope (0.6, 0.8), intent +x: vy -0.64 + 0.8 * 85/9,
##   x = 1.28 + 0.6 * 85/9; intent -x: x = -1.28.
##   edge grace at y 2, vy -5, counters 0: ground branch, vy = -5 - 0.64 + 85/9.
##   mid-air at y 2, vy -5, N = 2, counters {delay 0, since 9, presses 2, timer 3}: vy = 0 - 0.64 + 85/9.
##   airborne at y 2, vy 3, max_jump_speed 2, counters {delay 3, since 4, presses 0, timer 2}, key held:
##   timer 3 (presses 0 stays, key held); canJump fails (delay 3 != 0, presses 0), so the airborne block
##   runs: since 5, no release bump (key held) -> {3, 5, 0, 3}; not launched, vy = 3 - 0.64.
##   on static ground (static ground needs vy <= 0), vy 0 above max_jump_speed -1, counters {3, 4, 0, 0},
##   key held: timer 0; canJump fails, so the contact block runs: delay 2, since 0, presses 0 ->
##   {2, 0, 0, 0}; not launched on static ground, vy = 0.
##   airborne at y 2, vy 3, max 2, counters {0, 4, 1, 2}, key held: timer 3; canJump passes (delay 0,
##   since 4 < 8), so the jump is refused and the block skipped -> {0, 4, 1, 3}; vy = 3 - 0.64.
func _test_jump_impulse(world: Object) -> void:
	var impulse: float = 85.0 / 9.0
	var cases: Array[Dictionary] = [
		{"name": "slope_into", "position": Vector3.ZERO, "vy": 0.0, "intent": Vector3(4, 0, 0), "ground": "_slope", "want": Vector3(1.28 + 0.6 * impulse, -0.64 + 0.8 * impulse, 0.0)},
		{"name": "slope_away", "position": Vector3.ZERO, "vy": 0.0, "intent": Vector3(-4, 0, 0), "ground": "_slope", "want": Vector3(-1.28, -0.64 + 0.8 * impulse, 0.0)},
		{"name": "flat", "position": Vector3.ZERO, "vy": 0.0, "intent": Vector3(4, 0, 0), "ground": "_ground", "want": Vector3(1.28, -0.64 + impulse, 0.0)},
		{"name": "edge_grace_falling", "position": Vector3(0, 2, 0), "vy": -5.0, "intent": Vector3.ZERO, "ground": "_ground", "want": Vector3(0.0, -5.0 - 0.64 + impulse, 0.0)},
		{"name": "mid_air_falling", "position": Vector3(0, 2, 0), "vy": -5.0, "intent": Vector3.ZERO, "ground": "_ground", "jump_count": 2, "since": 9, "presses": 2, "timer": 3, "want": Vector3(0.0, -0.64 + impulse, 0.0)},
		{"name": "above_max_airborne_no_canjump", "position": Vector3(0, 2, 0), "vy": 3.0, "intent": Vector3.ZERO, "ground": "_ground", "max_jump_speed": 2.0, "delay": 3, "since": 4, "timer": 2, "want": Vector3(0.0, 3.0 - 0.64, 0.0), "counters": [3, 5, 0, 3]},
		{"name": "above_max_contact_no_canjump", "position": Vector3.ZERO, "vy": 0.0, "intent": Vector3.ZERO, "ground": "_ground", "max_jump_speed": -1.0, "delay": 3, "since": 4, "want": Vector3.ZERO, "counters": [2, 0, 0, 0]},
		{"name": "refused", "position": Vector3(0, 2, 0), "vy": 3.0, "intent": Vector3.ZERO, "ground": "_ground", "max_jump_speed": 2.0, "since": 4, "presses": 1, "timer": 2, "want": Vector3(0.0, 3.0 - 0.64, 0.0), "counters": [0, 4, 1, 3]},
	]
	for item: Dictionary in cases:
		var state = SourceState.new()
		state.position = item["position"]
		state.vertical_velocity = float(item["vy"])
		state.grounded = state.position.y == 0.0
		state.static_grounded = state.grounded
		state.jump_since_contact = int(item.get("since", 0))
		state.jump_delay = int(item.get("delay", 0))
		state.jump_presses = int(item.get("presses", 0))
		state.jump_contact_timer = int(item.get("timer", 0))
		var native_state = ClassDB.instantiate("OVMotionState")
		native_state.restore(state.snapshot())
		var command: Dictionary = {"interval_start": true, "interval_seconds": 0.032, "intent": item["intent"], "jump": true}
		if item.has("max_jump_speed"):
			command["max_jump_speed"] = item["max_jump_speed"]
		if item.has("jump_count"):
			command["jump_count"] = item["jump_count"]
		var queries: Dictionary = {"a": Callable(self, str(item["ground"]))}
		var expected: Dictionary = SourceWorld.advance({"a": state}, {"a": command}, queries, 0.032, {})
		var actual: Dictionary = world.call("advance", {"a": native_state}, {"a": command}, queries, 0.032, {})
		var label: String = str(item["name"])
		_check(expected.get("ok", false) and actual.get("ok", false), "jump_impulse_step_ok_" + label)
		if not (expected.get("ok", false) and actual.get("ok", false)):
			continue
		_check(actual.states["a"].snapshot() == expected.states["a"].snapshot(), "jump_impulse_state_exact_" + label)
		var want: Vector3 = item["want"]
		for source: Dictionary in [expected, actual]:
			_check((source["prepared"]["a"] as Vector3).distance_to(want) < 1e-5, "jump_impulse_velocity_%s: %s" % [label, str(source["prepared"]["a"])])
			if item.has("counters"):
				var next: Dictionary = (source["states"]["a"] as Object).snapshot()
				var got: Array = [next["jump_delay"], next["jump_since_contact"], next["jump_presses"], next["jump_contact_timer"]]
				_check(got == item["counters"], "jump_impulse_counters_%s: %s" % [label, str(got)])

func _test_single_mover() -> void:
	for horizon: float in [0.0, 0.013, 0.032, INF]:
		for contextual: bool in [false, true]:
			for jump: bool in [false, true]:
				var state: RefCounted = SourceState.new()
				state.grounded = true
				state.static_grounded = true
				var native_state: RefCounted = ClassDB.instantiate("OVMotionState")
				native_state.restore(state.snapshot())
				var peer: RefCounted = SourceState.new()
				peer.position = Vector3(0.9, 0, 0)
				peer.velocity = Vector3(2, 0, 0)
				var native_peer: RefCounted = ClassDB.instantiate("OVMotionState")
				native_peer.restore(peer.snapshot())
				var context: Array[SourceState] = []
				var native_context: Array = []
				if contextual:
					context.append(peer)
					native_context.append(native_peer)
				var others: Array[Vector3] = [peer.position]
				var source_step: RefCounted = SourceStep.new()
				var native_step: RefCounted = ClassDB.instantiate("OVMovementStep")
				var expected: Dictionary = source_step.advance(state, Vector3(4, 0, 0), jump, 0.032, others, Callable(self, "_ground"), context, horizon)
				var actual: Dictionary = native_step.advance(native_state, Vector3(4, 0, 0), jump, 0.032, others, Callable(self, "_ground"), native_context, horizon)
				_check(actual.get("ok") == expected.get("ok"), "single_mover_status_exact")
				if actual.get("ok", false) and expected.get("ok", false):
					_check(actual.state.snapshot() == expected.state.snapshot(), "single_mover_state_exact")
					for key: String in ["jumped", "impact_velocity", "seconds", "intent_velocity", "was_grounded"]:
						_check(actual[key] == expected[key], "single_mover_result_exact_" + key)
					_check(Array(actual.peer_positions) == Array(expected.peer_positions), "single_mover_peer_positions_exact")
					_check(actual.peer_states[0].snapshot() == expected.peer_states[0].snapshot(), "single_mover_peer_states_exact")
				else:
					_check(actual == expected, "single_mover_failure_exact")
				_check(state.snapshot() == native_state.snapshot(), "single_mover_input_unchanged")
				_check(peer.snapshot() == native_peer.snapshot(), "single_mover_peer_input_unchanged")

## Protects: the OVWorldMovementStep.noclip_step binding passes its arguments
## to the shared core step and refuses fly outside -1..1 and non-finite input
## with noclip_input_invalid.
## Truth: hand-derived; yaw 0 forward (move y 1) is world -Z, so one 0.5 s step
## at 4 m/s with fly 1 from (1, 2, 3) ends at (1, 4, 1).
func _check_noclip_step() -> void:
	var flight: Dictionary = OVWorldMovementStep.noclip_step(Vector3(1.0, 2.0, 3.0), Vector2(0.0, 1.0), 0.0, 1, 4.0, 0.5)
	_check(bool(flight.get("ok", false)) and flight["position"].is_equal_approx(Vector3(1.0, 4.0, 1.0)) and flight["velocity"].is_equal_approx(Vector3(0.0, 4.0, -4.0)), "noclip_step_binding_flies: %s" % flight)
	for fly: int in [-1, 0]:
		_check(bool(OVWorldMovementStep.noclip_step(Vector3.ZERO, Vector2.ZERO, 0.0, fly, 4.0, 0.5).get("ok", false)), "noclip_step_binding_accepts_fly_%d" % fly)
	for fly: int in [-2, 2]:
		_check(OVWorldMovementStep.noclip_step(Vector3.ZERO, Vector2.ZERO, 0.0, fly, 4.0, 0.5).get("error") == "noclip_input_invalid", "noclip_step_binding_refuses_fly_%d" % fly)
	_check(OVWorldMovementStep.noclip_step(Vector3(NAN, 0.0, 0.0), Vector2.ZERO, 0.0, 0, 4.0, 0.5).get("error") == "noclip_input_invalid", "noclip_step_binding_refuses_nan_position")

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("NATIVE_MOTION_ASSERTION_FAILED " + label)

func _finish() -> void:
	print(JSON.stringify({"scope": "native_motion_checkpoint_prediction", "checks": checks, "failures": failures, "ok": failures == 0}))
	if failures == 0:
		print("NATIVE_MOTION_BINDING_OK")
	quit(0 if failures == 0 else 1)
