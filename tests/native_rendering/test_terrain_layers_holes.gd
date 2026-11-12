extends SceneTree
## Terrain runtime: up to 13 layers, empty squares in mesh and collision, and the wrapped last square.
##
## Protects: the source surface keeps every layer map of a world (11 and 12 here), skips empty squares in both
## the render mesh and the collision faces, and builds all 256x256 squares including the one that joins sample 255
## to sample 0.
## Truth: Win 2015 TER reader 0x6055c6-0x60574a (13 layer slots), Mac 0.7.3 unpackEmptySquares 0x2274e0
## (low 16 bits = x + (y << 8), high 16 bits = run length, walked linearly), buildGridMap / getHeight 0x227edb
## (empty squares have no height), and the original's `& 0xff` wrap for square 255 (UNB-058 research).
## Run through tools/native/run_fixture.py so OV_NATIVE_FIXTURE_ROOT is an isolated directory.

var failures: Array[String] = []

func _initialize() -> void:
	_run.call_deferred()

func _expect(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)

func _run() -> void:
	if not ClassDB.class_exists("OVTerrainRuntime"):
		push_error("OVTerrainRuntime must be registered")
		quit(1)
		return
	var root_path: String = OS.get_environment("OV_NATIVE_FIXTURE_ROOT")
	if root_path.is_empty() or not root_path.is_absolute_path():
		push_error("run through tools/native/run_fixture.py with an isolated fixture directory")
		quit(1)
		return
	for layers: int in [11, 12, 13]:
		_test_layers(root_path, layers)
	_test_holes_and_last_square(root_path)
	_test_blend_textures()
	if failures.is_empty():
		print("NATIVE_TERRAIN_LAYERS_HOLES_OK layers_11_12_13, holes, wrapped_square, four_layer_cap")
		quit(0)
		return
	for failure: String in failures:
		push_error(failure)
	quit(1)

# Source frame: size x size samples, 512x512 canvas with the footprint at column 128, row 384 - y.
func _write_world(root_path: String, name: String, size: int, heights: Array, layers: int, empty_runs: Array) -> Dictionary:
	var world_path := root_path.path_join(name)
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(world_path))
	var canvas := PackedFloat32Array()
	canvas.resize(512 * 512)
	for y: int in size:
		for x: int in size:
			canvas[(384 - y) * 512 + 128 + x] = heights[y * size + x]
	var height_file := FileAccess.open(world_path.path_join("height.rf"), FileAccess.WRITE)
	height_file.store_buffer(canvas.to_byte_array())
	height_file.close()
	var zero := PackedByteArray()
	zero.resize(512 * 512 * 4)
	var control_file := FileAccess.open(world_path.path_join("control.rf"), FileAccess.WRITE)
	control_file.store_buffer(zero)
	control_file.close()
	var alpha := PackedByteArray()
	alpha.resize(size * size * layers)
	for layer: int in layers:
		for i: int in size * size:
			alpha[layer * size * size + i] = 0 if layer != 0 else 255
	# Layer `layers - 1` wins at texel 0 so a dropped last layer is visible in the packed maps.
	alpha[0] = 0
	alpha[(layers - 1) * size * size] = 255
	var alpha_file := FileAccess.open(world_path.path_join("alpha.bin"), FileAccess.WRITE)
	alpha_file.store_buffer(alpha)
	alpha_file.close()
	var rows: Array[Dictionary] = []
	for index: int in layers:
		var image := Image.create(2, 2, false, Image.FORMAT_RGBA8)
		image.fill(Color(float(index) / 13.0, 0.4, 0.6, 1.0))
		var texture := ImageTexture.create_from_image(image)
		ResourceSaver.save(texture, root_path.path_join("%s_layer_%d.tres" % [name, index]))
		rows.append({"index": index, "name": "layer-%d" % index, "texture": {"resource_path": "%s_layer_%d.tres" % [name, index]}})
	var runs: Array[Dictionary] = []
	for run: Array in empty_runs:
		runs.append({"start_offset": int(run[0]) + (int(run[1]) << 8), "count": int(run[2])})
	var metadata := {
		"height": {"path": "height.rf"},
		"control_map": {"path": "control.rf", "width": 512, "height": 512},
		"origin_adaptation": {"region_size": 256, "source_square_size": 2.0, "source_grid_origin": [0.0, 0.0], "expected_regions": [[0, 0]]},
		"source_dimensions": [size, size],
		"source_material_settings": {"terrain_layer_uv_scale": 0.03125},
		"materials": rows,
		"alpha_planes": {"path": "alpha.bin"},
		"source_empty_squares": {"decoded_runs": runs},
		"source_height_range": [0.0, 0.0]
	}
	var metadata_path := root_path.path_join(name + ".json")
	var metadata_file := FileAccess.open(metadata_path, FileAccess.WRITE)
	metadata_file.store_string(JSON.stringify(metadata))
	metadata_file.close()
	return {"world_path": world_path, "metadata_path": metadata_path}

