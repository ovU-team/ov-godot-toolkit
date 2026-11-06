extends SceneTree
## Contact with sloped static meshes never stops a tick. Two converter-style
## meshes stand on flat terrain: a 30 degree ramp falling away along +z, and a
## ledge whose top edge is chamfered at 60 degrees. An avatar landing on the
## ramp while running down it keeps running; one whose body box comes to rest
## on the chamfer with nothing under its centre slides off the edge; drops and
## runs over both meshes finish without a rejected tick. The client's scene
## bodies and the authority's physics world give identical traces and contacts.

const MASK: int = 1 << 19
const TICK: float = 0.032
## Terrain and meshes sit above the world's y = 0 floor limit.
const GROUND: float = 10.0
const RAMP_AT: Vector3 = Vector3(0, GROUND, 0)
const LEDGE_AT: Vector3 = Vector3(8, GROUND, 0)
## Ramp cross-section (z, y): 3 m tall back face at z = 0, slope to z = 5.2.
const RAMP: Array = [Vector2(0, 0), Vector2(0, 3), Vector2(5.2, 0)]
## Ledge cross-section (z, y): 2 m tall, top edge chamfered 60 degrees to z = 0.3.
const LEDGE: Array = [Vector2(-2, 0), Vector2(-2, 2), Vector2(0, 2), Vector2(0.3, 1.48), Vector2(0.3, 0)]

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("STATIC_CONTACT_ASSERTION_FAILED " + label)

func _run() -> void:
	var terrain: Object = _terrain()
	var meshes: Dictionary = {"ramp": [RAMP_AT, prism(RAMP, 3.0)], "ledge": [LEDGE_AT, prism(LEDGE, 3.0)]}
	var instances: Array = []
	var scene: Node3D = Node3D.new()
	var owners: Dictionary = {}
	for object_id: String in meshes:
		var at: Vector3 = meshes[object_id][0]
		var faces: PackedVector3Array = meshes[object_id][1]
		instances.append({"object_id": object_id, "asset_id": object_id + ".dts", "transform": Transform3D(Basis(), at),
			"rotation_angle": 0.0, "scale": Vector3.ONE, "faces": faces, "backface_collision": true})
		var shape: ConcavePolygonShape3D = ConcavePolygonShape3D.new()
		shape.backface_collision = true
		shape.set_faces(faces)
		var body: StaticBody3D = StaticBody3D.new()
		body.collision_layer = MASK
		body.position = at
		var holder: CollisionShape3D = CollisionShape3D.new()
		holder.shape = shape
		body.add_child(holder)
		scene.add_child(body)
		owners[body.get_rid()] = object_id
	root.add_child(scene)
	var world_owner: Object = ClassDB.instantiate("OVInteriorPhysicsWorld")
	var configured: Dictionary = world_owner.call("configure", instances)
	_check(bool(configured.get("ok", false)), "authority_world_loads " + str(configured.get("error", "")))
	var authority_hulls: Object = ClassDB.instantiate("OVStaticHullQueries")
	authority_hulls.call("configure", configured.get("space", RID()), configured.get("body_objects", {}))
	var client_hulls: Object = ClassDB.instantiate("OVStaticHullQueries")
	client_hulls.call("configure", scene.get_world_3d().space, owners, MASK)
	await physics_frame
	await physics_frame
	var catalog: Dictionary = {"assets": {}, "objects": {}}
	var authority: Object = _policy(terrain, authority_hulls, catalog)
	var client: Object = _policy(terrain, client_hulls, catalog)

	_check_ramp_landing(authority, client)
	_check_chamfer_slide(authority, client)
	_check_contact_normals(authority_hulls, client_hulls)
	_check_sweep(authority, client)

	world_owner.call("reset")
	scene.queue_free()
	print(JSON.stringify({"scope": "static_contact", "checks": checks, "failures": failures}))
	if failures == 0:
		print("STATIC_CONTACT_OK")
	quit(0 if failures == 0 else 1)

## Landing on the ramp mid-run (airborne, falling 5.12 m/s, 6 m/s down-slope).
func _check_ramp_landing(authority: Object, client: Object) -> void:
	var start: Vector3 = RAMP_AT + Vector3(0, 2.6, 0.5)
	var a: Dictionary = trace(authority, start, Vector3(0, -5.12, 6.0), PI, 60)
	var b: Dictionary = trace(client, start, Vector3(0, -5.12, 6.0), PI, 60)
	_check(a["rejected"] == 0, "ramp_landing_never_rejects " + str(a["first_error"]))
	_check((a["end"] as Vector3).z > RAMP_AT.z + 8.0 and a["grounded"], "ramp_run_continues_past_the_ramp " + str(a["end"]))
	_check(a["path"] == b["path"], "ramp_landing_client_matches_authority")
	var world: Dictionary = world_trace(authority, start, Vector3(0, -5.12, 6.0), PI, 60)
	_check(world["rejected"] == 0 and (world["end"] as Vector3).is_equal_approx(a["end"]), "ramp_landing_world_step_agrees " + str(world["first_error"]))

