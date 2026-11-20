extends SceneTree
## Renders one terrain square with the source terrain shader and prints "<tag> r g b" for the centre pixel, first with
## the blend on and then with the debug global ovu_layer_off_terrain_blend set (second argument `plain`).
## usage: godot --path <project declaring the global> --script this.gd -- <shader file>

func flat(value: int) -> Image:
	var image := Image.create(4, 4, false, Image.FORMAT_RGBA8)
	image.fill(Color8(value, value, value, 255))
	return image

func map(r: int, g: int, b: int, a: int) -> ImageTexture:
	var image := Image.create(256, 256, false, Image.FORMAT_RGBA8)
	image.fill(Color8(r, g, b, a))
	return ImageTexture.create_from_image(image)

func _initialize() -> void:
	OS.low_processor_usage_mode = false
	if OS.get_cmdline_user_args().size() > 1 and OS.get_cmdline_user_args()[1] == "plain":
		RenderingServer.global_shader_parameter_set("ovu_layer_off_terrain_blend", true)
	var shader: Shader = load(OS.get_cmdline_user_args()[0])
	var layers := Texture2DArray.new()
	layers.create_from_images([flat(200), flat(250)])
	var material := ShaderMaterial.new()
	material.shader = shader
	material.set_shader_parameter("layers", layers)
	material.set_shader_parameter("layer_count", 2)
	material.set_shader_parameter("grid_origin", Vector2.ZERO)
	# Square (0,0) joins layers 0 and 1, each with corner value 128 (weight 128 << 7 = 16384 of 65536).
	material.set_shader_parameter("square_layers", map(0, 1, 255, 255))
	for corner: String in ["corner_00", "corner_10", "corner_01", "corner_11"]:
		material.set_shader_parameter(corner, map(128, 128, 0, 0))
	var arrays: Array = []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = PackedVector3Array([Vector3(0, 0, 0), Vector3(1.8, 0, 0), Vector3(1.8, 1.8, 0), Vector3(0, 1.8, 0)])
	arrays[Mesh.ARRAY_NORMAL] = PackedVector3Array([Vector3.BACK, Vector3.BACK, Vector3.BACK, Vector3.BACK])
	arrays[Mesh.ARRAY_INDEX] = PackedInt32Array([0, 2, 1, 0, 3, 2])
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	var instance := MeshInstance3D.new()
	instance.mesh = mesh
	instance.material_override = material
	root.add_child(instance)
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(1, 1, 1)
	var world_env := WorldEnvironment.new()
	world_env.environment = env
	root.add_child(world_env)
	# A directional light straight onto the quad (light travels -Z, the quad faces +Z): a lit shader (sun, specular) would add it
	# on top of the ambient light above; the original's terrain is drawn with lighting off, so nothing may change.
	var sun := DirectionalLight3D.new()
	sun.light_energy = 1.0
	root.add_child(sun)
	var camera := Camera3D.new()
	camera.projection = Camera3D.PROJECTION_ORTHOGONAL
	camera.size = 4.0
	root.add_child(camera)
	root.size = Vector2i(200, 200)
	camera.transform = Transform3D(Basis.IDENTITY, Vector3(0.9, 0.9, 5))
	# One state per process (see terrain_lightmap.gd): "BLEND" or "PLAIN" with the global set before the first draw.
	var tag := "BLEND"
	if OS.get_cmdline_user_args().size() > 1 and OS.get_cmdline_user_args()[1] == "plain":
		tag = "PLAIN"
	for i in 60:
		await process_frame
	await create_timer(1.0).timeout
	await process_frame
	var px: Color = root.get_texture().get_image().get_pixel(100, 100)
	print("%s %d %d %d" % [tag, roundi(px.r * 255.0), roundi(px.g * 255.0), roundi(px.b * 255.0)])
	quit()