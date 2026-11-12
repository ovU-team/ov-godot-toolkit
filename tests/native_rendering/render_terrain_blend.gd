extends SceneTree
## Rendered check of the source terrain blend (needs a display and GPU; it cannot run with --headless).
##
## Protects: the terrain shader combines up to four layers as Blender::blend_c does: weight = corner value << 7,
## each colour byte (t * weight) >> 16, layer terms added with byte wrap, the sum doubled with byte wrap, and no
## normalisation, so weights summing above 255 overflow instead of clamping; a single layer is drawn as the texture.
## Truth: Mac 0.7.3 _doSquare2 0x2d1b26 / _doSquare3 0x2d17f1 / _doSquare4 0x2d13c2 (pmulhw, paddb, paddb) and
## Blender::blend_c 0x3662a0, evaluated by hand: texture A = (200, 100, 50), texture B = (200, 200, 200):
##   weights 100 + 100: A -> (39, 19, 9) + B -> (39, 39, 39) = (78, 58, 48), doubled = (156, 116, 96)
##   weights 200 + 200: A -> (78, 39, 19) + B -> (78, 78, 78) = (156, 117, 97), doubled = (312, 234, 194) mod 256 = (56, 234, 194)
## so the overflowing pair is darker in red (56) than the pair that sums to 200 (156): the sum wraps instead of clamping. Run:
##   godot --path <project with the addon> --script res://tests/native_rendering/render_terrain_blend.gd -- <fixture dir>
## The marker line RENDER_TERRAIN_BLEND_OK is printed on success.

var failures: Array[String] = []

func _initialize() -> void:
	_run.call_deferred()

func _expect(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)

func _world(root_path: String, name: String, weight: int, second_weight: int, single: bool) -> Node:
	var world_path := root_path.path_join(name)
	DirAccess.make_dir_recursive_absolute(world_path)
	var canvas := PackedFloat32Array()
	canvas.resize(512 * 512)
	var height_file := FileAccess.open(world_path.path_join("height.rf"), FileAccess.WRITE)
	height_file.store_buffer(canvas.to_byte_array())
	height_file.close()
	var zero := PackedByteArray()
	zero.resize(512 * 512 * 4)
	var control_file := FileAccess.open(world_path.path_join("control.rf"), FileAccess.WRITE)
	control_file.store_buffer(zero)
	control_file.close()
	var size := 4
	var layers := 1 if single else 2
	var alpha := PackedByteArray()
	alpha.resize(size * size * layers)
	for i: int in size * size:
		alpha[i] = weight
		if layers == 2:
			alpha[size * size + i] = second_weight
	var alpha_file := FileAccess.open(world_path.path_join("alpha.bin"), FileAccess.WRITE)
	alpha_file.store_buffer(alpha)
	alpha_file.close()
	var rows: Array[Dictionary] = []
	for index: int in layers:
		var image := Image.create(4, 4, false, Image.FORMAT_RGBA8)
		image.fill(Color8(200, 100, 50) if index == 0 else Color8(200, 200, 200))
		ResourceSaver.save(ImageTexture.create_from_image(image), root_path.path_join("%s_layer_%d.tres" % [name, index]))
		rows.append({"index": index, "name": "layer-%d" % index, "texture": {"resource_path": "%s_layer_%d.tres" % [name, index]}})
	var metadata := {
		"height": {"path": "height.rf"}, "control_map": {"path": "control.rf", "width": 512, "height": 512},
		"origin_adaptation": {"region_size": 256, "source_square_size": 2.0, "source_grid_origin": [0.0, 0.0], "expected_regions": [[0, 0]]},
		"source_dimensions": [size, size], "source_material_settings": {"terrain_layer_uv_scale": 0.03125, "source_values": {"tile": 0}},
		"materials": rows, "alpha_planes": {"path": "alpha.bin"}, "source_height_range": [0.0, 0.0]
	}
	var metadata_path := root_path.path_join(name + ".json")
	var metadata_file := FileAccess.open(metadata_path, FileAccess.WRITE)
	metadata_file.store_string(JSON.stringify(metadata))
	metadata_file.close()
	var terrain: Node = ClassDB.instantiate("OVTerrainRuntime") as Node
	terrain.set("world_id", name)
	terrain.set("terrain_resource_path", metadata_path)
	terrain.set("world_root_path", world_path)
	terrain.set("terrain3d_class_name", "Terrain3DUnavailableFixture")
	return terrain

func _sample(root_path: String, name: String, weight: int, second_weight: int, single: bool) -> Color:
	var viewport := SubViewport.new()
	viewport.size = Vector2i(64, 64)
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	root.add_child(viewport)
	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = Color.BLACK
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color.WHITE
	environment.ambient_light_energy = 1.0
	environment.tonemap_mode = Environment.TONE_MAPPER_LINEAR
	var world_environment := WorldEnvironment.new()
	world_environment.environment = environment
	viewport.add_child(world_environment)
	var terrain := _world(root_path, name, weight, second_weight, single)
	viewport.add_child(terrain)
	var camera := Camera3D.new()
	viewport.add_child(camera)
	camera.projection = Camera3D.PROJECTION_ORTHOGONAL
	camera.size = 2.0
	# Look straight down at the middle of square (1, 1): x = 3, z = -3.
	camera.position = Vector3(3.0, 20.0, -3.0)
	camera.rotation_degrees = Vector3(-90.0, 0.0, 0.0)
	camera.current = true
	for i: int in 4:
		await process_frame
	await RenderingServer.frame_post_draw
	var image := viewport.get_texture().get_image()
	var pixel := image.get_pixel(32, 32)
	viewport.queue_free()
	return pixel

func _run() -> void:
	var root_path: String = OS.get_cmdline_user_args()[0] if OS.get_cmdline_user_args().size() > 0 else ""
	if root_path.is_empty() or not ClassDB.class_exists("OVTerrainRuntime"):
		push_error("pass a fixture directory and run with the addon installed")
		quit(1)
		return
	var sum_200 := await _sample(root_path, "w100", 100, 100, false)
	var wrapped := await _sample(root_path, "w200", 200, 200, false)
	var single := await _sample(root_path, "single", 200, 0, true)
	var to_bytes := func(c: Color) -> Array: return [int(round(c.r * 255.0)), int(round(c.g * 255.0)), int(round(c.b * 255.0))]
	print("RENDER sum200=", to_bytes.call(sum_200), " wrapped=", to_bytes.call(wrapped), " single=", to_bytes.call(single))
	# Ambient-only lighting with a linear tone mapper reproduces the bytes; allow 2 per channel for the lighting path.
	var expect_a := [156, 116, 96]
	var expect_b := [56, 234, 194]
	var expect_c := [200, 100, 50]
	for i: int in 3:
		_expect(absi(int(to_bytes.call(sum_200)[i]) - expect_a[i]) <= 2, "weights 100+100 channel %d: %s, expected %s" % [i, str(to_bytes.call(sum_200)), str(expect_a)])
		_expect(absi(int(to_bytes.call(wrapped)[i]) - expect_b[i]) <= 2, "weights 200+200 channel %d: %s, expected %s (byte wrap)" % [i, str(to_bytes.call(wrapped)), str(expect_b)])
		_expect(absi(int(to_bytes.call(single)[i]) - expect_c[i]) <= 2, "single layer channel %d: %s, expected the texture %s" % [i, str(to_bytes.call(single)), str(expect_c)])
	if failures.is_empty():
		print("RENDER_TERRAIN_BLEND_OK")
		quit(0)
		return
	for failure: String in failures:
		push_error(failure)
	quit(1)
