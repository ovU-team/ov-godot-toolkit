extends SceneTree
## Hub2012 places where the maintainer's online player stayed pinned (not part
## of the fixture suites; it needs the converted world, see hub_world.gd).
##
## Protects: from each start the avatar walks in all eight directions and jumps
## without a rejected tick in the client form (OVMovementStep.advance_move) and
## the authority form (OVWorldMovementStep.advance with carried state, as the
## dedicated server ticks it); no direction leaves it standing still for the
## whole walk; the jump rises at least 2 m; from inside the caveentrance mesh
## some direction ends outside it; client and authority traces are identical.
## Truth: start positions are the maintainer's play-session report (2026-11-06):
## the authority-held fence and cave positions, the normal spawn, and the cave
## spawn point Torque (-200, 136.8, 1072) settled onto the floor. That a body
## inside a DTS mesh can walk out follows from ExtrudedPolyList::end (0x40fa50),
## which drops polygons facing along the motion before Player::updatePos
## (0x496150) collides. The 2 m jump floor is hand-derived from the 0.032 s
## tick and the measured 2.38 m apex on open ground.
##
## Prints one row per start and a JSON summary; exits 1 on failure.
##
##   godot --headless --path <project> -s res://tests/native_static/hub2012/stuck_spots.gd

const HubWorld = preload("res://tests/native_static/hub2012/hub_world.gd")
const TICK: float = 0.032
const TICKS: int = 40
const CAVE: String = "4b16317518f2483f5dfb"
const SPOTS: Dictionary = {
	"fence": Vector3(60.75682, 1026.652, 9.40301),
	"cave_held": Vector3(-198.3705, 1069.277, -133.1401),
	"spawn": Vector3(33.0771, 1026.649, -28.77006),
	"cave_spawn": Vector3(-200.0, 1072.0 + 1.05, -136.8),
}

var hub: RefCounted

func _initialize() -> void:
	_run.call_deferred()

func client_trace(policy: Object, start: Vector3, move: Vector2, yaw: float, jump: bool) -> Dictionary:
	var step: Object = ClassDB.instantiate("OVMovementStep")
	var state: Object = ClassDB.instantiate("OVMotionState")
	state.call("set_position", start)
	state.call("set_grounded", true)
	var path: PackedVector3Array = PackedVector3Array()
	var errors: Array = []
	for tick: int in TICKS:
		var out: Dictionary = step.call("advance_move", state, move, yaw, jump and tick == 0, TICK, [], Callable(policy, "validate_motion"))
		if bool(out.get("ok", false)):
			state = out["state"]
		else:
			errors.append("%d %s" % [tick, out.get("error", "")])
		path.append(state.call("get_position"))
	return {"path": path, "errors": errors}

## The dedicated server's tick: a fresh OVMotionState from the carried fields.
func authority_trace(policy: Object, start: Vector3, move: Vector2, yaw: float, jump: bool) -> Dictionary:
	var player: Dictionary = {"position": start, "velocity": Vector3.ZERO, "vertical_velocity": 0.0, "grounded": true,
		"static_grounded": false, "ceiling": false}
	var path: PackedVector3Array = PackedVector3Array()
	var errors: Array = []
	for tick: int in TICKS:
		var state: OVMotionState = OVMotionState.new()
		state.position = player["position"]
		state.velocity = player["velocity"]
		state.vertical_velocity = player["vertical_velocity"]
		state.grounded = player["grounded"]
		state.static_grounded = player["static_grounded"]
		state.ceiling = player["ceiling"]
		var command: Dictionary = {"interval_start": true, "interval_seconds": TICK, "move": move, "yaw": yaw, "jump": jump and tick == 0, "prior_support": ""}
		var out: Dictionary = OVWorldMovementStep.advance({"s": state}, {"s": command}, {"s": Callable(policy, "validate_motion")}, TICK, {})
		if bool(out.get("ok", false)):
			var next: OVMotionState = out["states"]["s"]
			player = {"position": next.position, "velocity": next.velocity, "vertical_velocity": next.vertical_velocity,
				"grounded": next.grounded, "static_grounded": next.static_grounded, "ceiling": next.ceiling}
		else:
			errors.append("%d %s %s" % [tick, out.get("error", ""), out.get("object_id", "")])
		path.append(player["position"])
	return {"path": path, "errors": errors}

func _run() -> void:
	hub = HubWorld.new()
	await hub.load_world(self)
	var failures: Array = []
	var rows: Dictionary = {}
	for name: String in SPOTS:
		var start: Vector3 = SPOTS[name]
		if name == "cave_spawn":
			var settled: Dictionary = hub.authority.call("settle_spawn", start)
			if not bool(settled.get("ok", false)):
				failures.append("%s settle %s" % [name, settled])
				continue
			start = settled["position"]
		var travels: Array = []
		var outside: bool = false
		var mismatched: int = 0
		for k: int in 8:
			var yaw: float = TAU * k / 8.0
			var c: Dictionary = client_trace(hub.client, start, Vector2(0, 1), yaw, false)
			var a: Dictionary = authority_trace(hub.authority, start, Vector2(0, 1), yaw, false)
			var end: Vector3 = (a["path"] as PackedVector3Array)[-1]
			travels.append(snappedf(end.distance_to(start), 0.01))
			if not (a["errors"] as Array).is_empty() or not (c["errors"] as Array).is_empty():
				failures.append("%s yaw %d rejected %s %s" % [name, k, a["errors"].slice(0, 2), c["errors"].slice(0, 2)])
			if end.distance_to(start) < 0.05:
				failures.append("%s yaw %d never moved" % [name, k])
			mismatched += int(a["path"] != c["path"])
			outside = outside or (str(hub.authority_hulls.call("penetration", end)) != CAVE and end.distance_to(start) > 2.0)
		var cj: Dictionary = client_trace(hub.client, start, Vector2.ZERO, 0.0, true)
		var aj: Dictionary = authority_trace(hub.authority, start, Vector2.ZERO, 0.0, true)
		var apex: float = -INF
		for p: Vector3 in aj["path"]:
			apex = maxf(apex, p.y)
		if apex - start.y < 2.0 or not (aj["errors"] as Array).is_empty():
			failures.append("%s jump apex %.3f %s" % [name, apex - start.y, aj["errors"].slice(0, 2)])
		mismatched += int(aj["path"] != cj["path"])
		if mismatched > 0:
			failures.append("%s client and authority differ on %d traces" % [name, mismatched])
		if name.begins_with("cave") and not outside:
			failures.append("%s no walk leaves the caveentrance mesh" % name)
		rows[name] = {"start": str(start), "travel_m": travels, "jump_m": snappedf(apex - start.y, 0.01)}
		if name.begins_with("cave"):
			rows[name]["left_cave"] = outside
		print("SPOT ", name, " ", rows[name])
	print(JSON.stringify({"scope": "hub2012_stuck_spots", "spots": rows, "failures": failures, "ok": failures.is_empty()}))
	hub.release()
	quit(0 if failures.is_empty() else 1)