func _load(root_path: String, name: String, world: Dictionary) -> Node:
	var terrain: Node = ClassDB.instantiate("OVTerrainRuntime") as Node
	terrain.set("world_id", name)
	terrain.set("terrain_resource_path", world["metadata_path"])
	terrain.set("world_root_path", world["world_path"])
	terrain.set("terrain3d_class_name", "Terrain3DUnavailableFixture")
	root.add_child(terrain)
	return terrain

func _test_layers(root_path: String, layers: int) -> void:
	var name := "layers_%d" % layers
	var heights: Array = []
	for i: int in 16:
		heights.append(0.0)
	var world := _write_world(root_path, name, 4, heights, layers, [])
	var terrain := _load(root_path, name, world)
	var report: Dictionary = terrain.get_load_report()
	_expect(report.get("status", "") == "loaded", "%d layers did not load: %s" % [layers, str(report)])
	var surface: Dictionary = report.get("source_surface", {})
	_expect(surface.get("alpha_planes", "") == "loaded", "%d layer maps were not packed" % layers)
	_expect(surface.get("layer_count", -1) == layers, "%d layers reported as %s" % [layers, str(surface.get("layer_count"))])
	var material: ShaderMaterial = terrain.get_source_surface().material_override as ShaderMaterial
	_expect(material != null and material.get_shader_parameter("layer_count") == layers, "%d layers: shader layer_count mismatch" % layers)
	var array: Texture2DArray = material.get_shader_parameter("layers") as Texture2DArray
	_expect(array != null and array.get_layers() == layers, "%d layers: texture array holds %d" % [layers, array.get_layers() if array != null else -1])
	# Square (0,0): layer 0 joins through its other corners, the last layer through corner (0,0); layers between are zero.
	var ids: Image = (material.get_shader_parameter("square_layers") as Texture2D).get_image()
	var first: Color = ids.get_pixel(0, 0)
	_expect(int(round(first.r * 255.0)) == 0 and int(round(first.g * 255.0)) == layers - 1, "%d layers: square ids hold %s, expected layers 0 and %d" % [layers, str(first * 255.0), layers - 1])
	_expect(int(round(first.b * 255.0)) == 255 and int(round(first.a * 255.0)) == 255, "%d layers: unused id slots must read 255" % layers)
	terrain.queue_free()

