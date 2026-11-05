extends RefCounted
## Test-only extraction of authority_provider.gd::_load_interiors construction
## loop (source SHA-256: d7fb6c4d1778fef1e3c7503dcf3b692f978010b95d01cd9e423f742181844ba1). Catalog verification and transform parsing
## are removed because this fixture receives already validated instances.

var _physics_rids: Array[RID] = []
var _space: RID

func configure(instances: Array) -> Dictionary:
	var aabb := PackedFloat32Array()
	var owner := PackedInt32Array()
	var object_ids := PackedStringArray()
	var axis_aligned := PackedByteArray()
	var stats: Dictionary = {"instances": 0, "hulls": 0, "non_uniform_scale_flagged": 0, "flagged_object_ids": [], "degenerate_hulls_skipped": 0, "empty_collision_instances": 0, "mesh_instances": 0, "assets": 0}
	var verified_assets: Dictionary = {}
	var asset_shapes: Dictionary = {}
	var body_objects: Dictionary = {}
	_space = PhysicsServer3D.space_create()
	_physics_rids.append(_space)
	PhysicsServer3D.space_set_active(_space, true)
	for entry: Variant in instances:
		var obj: Dictionary = entry
		var asset_id: String = str(obj.get("asset_id", ""))
		if not verified_assets.has(asset_id):
			verified_assets[asset_id] = obj["hulls"]
			stats["assets"] = int(stats["assets"]) + 1
		var local_hulls: Array = verified_assets[asset_id]
		if local_hulls.is_empty():
			stats["empty_collision_instances"] = int(stats["empty_collision_instances"]) + 1
			continue
		var xform: Transform3D = obj["transform"]
		if not asset_shapes.has(asset_id):
			var shapes: Array[RID] = []
			for hull: Dictionary in local_hulls:
				var shape: RID = PhysicsServer3D.convex_polygon_shape_create()
				PhysicsServer3D.shape_set_data(shape, hull["points"])
				_physics_rids.append(shape)
				shapes.append(shape)
			asset_shapes[asset_id] = shapes
		var body: RID = PhysicsServer3D.body_create()
		PhysicsServer3D.body_set_mode(body, PhysicsServer3D.BODY_MODE_STATIC)
		for shape: RID in asset_shapes[asset_id]:
			PhysicsServer3D.body_add_shape(body, shape)
		PhysicsServer3D.body_set_state(body, PhysicsServer3D.BODY_STATE_TRANSFORM, xform)
		PhysicsServer3D.body_set_space(body, _space)
		_physics_rids.append(body)
		body_objects[body] = str(obj.get("object_id", ""))
		var object_transform: Dictionary = obj["catalog_transform"]
		var scale: Vector3 = object_transform["scale"]
		var object_index: int = object_ids.size()
		object_ids.append(str(obj.get("object_id", "")))
		var rotation: Array = object_transform["rotation"]
		axis_aligned.append(1 if absf(float(rotation[3])) < 1e-9 else 0)
		stats["instances"] = int(stats["instances"]) + 1
		if not (is_equal_approx(scale.x, scale.y) and is_equal_approx(scale.x, scale.z)):
			stats["non_uniform_scale_flagged"] = int(stats["non_uniform_scale_flagged"]) + 1
			(stats["flagged_object_ids"] as Array).append(str(obj.get("object_id", "")))
		for hull: Dictionary in local_hulls:
			var points: PackedVector3Array = hull["points"]
			var wmin := Vector3(INF, INF, INF)
			var wmax := Vector3(-INF, -INF, -INF)
			for point: Vector3 in points:
				var world_point: Vector3 = xform * point
				wmin = wmin.min(world_point)
				wmax = wmax.max(world_point)
			aabb.append_array(PackedFloat32Array([wmin.x, wmin.y, wmin.z, wmax.x, wmax.y, wmax.z]))
			owner.append(object_index)
	stats["hulls"] = owner.size()
	return {"ok": true, "space": _space, "body_objects": body_objects, "aabb": aabb, "owner": owner, "object_ids": object_ids, "axis_aligned": axis_aligned, "stats": stats}

func reset() -> bool:
	for index: int in range(_physics_rids.size() - 1, -1, -1):
		if _physics_rids[index].is_valid():
			PhysicsServer3D.free_rid(_physics_rids[index])
	_physics_rids.clear()
	return true