## Resting on the chamfer: the body box (bottom 0.5 m above the feet) touches
## the 60 degree face while the centre is past the edge, 1.2 m over terrain.
func _check_chamfer_slide(authority: Object, client: Object) -> void:
	var start: Vector3 = LEDGE_AT + Vector3(0, 3.0, 0.4)
	var a: Dictionary = trace(authority, start, Vector3.ZERO, 0.0, 90, Vector2.ZERO)
	var b: Dictionary = trace(client, start, Vector3.ZERO, 0.0, 90, Vector2.ZERO)
	_check(a["rejected"] == 0, "chamfer_never_rejects " + str(a["first_error"]))
	_check(a["grounded"] and absf((a["end"] as Vector3).y - GROUND) < 0.01 and (a["end"] as Vector3).z > LEDGE_AT.z + 0.3 + 0.2,
		"slides_off_the_chamfer_to_the_terrain " + str(a["end"]))
	_check(a["path"] == b["path"], "chamfer_client_matches_authority")
	var world: Dictionary = world_trace(authority, start, Vector3.ZERO, 0.0, 90, Vector2.ZERO)
	_check(world["rejected"] == 0 and (world["end"] as Vector3).is_equal_approx(a["end"]), "chamfer_world_step_agrees " + str(world["first_error"]))
	var straight: Dictionary = trace(authority, LEDGE_AT + Vector3(0, 3.0, -1.0), Vector3.ZERO, 0.0, 60, Vector2.ZERO)
	_check(straight["grounded"] and absf((straight["end"] as Vector3).y - LEDGE_AT.y - 2.0) < 0.01, "flat_ledge_top_still_supports " + str(straight["end"]))
	# Runs and drops over both meshes in eight directions.
	var runs: int = 0
	var rejected: int = 0
	var stuck: int = 0
	var mismatched: int = 0
	for base: Vector3 in [RAMP_AT, LEDGE_AT]:
		for dz: float in [-1.5, -0.2, 0.15, 0.4, 1.0, 2.5]:
			for k: int in 8:
				var yaw: float = TAU * k / 8.0
				var from: Vector3 = base + Vector3(0.3, 3.5, dz)
				var p: Dictionary = trace(authority, from, Vector3.ZERO, yaw, 45)
				var q: Dictionary = trace(client, from, Vector3.ZERO, yaw, 45)
				runs += 1
				rejected += int(p["rejected"] > 0)
				stuck += int(p["stuck"])
				mismatched += int(p["path"] != q["path"])
	_check(rejected == 0 and stuck == 0, "runs_over_sloped_edges_never_hang rejected %d stuck %d of %d" % [rejected, stuck, runs])
	_check(mismatched == 0, "runs_client_match_authority %d/%d" % [mismatched, runs])

func _check_contact_normals(authority_hulls: Object, client_hulls: Object) -> void:
	var on_ramp: Dictionary = authority_hulls.call("contact", RAMP_AT + Vector3(0, 3.0 - 2.6 * 3.0 / 5.2 - 0.5 + 0.01, 2.6))
	_check(on_ramp.get("object_id") == "ramp" and (on_ramp["normal"] as Vector3).is_equal_approx(Vector3(0, 5.2, 3.0).normalized()), "ramp_contact_normal " + str(on_ramp))
	var on_chamfer: Dictionary = authority_hulls.call("contact", LEDGE_AT + Vector3(0, 1.17, 0.4))
	_check(on_chamfer.get("object_id") == "ledge" and (on_chamfer["normal"] as Vector3).y > 0.4 and (on_chamfer["normal"] as Vector3).y < cos(PI / 4.0), "chamfer_contact_is_too_steep_to_run " + str(on_chamfer))
	_check(authority_hulls.call("contact", LEDGE_AT + Vector3(0, 0, 3.0)).is_empty(), "no_contact_in_the_open")
	var mismatches: int = 0
	for ix: int in range(-8, 9):
		for iz: int in range(-6, 22):
			for y: float in [0.8, 1.2, 1.6, 2.4]:
				var feet: Vector3 = Vector3(ix * 0.61 + 4.0, y, iz * 0.29 - 0.5)
				if str(authority_hulls.call("contact", feet)) != str(client_hulls.call("contact", feet)):
					mismatches += 1
	_check(mismatches == 0, "client_and_authority_contacts_match %d" % mismatches)

func _check_sweep(authority: Object, client: Object) -> void:
	var into: Dictionary = authority.call("validate_motion", LEDGE_AT + Vector3(0, 0, 2.0), Vector3(0, 0, -2.0), true)
	_check(not bool(into.get("ok", true)) and into.get("object_id") == "ledge", "ledge_face_blocks " + str(into))
	_check(str(into) == str(client.call("validate_motion", LEDGE_AT + Vector3(0, 0, 2.0), Vector3(0, 0, -2.0), true)), "blocked_result_matches")

