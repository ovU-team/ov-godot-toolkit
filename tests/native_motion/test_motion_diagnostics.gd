extends SceneTree
## Movement diagnostics are read-only: every scripted scenario produces the same
## states with recording on and off, and the debug view reads every listed item.

const Scenarios = preload("res://tests/motion_debug/motion_scenarios.gd")
const DebugView = preload("res://addons/ov_toolkit/resources/motion/motion_debug_view.gd")

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var seen: Dictionary = {}
	var view: Node3D = DebugView.new()
	root.add_child(view)
	for scenario: String in Scenarios.NAMES:
		var plain: Array = _trace(scenario, false, null, {})
		var recorded: Array = _trace(scenario, true, view, seen)
		_check(plain.size() == Scenarios.LENGTHS[scenario], "scenario_completes_" + scenario)
		_check(plain == recorded, "diagnostics_do_not_change_states_" + scenario)
	for key: String in view.item_keys():
		_check(seen.has(key), "view_reports_item_" + key)
	# Protects: jump_delay and edge_grace are computed now (the jump counters after each tick), so
	# they leave the not-computed list; their recorded values are checked in
	# tests/native/motion_diagnostics_test.cpp.
	# Truth: prepare_motion_recorded records JumpState delay and since_contact (Player::updateMove
	# 0x4959a5..0x495b3f); the keys left in the list are still not computed.
	for key: String in ["step_up_probe", "ledge_probe", "collision_notifications", "warp_path", "landing_recover"]:
		_check(seen.get(key, {}).has("absent") and not seen[key].has("drawn") and not seen[key].has("zero"), "not_computed_item_is_absent_" + key)
	for key: String in view.item_keys():
		if not seen.get(key, {}).has("absent"):
			_check(seen[key].has("drawn"), "item_drawn_in_some_scenario_" + key)
	_test_world_step_recording()
	view.free()
	print(JSON.stringify({"scope": "native_motion_diagnostics", "checks": checks, "failures": failures, "ok": failures == 0}))
	if failures == 0:
		print("NATIVE_MOTION_DIAGNOSTICS_OK")
	quit(0 if failures == 0 else 1)

## Per-tick snapshots of the local player (and the remote authority when present).
func _trace(scenario: String, record: bool, view: Node3D, seen: Dictionary) -> Array:
	var holder: Node3D = Node3D.new()
	root.add_child(holder)
	var runner: RefCounted = Scenarios.new(scenario, holder, record)
	var trace: Array = []
	for index: int in runner.length():
		var frame: Dictionary = runner.step()
		if frame.is_empty():
			break
		trace.append([runner.body.state.snapshot(), frame["positions"]])
		_check(frame["actors"]["local"]["diagnostics"].is_empty() != record, "diagnostics_follow_recording_flag")
		if view:
			view.show_frame(frame)
			var states: Dictionary = view.item_states()
			for key: String in states:
				if not seen.has(key):
					seen[key] = {}
				seen[key][states[key]] = true
	holder.free()
	return trace

func _test_world_step_recording() -> void:
	var states: Dictionary = {}
	for id: String in ["a", "b"]:
		var state: OVMotionState = OVMotionState.new()
		state.position = Vector3(0.0 if id == "a" else OVPlayerContacts.get_size().x, 0, 0)
		state.grounded = true
		state.static_grounded = true
		states[id] = state
	var commands: Dictionary = {
		"a": {"interval_start": true, "interval_seconds": 0.032, "intent": Vector3(6, 0, 0), "jump": false},
		"b": {"interval_start": true, "interval_seconds": 0.032, "intent": Vector3(-6, 0, 0), "jump": false},
	}
	var queries: Dictionary = {"a": Callable(self, "_ground"), "b": Callable(self, "_ground")}
	var plain: Dictionary = OVWorldMovementStep.advance(states, commands, queries, 0.032, {})
	var recorded: Dictionary = OVWorldMovementStep.advance(states, commands, queries, 0.032, {}, -1, true)
	_check(not plain.has("diagnostics") and recorded.has("diagnostics"), "world_step_diagnostics_only_when_recording")
	for id: String in ["a", "b"]:
		_check(plain["states"][id].snapshot() == recorded["states"][id].snapshot(), "world_step_recording_same_state_" + id)
		var contacts: Dictionary = recorded["diagnostics"]["actors"][id]["player_contacts"]
		_check(contacts["present"] and not contacts["value"].is_empty(), "world_step_records_player_contact_" + id)
	for key: String in ["prepared", "support_ids", "launched", "events", "impact_velocities"]:
		_check(plain[key] == recorded[key], "world_step_recording_same_" + key)

func _ground(origin: Vector3, motion: Vector3, _grounded: bool) -> Dictionary:
	var target: Vector3 = origin + motion
	var grounded: bool = target.y <= 0.0
	if grounded:
		target.y = 0.0
	return {"ok": true, "position": target, "grounded": grounded}

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("NATIVE_MOTION_ASSERTION_FAILED " + label)
