extends SceneTree
## Standalone preservation compiler; textures are metadata bindings for step 3.
## No material shader, lighting combination, or full-world conversion is added.

func require(condition: bool, message: String) -> void:
	if not condition:
		push_error("GEO-interior-lightmap: " + message)
		quit(1)
		assert(false, message)

func digest(bytes: PackedByteArray) -> String:
	var context: HashingContext = HashingContext.new()
	require(context.start(HashingContext.HASH_SHA256) == OK, "hash start failed")
	require(context.update(bytes) == OK, "hash update failed")
	return context.finish().hex_encode()

func vector3s(values: Array) -> PackedVector3Array:
	var result: PackedVector3Array = PackedVector3Array()
	for value: Array in values:
		require(value.size() == 3, "malformed Vector3")
		result.append(Vector3(value[0], value[1], value[2]))
	return result

func vector2s(values: Array) -> PackedVector2Array:
	var result: PackedVector2Array = PackedVector2Array()
	for value: Array in values:
		require(value.size() == 2, "malformed Vector2")
		result.append(Vector2(value[0], value[1]))
	return result

func _initialize() -> void:
	var arguments: PackedStringArray = OS.get_cmdline_user_args()
	require(arguments.size() == 1, "usage: -- res://interior-lightmaps.json")
	var ir_path: String = arguments[0]
	var directory: String = ir_path.get_base_dir()
	var parsed: Variant = JSON.parse_string(FileAccess.get_file_as_string(ir_path))
	require(parsed is Dictionary, "invalid JSON")
	var document: Dictionary = parsed
	require(document.get("schema") == "ov.interior-lightmaps/v1", "unsupported IR")
	var geometry: Dictionary = document["geometry"]
	var positions: PackedVector3Array = vector3s(geometry["positions"])
	var normals: PackedVector3Array = vector3s(geometry["normals"])
	var uv: PackedVector2Array = vector2s(geometry["material_uv"])
	var uv2: PackedVector2Array = vector2s(geometry["lightmap_uv"])
	require(positions.size() > 0 and positions.size() == normals.size() and positions.size() == uv.size() and positions.size() == uv2.size(), "array count mismatch")
	var mesh: ArrayMesh = ArrayMesh.new()
	var groups: Array = geometry["groups"]
	require(not groups.is_empty() and not document["instances"].is_empty(), "empty geometry/instance bindings")
	for group: Dictionary in groups:
		require(int(group["page"]) >= 0 and int(group["page"]) < document["base_pages"].size(), "invalid surface page")
		require(int(group["material_slot"]) >= 0 and int(group["material_slot"]) < document["materials"].size(), "invalid material slot")
		var indices: PackedInt32Array = PackedInt32Array(group["indices"])
		require(indices.size() > 0 and indices.size() % 3 == 0 and indices.size() == 3 * group["source_surfaces"].size(), "invalid triangle/source array")
		for index: int in indices:
			require(index >= 0 and index < positions.size(), "index outside vertex array")
		var arrays: Array = []
		arrays.resize(Mesh.ARRAY_MAX)
		arrays[Mesh.ARRAY_VERTEX] = positions
		arrays[Mesh.ARRAY_NORMAL] = normals
		arrays[Mesh.ARRAY_TEX_UV] = uv
		arrays[Mesh.ARRAY_TEX_UV2] = uv2
		arrays[Mesh.ARRAY_INDEX] = indices
		mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	mesh.set_meta("source_mesh_key", document["mesh_key"])
	mesh.set_meta("surface_groups", groups)
	mesh.set_meta("vertex_sources", geometry["vertex_sources"])
	mesh.set_meta("source_surfaces", geometry["source_surfaces"])
	var mesh_path: String = directory.path_join("interior-lightmapped.res")
	require(ResourceSaver.save(mesh, mesh_path) == OK, "mesh save failed")
	var root: Node3D = Node3D.new()
	root.name = "InteriorLightmaps"
	root.set_meta("scope", document["scope"])
	var identities: Dictionary = {}
	for instance: Dictionary in document["instances"]:
		var identity: String = instance["object_id"]
		require(not identities.has(identity) and instance["mesh_key"] == document["mesh_key"], "ambiguous geometry binding")
		identities[identity] = true
		var placed: Node3D = Node3D.new()
		placed.name = "Instance_" + identity
		root.add_child(placed)
		placed.owner = root
		placed.set_meta("mission_object_id", identity)
		placed.set_meta("source_transform", instance["source_transform"])
		placed.set_meta("mission_source_span", instance["source_span"])
		placed.set_meta("cache_chunk", instance["chunk"])
		placed.set_meta("mesh_key", instance["mesh_key"])
		var transform_data: Dictionary = instance["transform"]
		var rotation: Array = transform_data["rotation"]
		var scale_data: Array = transform_data["scale"]
		var position_data: Array = transform_data["position"]
		var basis: Basis = Basis(Vector3(rotation[0], rotation[1], rotation[2]), rotation[3])
		basis = basis.scaled(Vector3(scale_data[0], scale_data[1], scale_data[2]))
		placed.transform = Transform3D(basis, Vector3(position_data[0], position_data[1], position_data[2]))
		var textures: Array[Texture2D] = []
		var page_bindings: Array = instance["pages"]
		require(page_bindings.size() == document["base_pages"].size(), "missing instance pages")
		for page_index: int in range(page_bindings.size()):
			var page: Dictionary = page_bindings[page_index]
			require(int(page["page"]) == page_index, "unordered page binding")
			var image: Image = Image.new()
			require(image.load_png_from_buffer(FileAccess.get_file_as_bytes(directory.path_join(page["file"]))) == OK, "page PNG failed")
			image.convert(Image.FORMAT_RGB8)
			require(image.get_width() == int(page["width"]) and image.get_height() == int(page["height"]), "page dimensions mismatch")
			require(digest(image.get_data()) == page["rgb_sha256"], "page numeric RGB mismatch")
			var texture: ImageTexture = ImageTexture.create_from_image(image)
			texture.set_meta("binding", page)
			var texture_path: String = directory.path_join("lightmap_" + identity + "_" + str(page_index) + ".res")
			require(ResourceSaver.save(texture, texture_path) == OK, "texture save failed")
			textures.append(texture)
		placed.set_meta("lightmap_pages", textures)
		placed.set_meta("lightmap_bindings", page_bindings)
		var visual: MeshInstance3D = MeshInstance3D.new()
		visual.name = "Mesh"
		visual.mesh = mesh
		placed.add_child(visual)
		visual.owner = root
		for surface: int in range(groups.size()):
			var slot: int = groups[surface]["material_slot"]
			var material: Dictionary = document["materials"][slot]
			if material["godot_resource"] != null:
				var resource: Material = load(directory.path_join(material["godot_resource"]))
				require(resource != null, "missing existing DIF material")
				visual.set_surface_override_material(surface, resource)
		var hulls: Array = document["collision"]["hulls"]
		if not hulls.is_empty():
			var collision: StaticBody3D = StaticBody3D.new()
			collision.name = "Collision"
			placed.add_child(collision)
			collision.owner = root
			collision.set_meta("collision_source", "InteriorConvex hulls (hullIndices -> points)")
			for index: int in range(hulls.size()):
				var shape: ConvexPolygonShape3D = ConvexPolygonShape3D.new()
				shape.points = vector3s(hulls[index])
				var child: CollisionShape3D = CollisionShape3D.new()
				child.name = "Hull" + str(index)
				child.shape = shape
				collision.add_child(child)
				child.owner = root
	var packed: PackedScene = PackedScene.new()
	require(packed.pack(root) == OK, "scene pack failed")
	var scene_path: String = directory.path_join("interior-lightmapped.tscn")
	require(ResourceSaver.save(packed, scene_path) == OK, "scene save failed")
	root.free()
	# Verify persisted resources after releasing the writer's node tree.
	var saved: PackedScene = ResourceLoader.load(scene_path, "PackedScene", ResourceLoader.CACHE_MODE_IGNORE_DEEP)
	require(saved != null, "persisted scene reload failed")
	var restored: Node3D = saved.instantiate()
	var previous_mesh: Mesh = null
	var readback: Array = []
	for placed: Node3D in restored.get_children():
		var visual: MeshInstance3D = placed.get_node("Mesh")
		if previous_mesh != null:
			require(previous_mesh == visual.mesh, "shared geometry was duplicated")
		previous_mesh = visual.mesh
		for surface: int in range(groups.size()):
			var arrays: Array = visual.mesh.surface_get_arrays(surface)
			require(arrays[Mesh.ARRAY_TEX_UV] == uv and arrays[Mesh.ARRAY_TEX_UV2] == uv2, "persisted UV/UV2 mismatch")
			require(arrays[Mesh.ARRAY_VERTEX] == positions, "persisted position mismatch")
			require(arrays[Mesh.ARRAY_INDEX] == PackedInt32Array(groups[surface]["indices"]), "persisted triangle mismatch")
		var textures: Array = placed.get_meta("lightmap_pages")
		var bindings: Array = placed.get_meta("lightmap_bindings")
		var hashes: Array = []
		for index: int in range(textures.size()):
			var image: Image = textures[index].get_image()
			image.convert(Image.FORMAT_RGB8)
			var actual_hash: String = digest(image.get_data())
			require(actual_hash == bindings[index]["rgb_sha256"], "persisted lightmap RGB mismatch")
			hashes.append(actual_hash)
		readback.append({"object_id": placed.get_meta("mission_object_id"), "page_rgb_sha256": hashes, "hulls": placed.get_node("Collision").get_child_count()})
	restored.free()
	var report: Dictionary = {"ok": true, "scene": scene_path, "surfaces": groups.size(), "source_vertices": positions.size(), "stored_vertices": positions.size() * groups.size(), "instances": readback}
	var receipt: FileAccess = FileAccess.open(directory.path_join("godot-readback.json"), FileAccess.WRITE)
	receipt.store_string(JSON.stringify(report, "\t") + "\n")
	receipt.close()
	print(JSON.stringify(report))
	quit(0)
