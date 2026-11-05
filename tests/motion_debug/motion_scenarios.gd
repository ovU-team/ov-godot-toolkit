extends RefCounted
## Scripted movement scenarios for the motion debug view and its capture harness.
##
## Each step() advances one 32 ms tick through the native movement classes and
## returns a frame for OVMotionDebugView.show_frame(). Inputs are fixed per tick,
## so a scenario produces the same frames on every run. The two_player scenario
## runs an authority (OVWorldMovementStep over both players) next to a predicting
## client (OVMovementStep, OVPeerMotionContext and OVPredictionReplay) that
## receives authority states three ticks late and replays its pending commands.
## The run scenario passes raw move input (OVMovementStep.advance_move) through
## the original ground run rule: forward from rest, a keyboard diagonal,
## reversing to backward, then a partial analog strafe.

const SECONDS: float = 0.032
const NAMES: Array[String] = ["walk", "jump", "wall", "drag", "two_player", "run"]
const LENGTHS: Dictionary = {"walk": 40, "jump": 45, "wall": 50, "drag": 50, "two_player": 60, "run": 48}
## Yaw (rotation.y, radians) of the run scenario's avatar.
const RUN_YAW: float = 1.2
## Static wall the "wall" scenario slides along: x in [3, 3.5], z in [-4, 4], y in [0, 3].
const WALL_MIN: Vector3 = Vector3(3.0, 0.0, -4.0)
const WALL_MAX: Vector3 = Vector3(3.5, 3.0, 4.0)
const SNAPSHOT_INTERVAL: int = 3
const SNAPSHOT_LATENCY: int = 3

## Feet-anchored player stand-in with the checkpoint API OVPredictionReplay drives.
class ScenarioBody extends Node3D:
	var static_query: Callable
	var collision_revision: String = "scenario"
	var state: OVMotionState = OVMotionState.new()
	var peers: OVPeerMotionContext = OVPeerMotionContext.new()
	var step: OVMovementStep = OVMovementStep.new()
	var last_result: Dictionary = {}

	func advance(intent: Vector3, jump: bool, seconds: float) -> Dictionary:
		var result: Dictionary = step.advance(state, intent, jump, seconds, peers.positions, static_query, peers.states, peers.remaining())
		if not result.get("ok", false):
			return result
		state = result["state"]
		position = state.position
		peers.commit(result["peer_positions"], result["peer_states"], seconds)
		last_result = result
		return result

	## advance() from raw (strafe, forward) input at the given yaw.
	func advance_move(move: Vector2, yaw: float, jump: bool, seconds: float) -> Dictionary:
		var result: Dictionary = step.advance_move(state, move, yaw, jump, seconds, peers.positions, static_query, peers.states, peers.remaining())
		if not result.get("ok", false):
			return result
		state = result["state"]
		position = state.position
		peers.commit(result["peer_positions"], result["peer_states"], seconds)
		last_result = result
		return result

	func capture_motion_checkpoint() -> Dictionary:
		return {"position": position, "state": state.snapshot(), "peer_context": peers.snapshot(),
			"configuration": [1.0], "collision_revision": collision_revision}

	func restore_motion_checkpoint(checkpoint: Dictionary) -> Dictionary:
		if checkpoint.get("collision_revision") != collision_revision:
			return {"ok": false, "error": "motion_collision_revision_mismatch"}
		var restored: OVMotionState = OVMotionState.new()
		var result: Dictionary = restored.restore(checkpoint["state"])
		if not result["ok"]:
			return result
		result = peers.restore(checkpoint["peer_context"])
		if not result["ok"]:
			return result
		state = restored
		position = state.position
		return {"ok": true}

	func replay_motion(command: Dictionary) -> Dictionary:
		var result: Dictionary = advance(command["intent"], command["jump"], command["seconds"])
		return {"ok": true} if result.get("ok", false) else result

var scenario: String
var tick: int = 0
var body: ScenarioBody
var replay: OVPredictionReplay = OVPredictionReplay.new()
var authority: Dictionary = {}
var authority_prepared: Dictionary = {}
var authority_history: Array[Dictionary] = []
var player_size: Vector3 = OVPlayerContacts.get_size()

## parent receives the scenario body, which must be inside the scene tree.
func _init(name: String, parent: Node, record_diagnostics: bool = true) -> void:
	scenario = name
	body = ScenarioBody.new()
	body.name = "ScenarioBody"
	body.static_query = static_query
	body.step.record_diagnostics = record_diagnostics
	parent.add_child(body)
	body.state.grounded = true
	body.state.static_grounded = true
	if scenario == "two_player":
		for id: String in ["local", "remote"]:
			var actor: OVMotionState = OVMotionState.new()
			actor.position = Vector3.ZERO if id == "local" else Vector3(2.4, 0.0, -2.0)
			actor.grounded = true
			actor.static_grounded = true
			authority[id] = actor
		body.state.position = authority["local"].position
		body.position = body.state.position
		authority_history.append(_authority_snapshot())
		var remote: OVMotionState = authority["remote"]
		var received: OVMotionState = OVMotionState.new()
		received.restore(remote.snapshot())
		body.peers.replace([remote.position], ["remote"], [received], 0)

func length() -> int:
	return LENGTHS[scenario]

func free_body() -> void:
	body.queue_free()

