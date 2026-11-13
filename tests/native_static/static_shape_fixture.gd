extends RefCounted
## A small converted world on disk: one DTS collision mesh (a 0.5 x 2 x 0.5 m
## pillar) far smaller than its 6 x 3 x 6 m visual bounds, placed twice
## ("source_rotated" turned 30 degrees and scaled 2 x 1.5 x 0.5, "source_plain"
## unrotated), plus an "unknown" and a "blocked" object with the same visual
## bounds and no collision mesh. Files follow the world asset layout
## (assets/<sha>.json, collisions/<sha>/collision.tres) under world_root.

const PILLAR_ASSET: String = "~/data/live_assets/shapes/static/fixture/pillar.dts"
const ROCK_ASSET: String = "~/data/live_assets/shapes/static/fixture/rock.dts"
const CORAL_ASSET: String = "~/data/live_assets/shapes/static/fixture/coral.dts"
const PILLAR_SHA: String = "1111111111111111111111111111111111111111111111111111111111111111"
const PILLAR_HALF: float = 0.25
const PILLAR_HEIGHT: float = 2.0
const ROTATION: float = PI / 6.0
const SCALE: Vector3 = Vector3(2.0, 1.5, 0.5)
const BOUNDS: Dictionary = {"space": "asset_local", "godot_min": [-3.0, 0.0, -3.0], "godot_max": [3.0, 3.0, 3.0]}

var world_root: String
var catalog: Dictionary
var shape_path: String

## Writes the fixture files under `directory` (absolute) and builds the catalog.
func _init(directory: String) -> void:
	world_root = directory.path_join("sli008/Fixture")
	DirAccess.make_dir_recursive_absolute(world_root.path_join("assets"))
	DirAccess.make_dir_recursive_absolute(world_root.path_join("collisions/" + PILLAR_SHA))
	var shape_rel: String = "collisions/%s/collision.tres" % PILLAR_SHA
	shape_path = world_root.path_join(shape_rel)
	var shape: ConcavePolygonShape3D = ConcavePolygonShape3D.new()
	shape.backface_collision = true
	shape.set_faces(pillar_faces())
	ResourceSaver.save(shape, shape_path)
	write_metadata(FileAccess.get_sha256(shape_path))
	catalog = {
		"assets": {
			PILLAR_ASSET: {"asset_id": PILLAR_ASSET, "source_sha256": PILLAR_SHA, "resource": {"metadata": "assets/%s.json" % PILLAR_SHA}},
			ROCK_ASSET: {"asset_id": ROCK_ASSET, "source_sha256": "2".repeat(64), "resource": {"metadata": "assets/%s.json" % "2".repeat(64)}},
			CORAL_ASSET: {"asset_id": CORAL_ASSET, "source_sha256": "3".repeat(64), "resource": {"metadata": "assets/%s.json" % "3".repeat(64)}},
		},
		"objects": {
			"source_rotated": object("source_rotated", PILLAR_ASSET, "source", Vector3(5, 0, 0), ROTATION, SCALE),
			"source_plain": object("source_plain", PILLAR_ASSET, "source", Vector3(0, 0, -6), 0.0, Vector3.ONE),
			"unknown_rock": object("unknown_rock", ROCK_ASSET, "unknown", Vector3(-5, 0, 0), 0.0, Vector3.ONE),
			"blocked_coral": object("blocked_coral", CORAL_ASSET, "blocked", Vector3(0, 0, 9), 0.0, Vector3.ONE),
		},
	}

## Rewrites the pillar's converter metadata with the given shape hash.
func write_metadata(shape_sha256: String) -> void:
	var metadata: Dictionary = {"collision": {"schema": "sli008.collision.v1", "status": "source",
		"source": {"reference": PILLAR_ASSET, "sha256": PILLAR_SHA},
		"shape_resource": "collisions/%s/collision.tres" % PILLAR_SHA, "shape_sha256": shape_sha256}}
	var file: FileAccess = FileAccess.open(world_root.path_join("assets/%s.json" % PILLAR_SHA), FileAccess.WRITE)
	file.store_string(JSON.stringify(metadata))
	file.close()

