extends RefCounted
## Immutable source-object boxes and their spatial index. Interior hulls are
## deliberately excluded. Catalog/hash ownership remains with the world loader.

const INTERIOR_CLASSES: Array[String] = ["ClientEditInteriorInstance", "InteriorInstance"]
const STATIC_GRID_CELL: float = 16.0
const COLLISION_EPSILON: float = 0.0001
var colliders: Array[Dictionary] = []
var stats: Dictionary = {}
var grid: Dictionary = {}

func _init(world_doc: Dictionary, legacy_visual_boxes: bool = false) -> void:
	colliders = _build(world_doc, legacy_visual_boxes)

func _build(world_doc: Dictionary, legacy_visual_boxes: bool) -> Array[Dictionary]:
	var out: Array[Dictionary] = []
	stats = {"blocking": 0, "rotated": 0, "skipped_degenerate_scale": 0, "zero_axis_identity": 0, "dts_profiles_excluded": 0, "legacy_visual_boxes": legacy_visual_boxes}
	var objects_raw: Variant = world_doc.get("objects", {})
	var object_values: Array = objects_raw.values() if objects_raw is Dictionary else (objects_raw if objects_raw is Array else [])
	for entry: Variant in object_values:
		if not (entry is Dictionary):
			continue
		var obj: Dictionary = entry
		if str(obj.get("collision_profile", "none")) == "none":
			continue
		# Interiors collide against their source hulls, never a box.
		var asset_rec: Variant = (world_doc.get("assets", {}) as Dictionary).get(str(obj.get("asset_id", ""))) if world_doc.get("assets") is Dictionary else null
		if INTERIOR_CLASSES.has(str(obj.get("class", ""))) or (asset_rec is Dictionary and str((asset_rec as Dictionary).get("kind", "")) == "interior"):
			stats["interiors_excluded"] = int(stats.get("interiors_excluded", 0)) + 1
			continue
		# A TSStatic collides only with its DTS Collision-* meshes, never its visual bounds.
		if not legacy_visual_boxes and str(obj["collision_profile"]) in ["source", "unknown", "blocked"]:
			stats["dts_profiles_excluded"] = int(stats["dts_profiles_excluded"]) + 1
			continue
		if not (obj.get("bounds") is Dictionary) or not (obj.get("transform") is Dictionary):
			continue
		var bounds: Dictionary = obj["bounds"]
		var tr: Dictionary = obj["transform"]
		if str(bounds.get("space", "")) != "asset_local":
			continue
		if not _finite_array3(bounds.get("godot_min")) or not _finite_array3(bounds.get("godot_max")) or not _finite_array3(tr.get("position")):
			continue
		var scale: Vector3 = _array_to_vec3(tr["scale"]) if _finite_array3(tr.get("scale")) else Vector3.ONE
		if absf(scale.x) < 1e-6 or absf(scale.y) < 1e-6 or absf(scale.z) < 1e-6:
			stats["skipped_degenerate_scale"] = int(stats["skipped_degenerate_scale"]) + 1
			continue
		var basis: Basis = Basis.IDENTITY
		var rotation: Variant = tr.get("rotation")
		if rotation is Array and (rotation as Array).size() == 4 and _finite_number(rotation[0]) and _finite_number(rotation[1]) and _finite_number(rotation[2]) and _finite_number(rotation[3]):
			var axis: Vector3 = Vector3(float(rotation[0]), float(rotation[1]), float(rotation[2]))
			var angle: float = float(rotation[3])
			if axis.length() > 1e-6:
				basis = Basis(axis.normalized(), angle)
				if absf(angle) > 1e-6:
					stats["rotated"] = int(stats["rotated"]) + 1
			elif absf(angle) > 1e-6:
				stats["zero_axis_identity"] = int(stats["zero_axis_identity"]) + 1
		var xform: Transform3D = Transform3D(basis * Basis.from_scale(scale), _array_to_vec3(tr["position"]))
		var gmin: Vector3 = _array_to_vec3(bounds["godot_min"])
		var gmax: Vector3 = _array_to_vec3(bounds["godot_max"])
		var lmin: Vector3 = Vector3(minf(gmin.x, gmax.x), minf(gmin.y, gmax.y), minf(gmin.z, gmax.z))
		var lmax: Vector3 = Vector3(maxf(gmin.x, gmax.x), maxf(gmin.y, gmax.y), maxf(gmin.z, gmax.z))
		# Transform all eight local corners; their world AABB is the coarse
		# pre-check, and the inverse transform gives the exact oriented test.
		var wmin: Vector3 = Vector3(INF, INF, INF)
		var wmax: Vector3 = Vector3(-INF, -INF, -INF)
		for corner_index: int in range(8):
			var corner: Vector3 = Vector3(lmax.x if corner_index & 1 else lmin.x, lmax.y if corner_index & 2 else lmin.y, lmax.z if corner_index & 4 else lmin.z)
			var world_corner: Vector3 = xform * corner
			wmin = wmin.min(world_corner)
			wmax = wmax.max(world_corner)
		out.append({"object_id": str(obj.get("object_id", "")), "inverse": xform.affine_inverse(), "local_min": lmin, "local_max": lmax, "world_min": wmin, "world_max": wmax})
	stats["blocking"] = out.size()
	# Uniform XZ grid over each box's world AABB (DTS boxes are point-tested).
	grid = {}
	for index: int in range(out.size()):
		var wmin: Vector3 = out[index]["world_min"]
		var wmax: Vector3 = out[index]["world_max"]
		for cx: int in range(floori(wmin.x / STATIC_GRID_CELL), floori(wmax.x / STATIC_GRID_CELL) + 1):
			for cz: int in range(floori(wmin.z / STATIC_GRID_CELL), floori(wmax.z / STATIC_GRID_CELL) + 1):
				var key: Vector2i = Vector2i(cx, cz)
				if not grid.has(key):
					grid[key] = []
				(grid[key] as Array).append(index)
	var packed: Dictionary = {}
	for key: Vector2i in grid:
		packed[key] = PackedInt32Array(grid[key])
	grid = packed
	stats["grid_cells"] = packed.size()
	return out

