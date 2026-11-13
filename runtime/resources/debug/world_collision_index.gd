class_name OVWorldCollisionIndex
extends RefCounted
## Read-only index of the colliders a world has loaded, for the World collision
## debug category and for provenance captures.
##
## configure() takes what the movement policy queries: the physics bodies in
## the hull query space (body RID -> object_id, from
## OVSceneCollisionBinder.prepare_world_bodies / prepare_static_shape_bodies
## on the client or OVInteriorPhysicsWorld.configure on the authority), the
## OVStaticObjectBoxes the policy holds, the OVSourceTerrainSamples terrain and
## optional trigger or vehicle blocker volumes. It reads shapes and transforms through
## PhysicsServer3D and the boxes' recorded colliders; it never changes a body,
## a shape or the catalog, so indexing cannot change movement.
##
## Every collider carries provenance from the world catalog: object_id, class,
## asset path, source sha256, collision_profile and the converter step that
## produced it. A body or box whose object_id is not in the catalog has the
## step NO_SOURCE and is drawn as a static mesh when its shape is concave,
## else as an interior hull. A body whose catalog object has the "blocker"
## profile is a player blocker loaded by OVSourceBlockers.

const KIND_TERRAIN: String = "terrain"
const KIND_HULL: String = "interior_hull"
const KIND_MESH: String = "static_mesh"
const KIND_BOX: String = "legacy_box"
const KIND_VOLUME: String = "volume"
const KIND_BLOCKER: String = "source_blocker"
const KINDS: Array[String] = [KIND_TERRAIN, KIND_HULL, KIND_MESH, KIND_BLOCKER, KIND_BOX, KIND_VOLUME]
## What each collider kind shows as its provenance: the converter "step" label and the ledger
## "component" ID that owns the code producing that collision (docs/reference/onverse-unbounded.md).
## The converters write the hull, mesh and blocker geometry and the catalog volumes; the runtime
## samples the terrain heightfield and draws the legacy visual box (toolkit.godot.content). This is
## the one table: tools/native/world_collision_provenance.py carries the same pairs for its CSV
## and a test compares the two. The panel shows them on separate rows, so each fits its own row.
const STEPS: Dictionary = {
	KIND_TERRAIN: {"step": "terrain heightfield", "component": "toolkit.godot.content"},
	KIND_HULL: {"step": "dif hull", "component": "toolkit.converters"},
	KIND_MESH: {"step": "dts collision mesh", "component": "toolkit.converters"},
	KIND_BOX: {"step": "legacy visual box", "component": "toolkit.godot.content"},
	KIND_VOLUME: {"step": "catalog volume", "component": "toolkit.converters"},
	KIND_BLOCKER: {"step": "source blocker", "component": "toolkit.converters"},
}
const NO_SOURCE: String = "no source"
const INTERIOR_CLASSES: Array[String] = ["ClientEditInteriorInstance", "InteriorInstance"]

var _objects: Dictionary = {}
var _assets: Dictionary = {}
## One entry per collider: {kind, object_id, body (RID) or segments, aabb}.
var _colliders: Array[Dictionary] = []
var _terrain: Object
var _terrain_spacing: float = 8.0
var _edges: Dictionary = {}
## World-space line pairs per body RID, built once: indexed bodies are static.
var _body_lines: Dictionary = {}
## Bodies whose build a time budget interrupted: RID -> [next shape index, lines so far].
var _partial: Dictionary = {}