static func object(object_id: String, asset_id: String, profile: String, position: Vector3, angle: float, scale: Vector3) -> Dictionary:
	return {"object_id": object_id, "class": "ClientEditTSStatic", "asset_id": asset_id, "collision_profile": profile,
		"bounds": BOUNDS, "transform": {"position": [position.x, position.y, position.z], "rotation": [0.0, 1.0, 0.0, angle], "scale": [scale.x, scale.y, scale.z]}}

## Placement the catalog gives an object (axis-angle rotation, then scale).
func placement(object_id: String) -> Transform3D:
	var tr: Dictionary = catalog["objects"][object_id]["transform"]
	var r: Array = tr["rotation"]
	var basis: Basis = Basis(Vector3(r[0], r[1], r[2]).normalized(), r[3]) * Basis.from_scale(Vector3(tr["scale"][0], tr["scale"][1], tr["scale"][2]))
	return Transform3D(basis, Vector3(tr["position"][0], tr["position"][1], tr["position"][2]))

## Triangles of a closed axis-aligned box around the pillar.
static func pillar_faces() -> PackedVector3Array:
	var h: float = PILLAR_HALF
	var c: Array[Vector3] = []
	for index: int in 8:
		c.append(Vector3(h if index & 1 else -h, PILLAR_HEIGHT if index & 2 else 0.0, h if index & 4 else -h))
	var faces: PackedVector3Array = PackedVector3Array()
	for quad: Array in [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]:
		faces.append_array([c[quad[0]], c[quad[1]], c[quad[2]], c[quad[0]], c[quad[2]], c[quad[3]]])
	return faces

## The world asset scene form a client loads: Collision_<id> StaticBody3D nodes with
## the shape resource, placed by position, quaternion and scale.
func build_scene() -> Node3D:
	var world: Node3D = Node3D.new()
	world.name = "Fixture"
	var shape: Shape3D = ResourceLoader.load(shape_path)
	for object_id: String in ["source_rotated", "source_plain"]:
		var tr: Dictionary = catalog["objects"][object_id]["transform"]
		var body: StaticBody3D = StaticBody3D.new()
		body.name = "Collision_" + object_id
		body.position = Vector3(tr["position"][0], tr["position"][1], tr["position"][2])
		body.quaternion = Quaternion(Vector3.UP, tr["rotation"][3])
		body.scale = Vector3(tr["scale"][0], tr["scale"][1], tr["scale"][2])
		var holder: CollisionShape3D = CollisionShape3D.new()
		holder.shape = shape
		body.add_child(holder)
		world.add_child(body)
	return world

## Flat terrain at y = 0 over x, z in [-16, 16].
static func flat_terrain() -> Object:
	var heights: PackedFloat32Array = PackedFloat32Array()
	heights.resize(17 * 17)
	var terrain: Object = ClassDB.instantiate("OVSourceTerrainSamples")
	terrain.call("bind", heights, Vector2i(17, 17), Vector2(-16, -16), 2.0)
	return terrain

## A movement policy over terrain, one hull query object and the catalog boxes.
func policy(terrain: Object, hulls: Object, legacy_boxes: bool = false) -> Object:
	var boxes: Object = ClassDB.instantiate("OVStaticObjectBoxes")
	boxes.call("configure", catalog, legacy_boxes)
	var made: Object = ClassDB.instantiate("OVStaticWorldPolicy")
	made.call("configure", terrain)
	made.call("bind_hulls", hulls)
	made.call("bind_boxes", boxes)
	return made

## Steps of 0.192 m (6 m/s at 32 ms) from `start` along `direction`:
## {"steps": n taken, "error": "", "object_id": ""}.
static func walk(motion_policy: Object, start: Vector3, direction: Vector3, steps: int) -> Dictionary:
	var position: Vector3 = start
	for index: int in steps:
		var result: Dictionary = motion_policy.call("validate_motion", position, direction.normalized() * 0.192, true)
		if not bool(result.get("ok", false)):
			return {"steps": index, "error": str(result.get("error", "")), "object_id": str(result.get("object_id", "")), "position": position}
		position = result["position"]
	return {"steps": steps, "error": "", "object_id": "", "position": position}