func collision_at(point: Vector3) -> String:
	var eps: Vector3 = Vector3(COLLISION_EPSILON, COLLISION_EPSILON, COLLISION_EPSILON)
	var cell: PackedInt32Array = grid.get(Vector2i(floori(point.x / STATIC_GRID_CELL), floori(point.z / STATIC_GRID_CELL)), PackedInt32Array())
	for index: int in cell:
		var collider: Dictionary = colliders[index]
		var wmin: Vector3 = collider["world_min"]
		var wmax: Vector3 = collider["world_max"]
		if point.x < wmin.x - eps.x or point.y < wmin.y - eps.y or point.z < wmin.z - eps.z or point.x > wmax.x + eps.x or point.y > wmax.y + eps.y or point.z > wmax.z + eps.z:
			continue
		var local: Vector3 = (collider["inverse"] as Transform3D) * point
		var lmin: Vector3 = collider["local_min"]
		var lmax: Vector3 = collider["local_max"]
		if local.x >= lmin.x - eps.x and local.x <= lmax.x + eps.x and local.y >= lmin.y - eps.y and local.y <= lmax.y + eps.y and local.z >= lmin.z - eps.z and local.z <= lmax.z + eps.z:
			return str(collider["object_id"])
	return ""

func _finite_number(value: Variant) -> bool:
	return (value is int or value is float) and is_finite(float(value))

func _finite_array3(raw: Variant) -> bool:
	if not (raw is Array) or (raw as Array).size() != 3:
		return false
	for item: Variant in raw:
		if not _finite_number(item):
			return false
	return true

func _array_to_vec3(raw: Array) -> Vector3:
	return Vector3(float(raw[0]), float(raw[1]), float(raw[2]))
