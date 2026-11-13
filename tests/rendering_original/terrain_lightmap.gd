extends SceneTree
## Renders tiny ground quads with the source terrain shader at chosen positions (in squares from the block corner) and prints
## "RESULT <name> r g b" for each. Cases differ in the page, in whether the page is attached, and in the debug layer.
## usage: godot --path <project declaring the globals> --script this.gd -- <res:// shader> [layer_off]

const BACKGROUND_C := 16

func flat(value: int) -> Image:
	var image := Image.create(4, 4, false, Image.FORMAT_RGBA8)
	image.fill(Color8(value, value, value, 255))
	return image

func map(r: int, g: int, b: int, a: int) -> ImageTexture:
	var image := Image.create(256, 256, false, Image.FORMAT_RGBA8)
	image.fill(Color8(r, g, b, a))
	return ImageTexture.create_from_image(image)

## The 8-bit byte the converter writes for a 5-bit channel value c (terrain_lightmap.expand5).
func expand5(c: int) -> int:
	return (c * 255 + 15) / 31

## A 512 x 512 page of BACKGROUND_C with 3 x 3 texel blocks of one value around the given centres, so a quad inside a block
## sees one value whatever the filter does. blocks: [[texel_x, texel_y, c], ...]
func page(blocks: Array) -> ImageTexture:
	var image := Image.create(512, 512, false, Image.FORMAT_RGB8)
	var bg := expand5(BACKGROUND_C)
	image.fill(Color8(bg, bg, bg))
	for block: Array in blocks:
		var v := expand5(block[2])
		for dx in range(-1, 2):
			for dy in range(-1, 2):
				image.set_pixel(block[0] + dx, block[1] + dy, Color8(v, v, v))
	return ImageTexture.create_from_image(image)

func quad(centre: Vector2) -> ArrayMesh:
	# Local x = square x, local z = -square y (grid_origin 0, grid_spacing 1), a 0.4 square quad, both windings.
	var h := 0.2
	var arrays: Array = []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = PackedVector3Array([Vector3(centre.x - h, 0, -centre.y - h), Vector3(centre.x + h, 0, -centre.y - h), Vector3(centre.x + h, 0, -centre.y + h), Vector3(centre.x - h, 0, -centre.y + h)])
	arrays[Mesh.ARRAY_NORMAL] = PackedVector3Array([Vector3.UP, Vector3.UP, Vector3.UP, Vector3.UP])
	arrays[Mesh.ARRAY_INDEX] = PackedInt32Array([0, 1, 2, 0, 2, 3, 0, 2, 1, 0, 3, 2])
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return mesh

func _initialize() -> void:
	OS.low_processor_usage_mode = false
	# One state per process: "on" or "layer_off". A global flipped after the first draw was intermittently never seen by the
	# materials (measured, also with the unmodified shader), so the off state sets the global before anything is drawn.
	var state := "ON"
	if OS.get_cmdline_user_args().size() > 1 and OS.get_cmdline_user_args()[1] == "layer_off":
		state = "LAYER_OFF"
		RenderingServer.global_shader_parameter_set("ovu_layer_off_terrain_lightmap", true)
	var shader: Shader = load(OS.get_cmdline_user_args()[0])
	var layers := Texture2DArray.new()
	layers.create_from_images([flat(160)])
	# Texel (6, 11) holds c 24, texel (11, 6) holds c 8, texel (401, 20) holds c 31; every other texel BACKGROUND_C.
	var lightmap := page([[6, 11, 24], [11, 6, 8], [401, 20, 31]])
	# name, position in squares, page attached
	var cases := [
		["x_then_y", Vector2(3.25, 5.75), true],
		["swapped_xy", Vector2(5.75, 3.25), true],
		["far_corner", Vector2(200.75, 10.25), true],
		["repeats_each_block", Vector2(259.25, 5.75 + 256.0), true],
		["background", Vector2(100.5, 100.5), true],
		["no_page", Vector2(3.25, 5.75), false],
	]
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0, 0, 0)
	var world_env := WorldEnvironment.new()
	world_env.environment = env
	root.add_child(world_env)
	var camera := Camera3D.new()
	camera.projection = Camera3D.PROJECTION_ORTHOGONAL
	camera.size = 4.0
	root.add_child(camera)
	camera.look_at_from_position(Vector3(0, 5, 0), Vector3.ZERO, Vector3(0, 0, -1))
	root.size = Vector2i(800, 200)
	var materials: Array[ShaderMaterial] = []
	for i in cases.size():
		var m := ShaderMaterial.new()
		m.shader = shader
		m.set_shader_parameter("layers", layers)
		m.set_shader_parameter("layer_count", 1)
		m.set_shader_parameter("grid_origin", Vector2.ZERO)
		m.set_shader_parameter("grid_spacing", 1.0)
		m.set_shader_parameter("square_layers", map(0, 255, 255, 255))
		for corner: String in ["corner_00", "corner_10", "corner_01", "corner_11"]:
			m.set_shader_parameter(corner, map(255, 0, 0, 0))
		if cases[i][2]:
			m.set_shader_parameter("lightmap_page", lightmap)
			m.set_shader_parameter("lightmap_present", true)
		var instance := MeshInstance3D.new()
		instance.mesh = quad(cases[i][1])
		instance.material_override = m
		instance.position = Vector3((i - 3) - cases[i][1].x, 0, cases[i][1].y)
		root.add_child(instance)
		materials.append(m)
	for i in 60:
		await process_frame
	await create_timer(1.0).timeout
	await process_frame
	var shot := root.get_texture().get_image()
	for i in cases.size():
		var px: Color = shot.get_pixel(400 + (i - 3) * 50, 100)
		print("RESULT %s %s %d %d %d" % [state, cases[i][0], roundi(px.r * 255.0), roundi(px.g * 255.0), roundi(px.b * 255.0)])
	quit()
