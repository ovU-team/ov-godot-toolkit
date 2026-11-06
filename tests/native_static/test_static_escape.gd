extends SceneTree
## A body that starts inside or overlapping a static collision mesh can always
## leave it. One closed 6 x 3 x 6 m box mesh stands on flat terrain, its faces
## wound outward like converted DTS collision meshes; the avatar starts inside
## it (the Hub2012 caveentrance spawn), overlapping one wall from outside, and
## resting against a wall.
##
## Protects: from inside the mesh the avatar walks out in all eight directions
## and jumps through its top without a rejected tick; overlapping a wall it can
## step away, while walking into the wall's front face is still blocked;
## resting against a wall it can walk along it; a standing body that overlaps a
## mesh passes a zero-motion check; a convex hull beside the path neither
## blocks it nor makes the mesh two-sided; the client's scene bodies and the
## authority's physics world give identical traces.
## Truth: ExtrudedPolyList::end (0x40fa50) in the 2015 Onverse.exe skips every
## polygon whose plane normal has a positive dot product with the motion
## (compared against 0.0 at 0x7531a0) before Player::updatePos (0x496150)
## collides with it, so faces seen from behind never block. Box size, start
## positions and the 0.21 m body half width are hand-derived fixture values.

const MASK: int = 1 << 19
const TICK: float = 0.032
const GROUND: float = 10.0
const HALF: float = 3.0
const HEIGHT: float = 3.0
const RADIUS: float = 0.21
## The mesh stands at the origin; feet positions below are relative to it.
const INSIDE: Vector3 = Vector3(0.0, GROUND, 0.0)
## Body box 0.05 m into the +x wall from outside.
const OVERLAPPING: Vector3 = Vector3(HALF + RADIUS - 0.05, GROUND, 0.0)
## Body box resting against the +x wall, 0.05 mm into it (a single-precision
## position left at contact).
const RESTING: Vector3 = Vector3(HALF + RADIUS - 0.00005, GROUND, 0.0)
## Inside the mesh, the body box 0.11 m through the +x wall from behind.
const WALL_INSIDE: Vector3 = Vector3(HALF - 0.1, GROUND, 0.0)
## A convex post outside the +x wall, 5 mm to the side of WALL_INSIDE's path.
const POST_MIN: Vector3 = Vector3(HALF + 0.2, GROUND, RADIUS + 0.005)
const POST_MAX: Vector3 = Vector3(HALF + 0.6, GROUND + 2.0, RADIUS + 0.4)

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("STATIC_ESCAPE_ASSERTION_FAILED " + label)

func _run() -> void:
	var faces: PackedVector3Array = box_faces()
	var world_owner: Object = ClassDB.instantiate("OVInteriorPhysicsWorld")
	var post: PackedVector3Array = box_points(POST_MIN, POST_MAX)
	var configured: Dictionary = world_owner.call("configure", [{"object_id": "rock", "asset_id": "rock.dts",
		"transform": Transform3D(), "rotation_angle": 0.0, "scale": Vector3.ONE, "faces": faces, "backface_collision": true},
		{"object_id": "post", "asset_id": "post.dif", "transform": Transform3D(), "rotation_angle": 0.0, "scale": Vector3.ONE,
		"hulls": [{"points": post}]}])
	_check(bool(configured.get("ok", false)), "authority_world_loads " + str(configured.get("error", "")))
	var scene: Node3D = Node3D.new()
	var shape: ConcavePolygonShape3D = ConcavePolygonShape3D.new()
	shape.backface_collision = true
	shape.set_faces(faces)
	var body: StaticBody3D = StaticBody3D.new()
	body.collision_layer = MASK
	var holder: CollisionShape3D = CollisionShape3D.new()
	holder.shape = shape
	body.add_child(holder)
	scene.add_child(body)
	var post_shape: ConvexPolygonShape3D = ConvexPolygonShape3D.new()
	post_shape.points = post
	var post_body: StaticBody3D = StaticBody3D.new()
	post_body.collision_layer = MASK
	var post_holder: CollisionShape3D = CollisionShape3D.new()
	post_holder.shape = post_shape
	post_body.add_child(post_holder)
	scene.add_child(post_body)
	root.add_child(scene)
	var authority_hulls: Object = ClassDB.instantiate("OVStaticHullQueries")
	authority_hulls.call("configure", configured.get("space", RID()), configured.get("body_objects", {}))
	var client_hulls: Object = ClassDB.instantiate("OVStaticHullQueries")
	client_hulls.call("configure", scene.get_world_3d().space, {body.get_rid(): "rock", post_body.get_rid(): "post"}, MASK)
	await physics_frame
	await physics_frame
	var terrain: Object = _terrain()
	var authority: Object = _policy(terrain, authority_hulls)
	var client: Object = _policy(terrain, client_hulls)

	_check(not str(authority_hulls.call("penetration", OVERLAPPING)).is_empty(), "fixture_overlap_start_overlaps")
	_check(str(authority_hulls.call("penetration", INSIDE)).is_empty(), "fixture_inside_start_touches_nothing")
	_check_walk_out(authority, client)
	_check_jump_out(authority, client)
	_check_overlap(authority, client)
	_check_resting(authority, client)
	_check_beside_hull(authority, client)

	world_owner.call("reset")
	scene.queue_free()
	print(JSON.stringify({"scope": "static_escape", "checks": checks, "failures": failures}))
	if failures == 0:
		print("STATIC_ESCAPE_OK")
	quit(0 if failures == 0 else 1)

