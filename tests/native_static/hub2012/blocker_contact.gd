extends SceneTree
## Hub2012 source blockers (not part of the fixture suites; it needs the
## converted world, see hub_world.gd).
##
## Protects: the real Hub2012 blockers load as 95 player and 1 vehicle blocker;
## an avatar walking at a player blocker from 2 m outside either long face and
## stopped by it never has its body inside that blocker, with identical traces
## in the client and authority collision forms; an avatar walking into the
## vehicle blocker is not stopped by it. Walks that something else stops (a
## static mesh, a hill) are counted, and their client/authority differences
## reported, but do not fail this check: they do not involve blockers.
## Truth: counts are the recovered Hub2012 mission's ClientEditPlayerBlocker /
## ClientEditVehicleBlocker objects; the boxes are the converted object boxes
## (VehicleBlocker::onAdd 0x5104d0), queried through the authority's space.
##
## Prints the first stopped walk's trace and a JSON summary; exits 1 on failure.
##
##   godot --headless --path <project> -s res://tests/native_static/hub2012/blocker_contact.gd

const HubWorld = preload("res://tests/native_static/hub2012/hub_world.gd")
const TICK: float = 0.032
const TICKS: int = 40
const RADIUS: float = 0.21
## Start distance from a face, metres.
const APPROACH: float = 2.0

var hub: RefCounted

func _initialize() -> void:
	_run.call_deferred()

func observed(policy: Object, blocked_by: Array) -> Callable:
	return func(origin: Vector3, displacement: Vector3, grounded: bool = true) -> Dictionary:
		var result: Dictionary = policy.call("validate_motion", origin, displacement, grounded)
		var object_id: String = str(result.get("object_id", ""))
		if not bool(result.get("ok", false)) and not object_id.is_empty() and not blocked_by.has(object_id):
			blocked_by.append(object_id)
		return result

func trace(policy: Object, start: Vector3, yaw: float, ticks: int) -> Dictionary:
	var step: Object = ClassDB.instantiate("OVMovementStep")
	var state: Object = ClassDB.instantiate("OVMotionState")
	state.call("set_position", start)
	var blocked_by: Array = []
	var query: Callable = observed(policy, blocked_by)
	var path: PackedVector3Array = PackedVector3Array()
	for tick: int in ticks:
		var out: Dictionary = step.call("advance_move", state, Vector2(0, 1), yaw, false, TICK, [], query)
		if bool(out.get("ok", false)):
			state = out["state"]
		path.append(state.call("get_position"))
	return {"path": path, "blocked_by": blocked_by, "end": state.call("get_position")}

func valid(p: Vector3) -> bool:
	return str(hub.authority_hulls.call("penetration", p)) == "" and bool(hub.authority.call("validate_motion", p, Vector3.ZERO, true).get("ok", false))

## Feet on the floor under (x, z), searching down from `top`.
func ground(x: float, z: float, top: float) -> Vector3:
	var f: Dictionary = hub.authority.call("floor_at", x, z, top, top, false)
	return Vector3(x, float(f.get("y", NAN)), z) if f.get("ok", false) else Vector3(NAN, NAN, NAN)

## The box's thinner horizontal local axis (flattened, unit) and half extent.
static func face_axis(blocker: Dictionary) -> Array:
	var basis: Basis = (blocker["transform"] as Transform3D).basis
	var size: Vector3 = blocker["size"]
	var use_x: bool = size.x <= size.z
	var axis: Vector3 = basis.x if use_x else basis.z
	axis.y = 0.0
	return [axis.normalized(), (size.x if use_x else size.z) * 0.5]