func _test_holes_and_last_square(root_path: String) -> void:
	# 4x4 samples, 2 m squares, origin (0, 0): 16 squares. Column 0 stands at 10 m, the rest at 0 m.
	var heights: Array = []
	for y: int in 4:
		for x: int in 4:
			heights.append(10.0 if x == 0 else 0.0)
	var world := _write_world(root_path, "holes", 4, heights, 8, [[1, 1, 2]])
	var terrain := _load(root_path, "holes", world)
	var report: Dictionary = terrain.get_load_report()
	_expect(report.get("status", "") == "loaded", "holes world did not load: " + str(report))
	# 16 squares, 2 of them empty => 14 squares => 28 triangles in mesh and collision.
	var collision: Dictionary = report.get("collision_adapter", {})
	var surface: Dictionary = report.get("source_surface", {})
	_expect(collision.get("triangle_count", -1) == 28, "collision triangles %s, expected 28" % str(collision.get("triangle_count")))
	_expect(surface.get("triangle_count", -1) == 28, "mesh triangles %s, expected 28" % str(surface.get("triangle_count")))
	_expect(collision.get("empty_squares", -1) == 2, "empty square count mismatch")
	# Empty squares (1,1) and (2,1): centres x = 3 and 5, z = -3. Neighbours (0,1) and (3,1) stay solid.
	_expect(is_nan(terrain.get_surface_height(Vector3(3.0, 0.0, -3.0))), "square (1,1) must have no floor")
	_expect(is_nan(terrain.get_surface_height(Vector3(5.0, 0.0, -3.0))), "square (2,1) must have no floor")
	_expect(not is_nan(terrain.get_surface_height(Vector3(1.0, 0.0, -3.0))), "square (0,1) lost its floor")
	_expect(not is_nan(terrain.get_surface_height(Vector3(7.0, 0.0, -3.0))), "square (3,1) lost its floor")
	# Collision faces must not cover the hole either: every face centre lies outside squares (1,1) and (2,1).
	var shape: ConcavePolygonShape3D = terrain.get_collision_adapter().get_child(0).shape as ConcavePolygonShape3D
	var faces: PackedVector3Array = shape.get_faces()
	for i: int in range(0, faces.size(), 3):
		var centre := (faces[i] + faces[i + 1] + faces[i + 2]) / 3.0
		var inside_hole: bool = centre.x > 2.0 and centre.x < 6.0 and centre.z < -2.0 and centre.z > -4.0
		_expect(not inside_hole, "a collision face covers the empty squares at %s" % str(centre))
	# Square 3 joins sample 3 (0 m) to the wrapped sample 0 (10 m): 6.0 to 8.0 m in x.
	var edge: float = terrain.get_surface_height(Vector3(7.9, 0.0, -1.0))
	_expect(not is_nan(edge) and edge > 7.0, "last square missing or not wrapped to sample 0: %s" % str(edge))
	var far_corner: float = terrain.get_surface_height(Vector3(7.9, 0.0, -7.9))
	_expect(not is_nan(far_corner), "square (3,3) missing")
	terrain.queue_free()

func _test_blend_textures() -> void:
	# Protects: a square keeps at most its first four joined layers, in ascending order, and its corners wrap at the block edge.
	# Truth: Blender::blend_c cmp ebx, 4 at Mac 0.7.3 0x36657b; TerrainFile::buildGridMap 0x22b8c0-0x22b914 (corners (x,y) (x+1,y) (x,y+1) (x+1,y+1), indices & 0xff).
	var native: RefCounted = ClassDB.instantiate("OVTerrainMesh")
	var size := 4
	var bytes := PackedByteArray()
	bytes.resize(size * size * 6)
	for layer: int in 6:
		for i: int in size * size:
			bytes[layer * size * size + i] = 255 if layer != 5 else 0
	bytes[5 * size * size + 3] = 77  # layer 5 only at (x=3, y=0)
	var textures: Array = native.blend_textures(bytes, size, size)
	_expect(textures.size() == 5, "blend_textures must return ids and four corner textures")
	if textures.size() != 5:
		return
	var ids: Image = (textures[0] as Texture2D).get_image()
	var square: Color = ids.get_pixel(1, 1)
	_expect([square.r, square.g, square.b, square.a].map(func(v: float) -> int: return int(round(v * 255.0))) == [0, 1, 2, 3], "five layers joined square (1,1): only layers 0 to 3 may be kept, got %s" % str(square * 255.0))
	# Layer 5 lives at one corner: it joins squares (3,0) via corner (x,y), (2,0) via (x+1,y), (3,3) via (x,y+1) wrapped and (2,3) via (x+1,y+1) wrapped.
	# With layers 0 to 4 joined everywhere the cap still drops it, so use a world with only layer 5 to see the wrap.
	var only := PackedByteArray()
	only.resize(size * size)
	only[3] = 77
	var wrapped: Array = native.blend_textures(only, size, size)
	var joined: Array[Vector2i] = []
	for y: int in size:
		for x: int in size:
			if int(round((wrapped[0] as Texture2D).get_image().get_pixel(x, y).r * 255.0)) == 0:
				joined.append(Vector2i(x, y))
	_expect(joined == [Vector2i(2, 0), Vector2i(3, 0), Vector2i(2, 3), Vector2i(3, 3)], "wrapped corner join mismatch: %s" % str(joined))