## Started inside the mesh: every direction leaves it within 30 ticks.
func _check_walk_out(authority: Object, client: Object) -> void:
	var stuck: Array = []
	var mismatched: int = 0
	for k: int in 8:
		var yaw: float = TAU * k / 8.0
		var a: Dictionary = trace(authority, INSIDE, yaw, false, 30)
		var c: Dictionary = trace(client, INSIDE, yaw, false, 30)
		var w: Dictionary = world_trace(authority, INSIDE, yaw, false, 30)
		var end: Vector3 = a["end"]
		if a["rejected"] > 0 or w["rejected"] > 0 or maxf(absf(end.x), absf(end.z)) < HALF + RADIUS or not (w["end"] as Vector3).is_equal_approx(end):
			stuck.append("yaw %d end %s %s %s" % [k, end, a["first_error"], w["first_error"]])
		mismatched += int(a["path"] != c["path"])
	_check(stuck.is_empty(), "walks_out_of_the_mesh_in_every_direction " + str(stuck))
	_check(mismatched == 0, "walk_out_client_matches_authority %d" % mismatched)

## Started inside the mesh: a jump rises through its top face.
func _check_jump_out(authority: Object, client: Object) -> void:
	var a: Dictionary = trace(authority, INSIDE, 0.0, true, 20, Vector2.ZERO)
	var c: Dictionary = trace(client, INSIDE, 0.0, true, 20, Vector2.ZERO)
	_check(a["rejected"] == 0 and a["apex"] > INSIDE.y + 2.0, "jumps_inside_the_mesh apex %.3f %s" % [a["apex"], a["first_error"]])
	_check(a["path"] == c["path"], "jump_client_matches_authority")

## Overlapping the +x wall from outside: stepping away (+x) works, pushing in
## (-x) through the front face does not, and standing still is valid.
func _check_overlap(authority: Object, client: Object) -> void:
	var still: Dictionary = authority.call("validate_motion", OVERLAPPING, Vector3.ZERO, true)
	_check(bool(still.get("ok", false)), "standing_in_overlap_is_valid " + str(still))
	var away: Dictionary = authority.call("validate_motion", OVERLAPPING, Vector3(0.192, 0, 0), true)
	_check(bool(away.get("ok", false)), "steps_away_from_the_overlapped_wall " + str(away))
	var into: Dictionary = authority.call("validate_motion", OVERLAPPING, Vector3(-0.192, 0, 0), true)
	_check(not bool(into.get("ok", true)) and into.get("object_id") == "rock", "front_face_still_blocks " + str(into))
	_check(str(into) == str(client.call("validate_motion", OVERLAPPING, Vector3(-0.192, 0, 0), true)), "blocked_result_matches")
	var a: Dictionary = trace(authority, OVERLAPPING, -PI / 2.0, false, 15)
	var c: Dictionary = trace(client, OVERLAPPING, -PI / 2.0, false, 15)
	var w: Dictionary = world_trace(authority, OVERLAPPING, -PI / 2.0, false, 15)
	_check(a["rejected"] == 0 and w["rejected"] == 0 and (a["end"] as Vector3).x > OVERLAPPING.x + 2.0,
		"walks_away_from_the_overlapped_wall %s %s %s" % [a["end"], a["first_error"], w["first_error"]])
	_check(a["path"] == c["path"], "overlap_client_matches_authority")

## Resting against the +x wall: walking along it (-z) is not blocked.
func _check_resting(authority: Object, client: Object) -> void:
	var along: Dictionary = authority.call("validate_motion", RESTING, Vector3(0, 0, -0.192), true)
	_check(bool(along.get("ok", false)), "slides_along_a_touched_wall " + str(along))
	var a: Dictionary = trace(authority, RESTING, 0.0, false, 15)
	var c: Dictionary = trace(client, RESTING, 0.0, false, 15)
	_check(a["rejected"] == 0 and (a["end"] as Vector3).z < RESTING.z - 2.0, "walks_along_the_wall %s %s" % [a["end"], a["first_error"]])
	_check(a["path"] == c["path"], "resting_client_matches_authority")

## Inside the mesh through its +x wall, with the convex post within reach
## of the path but not on it: stepping out is not blocked by the wall.
func _check_beside_hull(authority: Object, client: Object) -> void:
	var out: Dictionary = authority.call("validate_motion", WALL_INSIDE, Vector3(0.192, 0, 0), true)
	_check(bool(out.get("ok", false)), "leaves_through_a_wall_beside_a_hull " + str(out))
	_check(str(out) == str(client.call("validate_motion", WALL_INSIDE, Vector3(0.192, 0, 0), true)), "beside_hull_client_matches_authority")
	var hit: Dictionary = authority.call("validate_motion", WALL_INSIDE + Vector3(0, 0, 0.3), Vector3(0.192, 0, 0), true)
	_check(not bool(hit.get("ok", true)) and hit.get("object_id") == "post", "the_post_still_blocks " + str(hit))

