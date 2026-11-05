extends SceneTree
## World collision category timing: selecting it over a dense world spreads the
## wireframe building over frames, so no refresh (snapshot plus redraw) takes
## more than FRAME_LIMIT_MS; the drawing completes, matches a one-call build,
## and later refreshes after moving reuse the built wireframes.

const Checks = preload("res://tests/debug/debug_layout_checks.gd")
const Index = preload("res://addons/ov_toolkit/resources/debug/world_collision_index.gd")
const CATEGORY_ID: String = "world_collision"
const MESHES: int = 300
const HULL_BODIES: int = 4
const HULLS_PER_BODY: int = 800
## Upper bound for one refresh; the category's own build budget is 2 ms.
const FRAME_LIMIT_MS: float = 8.0

var checks: RefCounted
var owners: Dictionary = {}

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	checks = Checks.new(self)
	var world: Node3D = _dense_world()
	root.add_child(world)
	await physics_frame
	var catalog: Dictionary = {"objects": {}, "assets": {}}

	var reference: RefCounted = Index.new()
	reference.configure(catalog, owners)
	var started: int = Time.get_ticks_usec()
	var whole: Dictionary = reference.snapshot(Vector3.ZERO, 40.0)
	var one_call_ms: float = (Time.get_ticks_usec() - started) / 1000.0
	checks.check(whole["complete"] and whole["colliders"].size() == MESHES + HULL_BODIES, "one_call_build_complete")

	var index: RefCounted = Index.new()
	index.configure(catalog, owners)
	var made: Array = checks.make(Vector2i(1280, 720), 1.0, 0.0)
	var shell: Node3D = made[1]
	var origin: Array = [Vector3.ZERO]
	shell.call("set_provider", CATEGORY_ID, func() -> Dictionary: return {"index": index, "origin": origin[0], "radius": 40.0})
	await checks.settle()
	var category: Node3D = shell.call("get_category", CATEGORY_ID)
	var frames: Array[float] = []
	started = Time.get_ticks_usec()
	shell.call("set_active_category", CATEGORY_ID)
	shell.call("set_mode", 2)
	frames.append((Time.get_ticks_usec() - started) / 1000.0)
	var refreshes: int = 0
	while not bool(category.call("snapshot").get("complete", false)) and refreshes < 200:
		started = Time.get_ticks_usec()
		shell.call("refresh")
		frames.append((Time.get_ticks_usec() - started) / 1000.0)
		refreshes += 1
		await process_frame
	var snapshot: Dictionary = category.call("snapshot")
	checks.check(bool(snapshot.get("complete", false)) and refreshes > 1, "build_spread_over_refreshes %d" % refreshes)
	checks.check(_lines(snapshot) == _lines(whole), "spread_build_matches_one_call_build")
	checks.check(int(category.call("drawn_wire_vertices")) >= _lines(whole), "complete_wireframes_drawn")
	origin[0] = Vector3(0.6, 0, 0)
	started = Time.get_ticks_usec()
	shell.call("refresh")
	frames.append((Time.get_ticks_usec() - started) / 1000.0)
	checks.check(bool(category.call("snapshot").get("complete", false)), "moved_snapshot_reuses_built_wireframes")
	var worst: float = 0.0
	for frame: float in frames:
		worst = maxf(worst, frame)
	checks.check(worst <= FRAME_LIMIT_MS, "no_refresh_over_%.0f_ms (worst %.2f)" % [FRAME_LIMIT_MS, worst])
	print(JSON.stringify({"scope": "world_collision_timing", "one_call_build_ms": snappedf(one_call_ms, 0.01),
		"worst_refresh_ms": snappedf(worst, 0.01), "refreshes": refreshes, "lines": _lines(whole)}))
	made[0].free()
	world.queue_free()
	checks.finish("debug_world_collision_timing")

func _lines(snapshot: Dictionary) -> int:
	var total: int = 0
	for collider: Dictionary in snapshot["colliders"]:
		total += (collider["segments"] as PackedVector3Array).size()
	return total

## MESHES concave rock-like bodies (480 triangles each) and HULL_BODIES bodies
## of HULLS_PER_BODY convex hulls, all within 30 m of the origin.
func _dense_world() -> Node3D:
	var world: Node3D = Node3D.new()
	var rock: ConcavePolygonShape3D = ConcavePolygonShape3D.new()
	rock.set_faces(_sphere_faces(12, 20))
	var hull: ConvexPolygonShape3D = ConvexPolygonShape3D.new()
	hull.points = PackedVector3Array([Vector3(0, 0, 0), Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1), Vector3(1, 1, 0), Vector3(1, 0, 1), Vector3(0, 1, 1), Vector3(1, 1, 1)])
	for index: int in MESHES:
		var body: StaticBody3D = StaticBody3D.new()
		var holder: CollisionShape3D = CollisionShape3D.new()
		holder.shape = rock
		body.add_child(holder)
		body.position = Vector3(cos(index * 2.399) * 28.0 * sqrt(float(index) / MESHES), 0, sin(index * 2.399) * 28.0 * sqrt(float(index) / MESHES))
		world.add_child(body)
		owners[body.get_rid()] = "rock_%d" % index
	for index: int in HULL_BODIES:
		var body: StaticBody3D = StaticBody3D.new()
		for part: int in HULLS_PER_BODY:
			var holder: CollisionShape3D = CollisionShape3D.new()
			holder.shape = hull
			holder.position = Vector3(part % 20, part / 20 % 4, part / 80) * 1.1
			body.add_child(holder)
		body.position = Vector3(cos(index * 0.52) * 20.0, 0, sin(index * 0.52) * 20.0)
		world.add_child(body)
		owners[body.get_rid()] = "interior_%d" % index
	return world

static func _sphere_faces(rings: int, sectors: int) -> PackedVector3Array:
	var faces: PackedVector3Array = PackedVector3Array()
	var point: Callable = func(ring: int, sector: int) -> Vector3:
		var theta: float = PI * ring / rings
		var phi: float = TAU * sector / sectors
		return Vector3(sin(theta) * cos(phi), cos(theta), sin(theta) * sin(phi)) * 1.5
	for ring: int in rings:
		for sector: int in sectors:
			var a: Vector3 = point.call(ring, sector)
			var b: Vector3 = point.call(ring + 1, sector)
			var c: Vector3 = point.call(ring + 1, sector + 1)
			var d: Vector3 = point.call(ring, sector + 1)
			faces.append_array([a, b, c, a, c, d])
	return faces