## Non-mutating static query: a floor at y = 0 and one wall box.
func static_query(origin: Vector3, motion: Vector3, _grounded: bool) -> Dictionary:
	var target: Vector3 = origin + motion
	var half: Vector3 = Vector3(player_size.x, 0.0, player_size.z) * 0.5
	var low: Vector3 = target - half
	var high: Vector3 = target + half + Vector3(0.0, player_size.y, 0.0)
	if low.x < WALL_MAX.x and high.x > WALL_MIN.x and low.z < WALL_MAX.z and high.z > WALL_MIN.z and low.y < WALL_MAX.y and high.y > WALL_MIN.y:
		var normal: Vector3 = Vector3(-1, 0, 0) if origin.x < WALL_MIN.x else Vector3(1, 0, 0)
		return {"ok": false, "error": "static_object_collision", "collider": "wall", "normal": normal}
	var grounded: bool = target.y <= 0.0
	if grounded:
		target.y = 0.0
	var result: Dictionary = {"ok": true, "position": target, "grounded": grounded}
	if grounded:
		result["normal"] = Vector3.UP
	return result

## Input of the local player at tick t: [intent velocity (m/s, world), jump],
## or [raw move (strafe, forward), jump] for the run scenario.
func local_input(t: int) -> Array:
	match scenario:
		"run":
			if t < 12:
				return [Vector2(0, 1), false]
			if t < 24:
				return [Vector2(1, 1), false]
			if t < 36:
				return [Vector2(0, -1), false]
			return [Vector2(0.5, -0.25), false]
		"walk":
			return [Vector3(0, 0, -6) if t < 28 else Vector3.ZERO, false]
		"jump":
			return [Vector3(0, 0, -4), t == 8 or t == 9]
		"wall":
			return [Vector3(5.2, 0, -3.0), false]
		"drag":
			return [Vector3(0, 0, -60), false]
		_:
			return [Vector3(6, 0, 0) if t < 40 else Vector3(-2, 0, 0), t == 20]

## Authority-side input of the remote player; the client only sees its effect late.
func remote_input(t: int) -> Vector3:
	return Vector3(0, 0, 5) if t < 12 else (Vector3(-3, 0, 0) if t < 30 else Vector3(0, 0, -4))

## Advances one tick and returns the frame for OVMotionDebugView.show_frame(),
## or an empty Dictionary (after push_error) when the native step rejects it.
func step() -> Dictionary:
	var input: Array = local_input(tick)
	var reconciled: bool = false
	if scenario == "two_player":
		_advance_authority(input)
		var arrived: int = tick - SNAPSHOT_LATENCY
		if arrived > 0 and arrived % SNAPSHOT_INTERVAL == 0:
			var snapshot: Dictionary = authority_history[arrived]
			var cursor: Dictionary = {"sequence": arrived, "step_index": 0, "seconds": 0.0, "complete": true}
			var reconciliation: Dictionary = replay.reconcile(body, snapshot, arrived, arrived, cursor)
			if not reconciliation.get("ok", false):
				push_error("reconciliation rejected: " + str(reconciliation))
				return {}
			reconciled = reconciliation.get("applied", false)
	var result: Dictionary = body.advance_move(input[0], RUN_YAW, input[1], SECONDS) if scenario == "run" else body.advance(input[0], input[1], SECONDS)
	if not result.get("ok", false):
		push_error("movement rejected at tick %d: %s" % [tick, str(result)])
		return {}
	tick += 1
	if scenario == "two_player":
		replay.record({"intent": input[0], "jump": input[1], "seconds": SECONDS}, body.capture_motion_checkpoint())
		replay.mark_sent(tick)
	return _frame(result, reconciled)

func _advance_authority(input: Array) -> void:
	var queries: Dictionary = {"local": static_query, "remote": static_query}
	var commands: Dictionary = {
		"local": {"interval_start": true, "interval_seconds": SECONDS, "intent": input[0], "jump": input[1]},
		"remote": {"interval_start": true, "interval_seconds": SECONDS, "intent": remote_input(tick), "jump": false},
	}
	var result: Dictionary = OVWorldMovementStep.advance(authority, commands, queries, SECONDS, authority_prepared)
	if not result.get("ok", false):
		push_error("authority movement rejected: " + str(result))
		return
	authority = result["states"]
	authority_prepared = result["prepared"]
	authority_history.append(_authority_snapshot())

## Authority checkpoint after tick len(authority_history) - 1, as the client would restore it.
func _authority_snapshot() -> Dictionary:
	var local: OVMotionState = authority["local"]
	var remote: OVMotionState = authority["remote"]
	return {"position": local.position, "state": local.snapshot(),
		"peer_context": {"positions": [remote.position], "ids": ["remote"], "states": [remote.snapshot()],
			"seconds": 0.0, "state_tick": authority_history.size()},
		"configuration": [1.0], "collision_revision": "scenario"}

func _frame(result: Dictionary, reconciled: bool) -> Dictionary:
	var diagnostics: Dictionary = result.get("diagnostics", {"actors": {}})
	var actors: Dictionary = {"local": {"position": body.state.position, "diagnostics": diagnostics["actors"].get("local", {})}}
	var peer_positions: Array = body.peers.positions
	for index: int in peer_positions.size():
		var id: String = "peer:%d" % index
		actors[id] = {"position": peer_positions[index], "diagnostics": diagnostics["actors"].get(id, {})}
	var frame: Dictionary = {"scenario": scenario, "tick": tick, "local_id": "local", "actors": actors,
		"positions": {"local": body.state.position}}
	if scenario == "two_player":
		frame["reconciliation"] = replay.get_reconciliation_diagnostics()
		frame["reconciled"] = reconciled
		frame["peers"] = body.peers.get_diagnostics()["peers"]
		frame["positions"]["remote_authority"] = authority["remote"].position
		frame["positions"]["local_authority"] = authority["local"].position
	return frame