## Corner points of an axis-aligned convex hull.
static func box_points(low: Vector3, high: Vector3) -> PackedVector3Array:
	var points: PackedVector3Array = PackedVector3Array()
	for index: int in 8:
		points.append(Vector3(high.x if index & 1 else low.x, high.y if index & 2 else low.y, high.z if index & 4 else low.z))
	return points

## Closed axis-aligned box mesh, x and z in [-HALF, HALF], y in [GROUND,
## GROUND + HEIGHT], each triangle's front (Plane(a, b, c)) facing out.
static func box_faces() -> PackedVector3Array:
	var c: Array[Vector3] = []
	for index: int in 8:
		c.append(Vector3(HALF if index & 1 else -HALF, GROUND + (HEIGHT if index & 2 else 0.0), HALF if index & 4 else -HALF))
	var faces: PackedVector3Array = PackedVector3Array()
	for quad: Array in [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]:
		var tris: Array = [[c[quad[0]], c[quad[1]], c[quad[2]]], [c[quad[0]], c[quad[2]], c[quad[3]]]]
		for tri: Array in tris:
			var centre: Vector3 = Vector3(0, GROUND + HEIGHT * 0.5, 0)
			if Plane(tri[0], tri[1], tri[2]).distance_to(centre) > 0.0:
				faces.append_array([tri[0], tri[2], tri[1]])
			else:
				faces.append_array([tri[0], tri[1], tri[2]])
	return faces

## Flat terrain at y = GROUND over x, z in [-16, 16].
static func _terrain() -> Object:
	var heights: PackedFloat32Array = PackedFloat32Array()
	heights.resize(17 * 17)
	heights.fill(GROUND)
	var terrain: Object = ClassDB.instantiate("OVSourceTerrainSamples")
	terrain.call("bind", heights, Vector2i(17, 17), Vector2(-16, -16), 2.0)
	return terrain

func _policy(terrain: Object, hulls: Object) -> Object:
	var boxes: Object = ClassDB.instantiate("OVStaticObjectBoxes")
	boxes.call("configure", {"assets": {}, "objects": {}}, false)
	var made: Object = ClassDB.instantiate("OVStaticWorldPolicy")
	made.call("configure", terrain)
	made.call("bind_hulls", hulls)
	made.call("bind_boxes", boxes)
	return made

## Client-style ticks (OVMovementStep.advance_move) holding `move` at `yaw`,
## jumping on the first tick when `jump` is set.
func trace(policy: Object, start: Vector3, yaw: float, jump: bool, ticks: int, move: Vector2 = Vector2(0, 1)) -> Dictionary:
	var step: Object = ClassDB.instantiate("OVMovementStep")
	var state: Object = ClassDB.instantiate("OVMotionState")
	state.call("set_position", start)
	var query: Callable = Callable(policy, "validate_motion")
	var path: PackedVector3Array = PackedVector3Array()
	var rejected: int = 0
	var first_error: String = ""
	var apex: float = start.y
	for tick: int in ticks:
		var out: Dictionary = step.call("advance_move", state, move, yaw, jump and tick == 0, TICK, [], query)
		if not bool(out.get("ok", false)):
			rejected += 1
			if first_error.is_empty():
				first_error = "%d %s %s" % [tick, out.get("error", ""), out.get("object_id", "")]
		else:
			state = out["state"]
		path.append(state.call("get_position"))
		apex = maxf(apex, (state.call("get_position") as Vector3).y)
	return {"end": state.call("get_position"), "path": path, "rejected": rejected, "first_error": first_error, "apex": apex}

## Authority-style ticks (OVWorldMovementStep.advance with the actor alone).
func world_trace(policy: Object, start: Vector3, yaw: float, jump: bool, ticks: int, move: Vector2 = Vector2(0, 1)) -> Dictionary:
	var state: Object = ClassDB.instantiate("OVMotionState")
	state.call("set_position", start)
	var states: Dictionary = {"a": state}
	var queries: Dictionary = {"a": Callable(policy, "validate_motion")}
	var rejected: int = 0
	var first_error: String = ""
	for tick: int in ticks:
		var commands: Dictionary = {"a": {"interval_start": true, "interval_seconds": TICK, "move": move, "yaw": yaw, "jump": jump and tick == 0}}
		var out: Dictionary = OVWorldMovementStep.advance(states, commands, queries, TICK, {})
		if bool(out.get("ok", false)):
			states = out["states"]
		else:
			rejected += 1
			if first_error.is_empty():
				first_error = "%d %s %s" % [tick, out.get("error", ""), out.get("object_id", "")]
	return {"end": states["a"].call("get_position"), "rejected": rejected, "first_error": first_error}