## Flat terrain at y = GROUND over x, z in [-16, 16].
static func _terrain() -> Object:
	var heights: PackedFloat32Array = PackedFloat32Array()
	heights.resize(17 * 17)
	heights.fill(GROUND)
	var terrain: Object = ClassDB.instantiate("OVSourceTerrainSamples")
	terrain.call("bind", heights, Vector2i(17, 17), Vector2(-16, -16), 2.0)
	return terrain

func _policy(terrain: Object, hulls: Object, catalog: Dictionary) -> Object:
	var boxes: Object = ClassDB.instantiate("OVStaticObjectBoxes")
	boxes.call("configure", catalog, false)
	var made: Object = ClassDB.instantiate("OVStaticWorldPolicy")
	made.call("configure", terrain)
	made.call("bind_hulls", hulls)
	made.call("bind_boxes", boxes)
	return made

static func state_at(position: Vector3, velocity: Vector3) -> Object:
	var state: Object = ClassDB.instantiate("OVMotionState")
	state.call("set_position", position)
	state.call("set_velocity", Vector3(velocity.x, 0, velocity.z))
	state.call("set_vertical_velocity", velocity.y)
	return state

## Client-style ticks (OVMovementStep.advance_move) holding `move` at `yaw`.
## "stuck": airborne and still for the last 10 ticks.
func trace(policy: Object, start: Vector3, velocity: Vector3, yaw: float, ticks: int, move: Vector2 = Vector2(0, 1)) -> Dictionary:
	var step: Object = ClassDB.instantiate("OVMovementStep")
	var state: Object = state_at(start, velocity)
	var query: Callable = Callable(policy, "validate_motion")
	var path: PackedVector3Array = PackedVector3Array()
	var rejected: int = 0
	var first_error: String = ""
	var still: int = 0
	for tick: int in ticks:
		var out: Dictionary = step.call("advance_move", state, move, yaw, false, TICK, [], query)
		if not bool(out.get("ok", false)):
			rejected += 1
			if first_error.is_empty():
				first_error = "%d %s %s" % [tick, out.get("error", ""), out.get("object_id", "")]
		else:
			var before: Vector3 = state.call("get_position")
			state = out["state"]
			var moved: bool = not (state.call("get_position") as Vector3).is_equal_approx(before)
			still = 0 if moved or bool(state.call("is_grounded")) else still + 1
		path.append(state.call("get_position"))
	return {"end": state.call("get_position"), "grounded": state.call("is_grounded"), "path": path,
		"rejected": rejected, "first_error": first_error, "stuck": still >= 10}

## Authority-style ticks (OVWorldMovementStep.advance with the actor alone).
func world_trace(policy: Object, start: Vector3, velocity: Vector3, yaw: float, ticks: int, move: Vector2 = Vector2(0, 1)) -> Dictionary:
	var states: Dictionary = {"a": state_at(start, velocity)}
	var commands: Dictionary = {"a": {"interval_start": true, "interval_seconds": TICK, "move": move, "yaw": yaw, "jump": false}}
	var queries: Dictionary = {"a": Callable(policy, "validate_motion")}
	var rejected: int = 0
	var first_error: String = ""
	for tick: int in ticks:
		var out: Dictionary = OVWorldMovementStep.advance(states, commands, queries, TICK, {})
		if bool(out.get("ok", false)):
			states = out["states"]
		else:
			rejected += 1
			if first_error.is_empty():
				first_error = "%d %s %s" % [tick, out.get("error", ""), out.get("object_id", "")]
	return {"end": states["a"].call("get_position"), "rejected": rejected, "first_error": first_error}

## Closed prism over x in [-half_width, half_width] with a convex (z, y)
## cross-section. Every triangle's front (Plane(a, b, c), clockwise) faces out
## of the solid, as in converted DTS collision meshes.
static func prism(section: Array, half_width: float) -> PackedVector3Array:
	var faces: PackedVector3Array = PackedVector3Array()
	var at: Callable = func(point: Vector2, x: float) -> Vector3: return Vector3(x, point.y, point.x)
	for index: int in range(1, section.size() - 1):
		faces.append_array([at.call(section[0], half_width), at.call(section[index], half_width), at.call(section[index + 1], half_width)])
		faces.append_array([at.call(section[0], -half_width), at.call(section[index + 1], -half_width), at.call(section[index], -half_width)])
	for index: int in section.size():
		var a: Vector2 = section[index]
		var b: Vector2 = section[(index + 1) % section.size()]
		faces.append_array([at.call(a, half_width), at.call(a, -half_width), at.call(b, -half_width)])
		faces.append_array([at.call(a, half_width), at.call(b, -half_width), at.call(b, half_width)])
	var centre: Vector3 = Vector3.ZERO
	for point: Vector3 in faces:
		centre += point
	centre /= faces.size()
	for index: int in range(0, faces.size(), 3):
		if Plane(faces[index], faces[index + 1], faces[index + 2]).distance_to(centre) > 0.0:
			var swap: Vector3 = faces[index + 1]
			faces[index + 1] = faces[index + 2]
			faces[index + 2] = swap
	return faces
