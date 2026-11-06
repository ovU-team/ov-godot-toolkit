extends SceneTree
## Verify a generated blocker scene against its provenance records in isolation.
## Bodies start inactive: consumer actor layers are assigned only in this fixture.

func _initialize() -> void:
	call_deferred("_verify")

func _verify() -> void:
	var args: PackedStringArray = OS.get_cmdline_user_args()
	if args.size() != 2:
		push_error("Expected blocker scene path and blocker JSON path")
		quit(2)
		return
	var document: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(args[1]))
	var packed: PackedScene = load(args[0]) as PackedScene
	if packed == null:
		quit(2)
		return
	var world: Node3D = packed.instantiate() as Node3D
	root.add_child(world)
	var failures: Array[String] = []
	var rows: Array = document["records"]
	if world.get_child_count() != rows.size():
		failures.append("body_count")
	var max_error: float = 0.0
	for item: Variant in rows:
		var row: Dictionary = item
		var body: StaticBody3D = world.get_node("Blocker_" + str(row["object_id"])) as StaticBody3D
		var collision: CollisionShape3D = body.get_node("Shape") as CollisionShape3D
		var box: BoxShape3D = collision.shape as BoxShape3D
		if body.collision_layer != 0 or body.collision_mask != 0:
			failures.append("default_activation")
		if body.scale != Vector3.ONE or collision.scale != Vector3.ONE:
			failures.append("nonidentity_body_or_shape_scale")
		if body.get_meta("query_actor") != row["query_actor"]:
			failures.append("actor_metadata")
		if int(body.get_meta("source_type_mask")) != int(row["source_type_mask"]):
			failures.append("source_type_mask")
		var actual: Array[Vector3] = []
		for x: float in [-0.5, 0.5]:
			for y: float in [-0.5, 0.5]:
				for z: float in [-0.5, 0.5]:
					actual.append(collision.global_transform * (Vector3(x, y, z) * box.size))
		for corner: Variant in row["world_vertices"]:
			var expected: Vector3 = Vector3(float(corner[0]), float(corner[1]), float(corner[2]))
			var nearest: float = INF
			for candidate: Vector3 in actual:
				nearest = minf(nearest, expected.distance_to(candidate))
			max_error = maxf(max_error, nearest)
			# Godot float32 world coordinates lose precision around 1000 source units.
			if nearest > 0.001:
				failures.append("geometry:" + str(row["object_id"]))
		body.collision_layer = 1 if row["query_actor"] == "player" else 2
	await physics_frame
	await physics_frame
	var rids: Array[RID] = []
	for body_node: Node in world.get_children():
		rids.append((body_node as StaticBody3D).get_rid())
	var ray_checks: int = 0
	for item: Variant in rows:
		var row: Dictionary = item
		var body: StaticBody3D = world.get_node("Blocker_" + str(row["object_id"])) as StaticBody3D
		var collision: CollisionShape3D = body.get_node("Shape") as CollisionShape3D
		var box: BoxShape3D = collision.shape as BoxShape3D
		var center: Vector3 = collision.global_position
		var extent: Vector3 = body.global_basis * Vector3(box.size.x, 0, 0)
		var excluded: Array[RID] = rids.duplicate()
		excluded.erase(body.get_rid())
		var actor_mask: int = 1 if row["query_actor"] == "player" else 2
		var query: PhysicsRayQueryParameters3D = PhysicsRayQueryParameters3D.create(center - extent, center + extent, actor_mask, excluded)
		var hit: Dictionary = world.get_world_3d().direct_space_state.intersect_ray(query)
		if hit.is_empty() or hit.get("rid") != body.get_rid():
			failures.append("actor_ray:" + str(row["object_id"]))
		query.collision_mask = 2 if actor_mask == 1 else 1
		if not world.get_world_3d().direct_space_state.intersect_ray(query).is_empty():
			failures.append("wrong_actor_ray:" + str(row["object_id"]))
		ray_checks += 2
	print(JSON.stringify({"ray_checks": ray_checks, "ok": failures.is_empty(), "bodies": rows.size(), "max_corner_error": max_error, "failures": failures}))
	world.queue_free()
	await process_frame
	quit(0 if failures.is_empty() else 1)
