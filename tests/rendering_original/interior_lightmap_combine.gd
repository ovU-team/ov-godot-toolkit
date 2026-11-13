extends SceneTree
## Renders quads with the interior lightmap shader and prints "name r g b" for the centre pixel.
## usage: godot --path <empty project> --script this.gd -- <shader file>

func solid(w: int, h: int, colors: Array) -> ImageTexture:
	var image := Image.create(w, h, false, Image.FORMAT_RGB8)
	for x in w:
		image.set_pixel(x, 0, Color8(colors[x][0], colors[x][1], colors[x][2]))
	return ImageTexture.create_from_image(image)

func quad(material: ShaderMaterial, uv: Vector2, uv2: Vector2, x: float) -> MeshInstance3D:
	var arrays: Array = []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = PackedVector3Array([Vector3(x, 0, 0), Vector3(x + 1.8, 0, 0), Vector3(x + 1.8, 1.8, 0), Vector3(x, 1.8, 0)])
	arrays[Mesh.ARRAY_NORMAL] = PackedVector3Array([Vector3.BACK, Vector3.BACK, Vector3.BACK, Vector3.BACK])
	arrays[Mesh.ARRAY_TEX_UV] = PackedVector2Array([uv, uv, uv, uv])
	arrays[Mesh.ARRAY_TEX_UV2] = PackedVector2Array([uv2, uv2, uv2, uv2])
	arrays[Mesh.ARRAY_INDEX] = PackedInt32Array([0, 2, 1, 0, 3, 2])  # clockwise seen from +Z, Godot's front face
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	var instance := MeshInstance3D.new()
	instance.mesh = mesh
	instance.material_override = material
	return instance

func _initialize() -> void:
	OS.low_processor_usage_mode = false
	var shader: Shader = load(OS.get_cmdline_user_args()[0])
	var lightmap := solid(2, 1, [[64, 64, 64], [200, 100, 60]])
	var material_texture := solid(2, 1, [[128, 128, 128], [200, 200, 200]])
	# name, uv (material texture), uv2 (lightmap)
	var cases := [
		["half_light_mid_texture", Vector2(0.25, 0.5), Vector2(0.25, 0.5)],
		["clamped_high", Vector2(0.75, 0.5), Vector2(0.75, 0.5)],
		["uv2_selects_lightmap_not_uv", Vector2(0.25, 0.5), Vector2(0.75, 0.5)],
		["uv_selects_texture_not_uv2", Vector2(0.75, 0.5), Vector2(0.25, 0.5)],
	]
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0, 0, 0)
	var world_env := WorldEnvironment.new()
	world_env.environment = env
	root.add_child(world_env)
	for i in cases.size():
		var m := ShaderMaterial.new()
		m.shader = shader
		m.set_shader_parameter("lightmap_texture", lightmap)
		m.set_shader_parameter("material_texture", material_texture)
		root.add_child(quad(m, cases[i][1], cases[i][2], 2.0 * i))
	var camera := Camera3D.new()
	camera.projection = Camera3D.PROJECTION_ORTHOGONAL
	camera.keep_aspect = Camera3D.KEEP_WIDTH
	camera.size = 8.0  # world width seen: x from -0.1 to 7.9 over 800 px
	root.add_child(camera)
	root.size = Vector2i(800, 200)
	camera.transform = Transform3D(Basis.IDENTITY, Vector3(3.9, 0.9, 5))
	for i in 40:
		await process_frame
	for pass_name in ["RESULT", "OFF"]:
		if pass_name == "OFF":
			# UNB-025: the debug layer flips the host project's global bool at runtime, no reload.
			RenderingServer.global_shader_parameter_set("ovu_layer_off_interior_lightmap", true)
			for i in 60:
				await process_frame
			# A global changed at runtime reaches the draw a little later under load: wait real time as well as frames.
			await create_timer(1.0).timeout
			await process_frame
		var image := root.get_texture().get_image()
		for i in cases.size():
			var px: Color = image.get_pixel(int((2.0 * i + 0.9) / 8.0 * 800.0), 100)
			print("%s %s %d %d %d" % [pass_name, cases[i][0], roundi(px.r * 255.0), roundi(px.g * 255.0), roundi(px.b * 255.0)])
	quit()