## Indexes the loaded colliders. `volumes` holds trigger or blocker boxes
## {object_id, transform (Transform3D), min, max (Vector3, local)} when the
## host loads them.
func configure(catalog: Dictionary, body_objects: Dictionary, boxes: Object = null, terrain: Object = null, volumes: Array = []) -> void:
	_objects = catalog.get("objects", {}) if catalog.get("objects") is Dictionary else {}
	_assets = catalog.get("assets", {}) if catalog.get("assets") is Dictionary else {}
	_colliders.clear()
	_edges.clear()
	_body_lines.clear()
	_partial.clear()
	_terrain = terrain if terrain != null and bool(terrain.call("is_bound")) else null
	if _terrain != null:
		_terrain_spacing = maxf(float(_terrain.call("get_spacing")), 1.0)
	for body: RID in body_objects:
		var object_id: String = str(body_objects[body])
		var aabb: AABB = _body_aabb(body)
		if aabb.size == Vector3.ZERO and aabb.position == Vector3.ZERO:
			continue
		_colliders.append({"kind": _body_kind(object_id, body), "object_id": object_id, "body": body, "aabb": aabb})
	if boxes != null:
		for raw: Variant in boxes.call("get_colliders"):
			var box: Dictionary = raw
			var xform: Transform3D = (box["inverse"] as Transform3D).affine_inverse()
			var segments: PackedVector3Array = _box_segments(xform, box["local_min"], box["local_max"])
			_colliders.append({"kind": KIND_BOX, "object_id": str(box["object_id"]), "segments": segments,
				"aabb": AABB(box["world_min"], (box["world_max"] as Vector3) - (box["world_min"] as Vector3))})
	for raw: Variant in volumes:
		var volume: Dictionary = raw
		var segments: PackedVector3Array = _box_segments(volume["transform"], volume["min"], volume["max"])
		_colliders.append({"kind": KIND_VOLUME, "object_id": str(volume.get("object_id", "")), "segments": segments, "aabb": _points_aabb(segments)})

## Colliders loaded per kind over the whole world (terrain counts as one).
func totals() -> Dictionary:
	var counts: Dictionary = {}
	for kind: String in KINDS:
		counts[kind] = 0
	for collider: Dictionary in _colliders:
		counts[collider["kind"]] += 1
	counts[KIND_TERRAIN] = 1 if _terrain != null else 0
	return counts

## Colliders whose bounds come within `radius` of `origin`, nearest first:
## {origin, radius, counts {kind: n}, colliders [{kind, object_id, distance,
## aabb, segments (world-space line pairs), provenance}], terrain_segments,
## complete, pending}.
##
## A body's wireframe is built from its physics shapes the first time it is in
## range and kept. With `budget_usec` >= 0, building stops once that many
## microseconds have passed (nearest bodies first, checked after every shape,
## so an interior of hundreds of hulls spans several calls): the remaining
## colliders are still counted and listed, with empty segments, `complete` is
## false and `pending` counts them; calling again continues the work. A
## negative budget builds everything in this call.
func snapshot(origin: Vector3, radius: float, budget_usec: int = -1) -> Dictionary:
	var started: int = Time.get_ticks_usec()
	var found: Array[Dictionary] = []
	var counts: Dictionary = {}
	for kind: String in KINDS:
		counts[kind] = 0
	var reach: AABB = AABB(origin - Vector3.ONE * radius, Vector3.ONE * radius * 2.0)
	for collider: Dictionary in _colliders:
		var aabb: AABB = collider["aabb"]
		if not reach.intersects(aabb):
			continue
		var distance: float = _distance_to(aabb, origin)
		if distance > radius:
			continue
		counts[collider["kind"]] += 1
		found.append({"kind": collider["kind"], "object_id": collider["object_id"], "distance": distance, "aabb": aabb,
			"segments": collider.get("segments", PackedVector3Array()), "body": collider.get("body", RID()),
			"provenance": provenance(collider["object_id"], collider["kind"])})
	found.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return a["distance"] < b["distance"])
	var pending: int = 0
	for entry: Dictionary in found:
		var body: RID = entry["body"]
		entry.erase("body")
		if not body.is_valid():
			continue
		if not _body_lines.has(body) and not _build_body(body, started + budget_usec if budget_usec >= 0 else -1):
			pending += 1
			continue
		entry["segments"] = _body_lines[body]
	var terrain: PackedVector3Array = _terrain_segments(origin, radius)
	counts[KIND_TERRAIN] = terrain.size() / 2
	return {"origin": origin, "radius": radius, "counts": counts, "colliders": found, "terrain_segments": terrain,
		"complete": pending == 0, "pending": pending}