func _run() -> void:
	hub = HubWorld.new()
	await hub.load_world(self)
	var failures: Array = []
	var stats: Dictionary = hub.blockers.get("stats", {})
	if not bool(hub.blockers.get("ok", false)) or int(stats.get("player", -1)) != 95 or int(stats.get("vehicle", -1)) != 1:
		failures.append("blocker counts %s %s" % [stats, hub.blockers.get("error", "")])
	var walks: int = 0
	var stopped: int = 0
	var mismatched: int = 0
	var other_mismatched: Array = []
	var inside: Array = []
	var sample: Dictionary = {}
	for blocker: Dictionary in hub.blockers.get("player", []):
		var face: Array = face_axis(blocker)
		var axis: Vector3 = face[0]
		var centre: Vector3 = (blocker["transform"] as Transform3D).origin
		var bottom: float = centre.y - (blocker["size"] as Vector3).y * 0.5
		for side: float in [1.0, -1.0]:
			var outside: Vector3 = centre + axis * side * (float(face[1]) + APPROACH)
			var start: Vector3 = ground(outside.x, outside.z, bottom + 1.0)
			if not start.is_finite() or not valid(start):
				continue
			var heading: Vector3 = -axis * side
			var yaw: float = atan2(-heading.x, -heading.z)
			var a: Dictionary = trace(hub.authority, start, yaw, TICKS)
			var c: Dictionary = trace(hub.client, start, yaw, TICKS)
			walks += 1
			var same: bool = a["path"] == c["path"] and a["blocked_by"] == c["blocked_by"]
			if not (a["blocked_by"] as Array).has(blocker["object_id"]):
				if not same:
					other_mismatched.append("%s by %s" % [blocker["object_id"], a["blocked_by"]])
				continue
			stopped += 1
			mismatched += int(not same)
			for at: Vector3 in a["path"]:
				if str(hub.authority_hulls.call("penetration", at)) == blocker["object_id"]:
					inside.append(blocker["object_id"])
					break
			var reach: float = absf((a["end"] as Vector3 - centre).dot(axis))
			if sample.is_empty():
				sample = {"object_id": blocker["object_id"], "start": start, "yaw": yaw, "end": a["end"],
					"face_gap": snappedf(reach - float(face[1]) - RADIUS, 0.0001), "path": a["path"]}
	if mismatched > 0:
		failures.append("client and authority differ on %d of %d blocked walks" % [mismatched, stopped])
	if stopped == 0:
		failures.append("no walk was stopped by its player blocker")
	if not inside.is_empty():
		failures.append("body entered " + str(inside))
	for tick: int in (sample.get("path", PackedVector3Array()) as PackedVector3Array).size():
		if tick % 8 == 0:
			print("TRACE ", sample["object_id"], " ", tick, " ", sample["path"][tick])

	# The vehicle blocker: walk from 2 m outside it towards its centre.
	var vehicle_result: Dictionary = {}
	for vehicle: Dictionary in hub.blockers.get("vehicle", []):
		var centre: Vector3 = (vehicle["transform"] as Transform3D).origin
		var half: float = (vehicle["size"] as Vector3).x * 0.5
		var bottom: float = centre.y - (vehicle["size"] as Vector3).y * 0.5
		for side: Vector3 in [Vector3.RIGHT, Vector3.LEFT, Vector3.FORWARD, Vector3.BACK]:
			var outside: Vector3 = centre + side * (half + APPROACH)
			var start: Vector3 = ground(outside.x, outside.z, bottom + 30.0)
			if not start.is_finite() or not valid(start):
				continue
			var yaw: float = atan2(side.x, side.z)
			var a: Dictionary = trace(hub.authority, start, yaw, 94)
			var c: Dictionary = trace(hub.client, start, yaw, 94)
			var entered: float = (half + APPROACH) - absf(((a["end"] as Vector3) - centre).dot(side))
			vehicle_result = {"object_id": vehicle["object_id"], "start": start, "end": a["end"], "entered_m": snappedf(entered, 0.01),
				"blocked_by": a["blocked_by"], "same": a["path"] == c["path"]}
			if (a["blocked_by"] as Array).has(vehicle["object_id"]) or entered <= APPROACH or a["path"] != c["path"]:
				failures.append("vehicle walk " + str(vehicle_result))
			break
	if vehicle_result.is_empty():
		failures.append("no open start beside the vehicle blocker")
	print(JSON.stringify({"scope": "hub2012_blocker_contact", "blockers": stats, "load": hub.stats,
		"walks": walks, "stopped_by_target": stopped, "client_matches_authority": mismatched == 0,
		"other_walk_mismatches": other_mismatched,
		"sample": {"object_id": sample.get("object_id"), "start": str(sample.get("start")), "end": str(sample.get("end")), "face_gap": sample.get("face_gap")},
		"vehicle": {"object_id": vehicle_result.get("object_id"), "entered_m": vehicle_result.get("entered_m"), "blocked_by": vehicle_result.get("blocked_by"), "same": vehicle_result.get("same")},
		"failures": failures, "ok": failures.is_empty()}))
	hub.release()
	quit(0 if failures.is_empty() else 1)
