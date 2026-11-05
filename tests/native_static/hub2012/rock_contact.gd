extends SceneTree
## Hub2012 waterfall-chute rock check (not part of the fixture suites; it needs
## the converted world, see hub_world.gd). An avatar arriving at the rock_cave
## mesh airborne at (3.92, -5.12, 4.14) m/s and holding forward for 3 s must
## never have a tick rejected or stand still in the air, in all eight
## directions, and the client and authority collision forms must give the same
## trace. Prints the 3 s trace (every 8th tick) and a JSON summary; exits 1 on
## failure.
##
##   godot --headless --path <project> -s res://tests/native_static/hub2012/rock_contact.gd

const HubWorld = preload("res://tests/native_static/hub2012/hub_world.gd")
const START: Vector3 = Vector3(-112.49, 1114.55, -267.79)
const VELOCITY: Vector3 = Vector3(3.92, -5.12, 4.14)
const TICK: float = 0.032
const TICKS: int = 94
## Consecutive airborne ticks without movement that count as hanging.
const STUCK_TICKS: int = 10

func _initialize() -> void:
	_run.call_deferred()

func trace(policy: Object, hulls: Object, yaw: float) -> Dictionary:
	var step: Object = ClassDB.instantiate("OVMovementStep")
	var state: Object = ClassDB.instantiate("OVMotionState")
	state.call("set_position", START)
	state.call("set_velocity", Vector3(VELOCITY.x, 0, VELOCITY.z))
	state.call("set_vertical_velocity", VELOCITY.y)
	var query: Callable = Callable(policy, "validate_motion")
	var rows: Array = []
	var path: PackedVector3Array = PackedVector3Array()
	var rejected: int = 0
	var first_error: String = ""
	var still: int = 0
	var longest_still: int = 0
	for tick: int in TICKS:
		var before: Vector3 = state.call("get_position")
		var out: Dictionary = step.call("advance_move", state, Vector2(0, 1), yaw, false, TICK, [], query)
		if not bool(out.get("ok", false)):
			rejected += 1
			if first_error.is_empty():
				first_error = "tick %d %s %s" % [tick, out.get("error", ""), out.get("object_id", "")]
		else:
			state = out["state"]
		var position: Vector3 = state.call("get_position")
		var grounded: bool = state.call("is_grounded")
		still = still + 1 if not grounded and position.distance_to(before) < 0.001 else 0
		longest_still = maxi(longest_still, still)
		path.append(position)
		var contact: Dictionary = hulls.call("contact", position) if hulls.has_method("contact") else {}
		rows.append({"tick": tick, "position": position, "grounded": grounded, "ok": bool(out.get("ok", false)),
			"contact": "%s %s" % [contact.get("object_id", "-"), contact.get("normal", "")] if not contact.is_empty() else "-"})
	return {"rows": rows, "path": path, "rejected": rejected, "first_error": first_error, "longest_still": longest_still,
		"travel": (state.call("get_position") as Vector3).distance_to(START), "end": state.call("get_position")}

func _run() -> void:
	var hub: RefCounted = HubWorld.new()
	await hub.load_world(self)
	var failures: Array = []
	var forward: float = atan2(-VELOCITY.x, -VELOCITY.z)
	var client: Dictionary = trace(hub.client, hub.client_hulls, forward)
	var authority: Dictionary = trace(hub.authority, hub.authority_hulls, forward)
	for row: Dictionary in authority["rows"]:
		if row["tick"] % 8 == 0 or row["tick"] == TICKS - 1:
			print("TRACE ", row)
	var directions: Array = []
	for k: int in 8:
		var yaw: float = TAU * k / 8.0
		var a: Dictionary = trace(hub.authority, hub.authority_hulls, yaw)
		var c: Dictionary = trace(hub.client, hub.client_hulls, yaw)
		directions.append({"yaw_eighths": k, "travel": snappedf(a["travel"], 0.01), "rejected": a["rejected"], "longest_still": a["longest_still"], "same": a["path"] == c["path"]})
		if a["rejected"] > 0 or a["longest_still"] >= STUCK_TICKS or a["path"] != c["path"]:
			failures.append("yaw %d %s" % [k, a["first_error"]])
	if authority["rejected"] > 0 or authority["longest_still"] >= STUCK_TICKS:
		failures.append("forward " + str(authority["first_error"]))
	if client["path"] != authority["path"]:
		failures.append("forward client and authority traces differ")
	print(JSON.stringify({"scope": "hub2012_rock_contact", "travel": snappedf(authority["travel"], 0.01), "end": str(authority["end"]),
		"rejected": authority["rejected"], "longest_still": authority["longest_still"], "client_matches_authority": client["path"] == authority["path"],
		"directions": directions, "failures": failures, "ok": failures.is_empty()}))
	hub.world_owner.call("reset")
	quit(0 if failures.is_empty() else 1)