## Catalog provenance of one collider: {object_id, class, asset, source_sha256,
## collision_profile, step, component}. Unknown object ids get step and component NO_SOURCE.
func provenance(object_id: String, kind: String) -> Dictionary:
	var entry: Variant = _objects.get(object_id)
	if not (entry is Dictionary):
		return {"object_id": object_id, "class": "", "asset": "", "source_sha256": "", "collision_profile": "", "step": NO_SOURCE, "component": NO_SOURCE}
	var asset_id: String = str(entry.get("asset_id", ""))
	var asset: Dictionary = _assets.get(asset_id, {}) if _assets.get(asset_id) is Dictionary else {}
	return {"object_id": object_id, "class": str(entry.get("class", "")), "asset": asset_id,
		"source_sha256": str(asset.get("source_sha256", "")), "collision_profile": str(entry.get("collision_profile", "")),
		"step": str(STEPS[kind]["step"]) if STEPS.has(kind) else NO_SOURCE,
		"component": str(STEPS[kind]["component"]) if STEPS.has(kind) else NO_SOURCE}

func _is_interior(entry: Dictionary) -> bool:
	if INTERIOR_CLASSES.has(str(entry.get("class", ""))):
		return true
	var asset: Variant = _assets.get(str(entry.get("asset_id", "")))
	return asset is Dictionary and str(asset.get("kind", "")) == "interior"

func _body_kind(object_id: String, body: RID) -> String:
	var entry: Variant = _objects.get(object_id)
	if entry is Dictionary:
		if str(entry.get("collision_profile", "")) == "blocker":
			return KIND_BLOCKER
		return KIND_HULL if _is_interior(entry) else KIND_MESH
	for index: int in PhysicsServer3D.body_get_shape_count(body):
		if PhysicsServer3D.shape_get_type(PhysicsServer3D.body_get_shape(body, index)) == PhysicsServer3D.SHAPE_CONCAVE_POLYGON:
			return KIND_MESH
	return KIND_HULL

func _shape_points(shape: RID) -> PackedVector3Array:
	var data: Variant = PhysicsServer3D.shape_get_data(shape)
	match PhysicsServer3D.shape_get_type(shape):
		PhysicsServer3D.SHAPE_CONVEX_POLYGON:
			return data
		PhysicsServer3D.SHAPE_CONCAVE_POLYGON:
			return (data as Dictionary).get("faces", PackedVector3Array())
		PhysicsServer3D.SHAPE_BOX:
			var half: Vector3 = data
			return _box_segments(Transform3D.IDENTITY, -half, half)
	return PackedVector3Array()

func _body_aabb(body: RID) -> AABB:
	var xform: Transform3D = PhysicsServer3D.body_get_state(body, PhysicsServer3D.BODY_STATE_TRANSFORM)
	var points: PackedVector3Array = PackedVector3Array()
	for index: int in PhysicsServer3D.body_get_shape_count(body):
		var shape_xform: Transform3D = xform * PhysicsServer3D.body_get_shape_transform(body, index)
		for point: Vector3 in _shape_points(PhysicsServer3D.body_get_shape(body, index)):
			points.append(shape_xform * point)
	return _points_aabb(points)

## Local line pairs of one shape, computed once per shape RID.
func _shape_edges(shape: RID) -> PackedVector3Array:
	if _edges.has(shape):
		return _edges[shape]
	var lines: PackedVector3Array = PackedVector3Array()
	match PhysicsServer3D.shape_get_type(shape):
		PhysicsServer3D.SHAPE_CONVEX_POLYGON:
			var hull: ConvexPolygonShape3D = ConvexPolygonShape3D.new()
			hull.points = PhysicsServer3D.shape_get_data(shape)
			var mesh: ArrayMesh = hull.get_debug_mesh()
			for surface: int in mesh.get_surface_count():
				if mesh.surface_get_primitive_type(surface) == Mesh.PRIMITIVE_LINES:
					lines = mesh.surface_get_arrays(surface)[Mesh.ARRAY_VERTEX]
					break
		PhysicsServer3D.SHAPE_CONCAVE_POLYGON:
			var faces: PackedVector3Array = (PhysicsServer3D.shape_get_data(shape) as Dictionary).get("faces", PackedVector3Array())
			var seen: Dictionary = {}
			for corner: int in range(0, faces.size() - 2, 3):
				for edge: Array in [[0, 1], [1, 2], [2, 0]]:
					var a: Vector3 = faces[corner + edge[0]]
					var b: Vector3 = faces[corner + edge[1]]
					var key: Array = [a, b] if a < b else [b, a]
					if not seen.has(key):
						seen[key] = true
						lines.append(a)
						lines.append(b)
		PhysicsServer3D.SHAPE_BOX:
			lines = _shape_points(shape)
	_edges[shape] = lines
	return lines

## Adds a body's world-space lines shape by shape until `deadline_usec`
## (Time.get_ticks_usec(); negative for none). True once the body is complete.
func _build_body(body: RID, deadline_usec: int) -> bool:
	var progress: Array = _partial.get(body, [0, PackedVector3Array()])
	_partial.erase(body)  # sole owner of the lines while appending
	var next: int = progress[0]
	var segments: PackedVector3Array = progress[1]
	progress.clear()
	var xform: Transform3D = PhysicsServer3D.body_get_state(body, PhysicsServer3D.BODY_STATE_TRANSFORM)
	var count: int = PhysicsServer3D.body_get_shape_count(body)
	while next < count:
		if deadline_usec >= 0 and Time.get_ticks_usec() >= deadline_usec:
			_partial[body] = [next, segments]
			return false
		var shape_xform: Transform3D = xform * PhysicsServer3D.body_get_shape_transform(body, next)
		segments.append_array(shape_xform * _shape_edges(PhysicsServer3D.body_get_shape(body, next)))
		next += 1
	_body_lines[body] = segments
	return true

func _terrain_segments(origin: Vector3, radius: float) -> PackedVector3Array:
	var segments: PackedVector3Array = PackedVector3Array()
	if _terrain == null:
		return segments
	var step: float = _terrain_spacing
	var low: Vector2 = Vector2(floorf((origin.x - radius) / step), floorf((origin.z - radius) / step)) * step
	var count: int = ceili(radius * 2.0 / step) + 1
	for i: int in count + 1:
		for j: int in count + 1:
			var x: float = low.x + i * step
			var z: float = low.y + j * step
			if Vector2(x - origin.x, z - origin.z).length() > radius:
				continue
			var here: float = _terrain.call("height_at", x, z)
			if not is_finite(here):
				continue
			for next: Vector2 in [Vector2(x + step, z), Vector2(x, z + step)]:
				var there: float = _terrain.call("height_at", next.x, next.y)
				if is_finite(there):
					segments.append(Vector3(x, here, z))
					segments.append(Vector3(next.x, there, next.y))
	return segments

static func _box_segments(xform: Transform3D, low: Vector3, high: Vector3) -> PackedVector3Array:
	var corners: Array[Vector3] = []
	for index: int in 8:
		corners.append(xform * Vector3(high.x if index & 1 else low.x, high.y if index & 2 else low.y, high.z if index & 4 else low.z))
	var segments: PackedVector3Array = PackedVector3Array()
	for edge: Array in [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]]:
		segments.append(corners[edge[0]])
		segments.append(corners[edge[1]])
	return segments

static func _points_aabb(points: PackedVector3Array) -> AABB:
	if points.is_empty():
		return AABB()
	var aabb: AABB = AABB(points[0], Vector3.ZERO)
	for point: Vector3 in points:
		aabb = aabb.expand(point)
	return aabb

static func _distance_to(aabb: AABB, point: Vector3) -> float:
	var nearest: Vector3 = point.clamp(aabb.position, aabb.end)
	return nearest.distance_to(point)
