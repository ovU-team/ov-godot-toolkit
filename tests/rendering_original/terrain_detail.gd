extends SceneTree
## Renders small ground quads with the source terrain shader (and the pure detail functions) under a perspective camera and prints
## "RESULT <name> r g b". The cases come as JSON from the Python test, so the geometry the expected values are derived from is
## written once. Camera: at the origin looking down -Y, viewport 800 x 200, horizontal field of view 90 degrees (KEEP_WIDTH), so the
## projection's x scale is 1 and a point at (x, -h, z) is drawn at pixel (400 + 400 x / h, 100 + 400 z / h).
## usage: godot --path <project> --script this.gd -- <res:// terrain shader> <cases json>

const SHADER_DIR := "res://addons/ov_toolkit/resources/shaders/"

func flat(value: int) -> ImageTexture:
	var image := Image.create(64, 64, true, Image.FORMAT_RGB8)
	image.fill(Color8(value, value, value))
	image.generate_mipmaps()
	return ImageTexture.create_from_image(image)

## 512 x 512, eight 64-texel column blocks (red 30 + 25 * block) by eight row blocks (green 30 + 25 * block), blue 128 (neutral).
func pattern() -> ImageTexture:
	var image := Image.create(512, 512, false, Image.FORMAT_RGB8)
	for y in 512:
		for x in 512:
			image.set_pixel(x, y, Color8(30 + 25 * (x / 64), 30 + 25 * (y / 64), 128))
	image.generate_mipmaps()
	return ImageTexture.create_from_image(image)

func flat_layer(value: int) -> Image:
	var image := Image.create(4, 4, false, Image.FORMAT_RGBA8)
	image.fill(Color8(value, value, value, 255))
	return image

func map(r: int, g: int, b: int, a: int) -> ImageTexture:
	var image := Image.create(256, 256, false, Image.FORMAT_RGBA8)
	image.fill(Color8(r, g, b, a))
	return ImageTexture.create_from_image(image)

## A 0.4 square quad in the XZ plane around local (cx, cz); vertices 0 and 2 are the diagonal both triangles share.
func quad(cx: float, cz: float) -> ArrayMesh:
	var h := 0.2
	var arrays: Array = []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = PackedVector3Array([Vector3(cx - h, 0, cz - h), Vector3(cx + h, 0, cz - h), Vector3(cx + h, 0, cz + h), Vector3(cx - h, 0, cz + h)])
	arrays[Mesh.ARRAY_NORMAL] = PackedVector3Array([Vector3.UP, Vector3.UP, Vector3.UP, Vector3.UP])
	arrays[Mesh.ARRAY_INDEX] = PackedInt32Array([0, 1, 2, 0, 2, 3, 0, 2, 1, 0, 3, 2])
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	return mesh

func function_shader() -> Shader:
	var shader := Shader.new()
	shader.code = """shader_type spatial;
render_mode unshaded;
#include "%ssource_terrain_detail.gdshaderinc"
uniform int mode;
uniform float dist;
uniform float haze;
uniform vec3 ground;
uniform vec3 detail;
uniform float alpha;
// mode 0 writes D / 50 (a byte has 0.2 units of D to spare); mode 3 writes (alpha in bytes - 95) / 10 to show the rounding
varying flat float range;
void vertex() { range = ov_detail_range(8.0, ov_detail_projection_scale(VIEWPORT_SIZE.x, PROJECTION_MATRIX[0][0])); }
void fragment() {
	if (mode == 0) { ALBEDO = vec3(range / 50.0); }
	else if (mode == 1) { ALBEDO = vec3(ov_detail_alpha(dist, range, haze)); }
	else if (mode == 3) { ALBEDO = vec3((ov_detail_alpha(dist, range, haze) * 255.0 - 95.0) / 10.0); }
	else { ALBEDO = ov_detail_blend(ground, detail, alpha); }
}
""" % SHADER_DIR
	return shader

func _initialize() -> void:
	OS.low_processor_usage_mode = false
	var args := OS.get_cmdline_user_args()
	var shader: Shader = load(args[0])
	var spec: Dictionary = JSON.parse_string(args[1])
	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0, 0, 0)
	var world_env := WorldEnvironment.new()
	world_env.environment = env
	root.add_child(world_env)
	var camera := Camera3D.new()
	camera.keep_aspect = Camera3D.KEEP_WIDTH
	camera.fov = 90.0
	camera.near = 0.05
	camera.far = 500.0
	root.add_child(camera)
	camera.look_at_from_position(Vector3.ZERO, Vector3(0, -1, 0), Vector3(0, 0, -1))
	root.size = Vector2i(800, 200)
	var layers := Texture2DArray.new()
	layers.create_from_images([flat_layer(160)])
	var textures := {"flat64": flat(64), "flat128": flat(128), "pattern": pattern()}
	var cases: Array = spec["cases"]
	var points: Array = []
	for c: Dictionary in cases:
		var m: ShaderMaterial
		var local := Vector2(0, 0)
		if c["kind"] == "fn":
			m = ShaderMaterial.new()
			m.shader = function_shader()
			m.set_shader_parameter("mode", int(c["mode"]))
			m.set_shader_parameter("dist", float(c.get("dist", 0.0)))
			m.set_shader_parameter("haze", float(c.get("haze", 0.0)))
			var g: Array = c.get("ground", [0, 0, 0])
			var d: Array = c.get("detail", [0, 0, 0])
			m.set_shader_parameter("ground", Vector3(g[0], g[1], g[2]))
			m.set_shader_parameter("detail", Vector3(d[0], d[1], d[2]))
			m.set_shader_parameter("alpha", float(c.get("alpha", 0.0)))
		else:
			m = ShaderMaterial.new()
			m.shader = shader
			m.set_shader_parameter("layers", layers)
			m.set_shader_parameter("layer_count", 1)
			m.set_shader_parameter("grid_origin", Vector2.ZERO)
			m.set_shader_parameter("grid_spacing", 8.0)
			m.set_shader_parameter("square_layers", map(0, 255, 255, 255))
			for corner: String in ["corner_00", "corner_10", "corner_01", "corner_11"]:
				m.set_shader_parameter(corner, map(255, 0, 0, 0))
			if c["texture"] != "none":
				m.set_shader_parameter("detail_texture", textures[c["texture"]])
				m.set_shader_parameter("detail_present", true)
			m.set_shader_parameter("detail_enabled", bool(c.get("enabled", true)))
			local = Vector2(c["local"][0], c["local"][1]) if c.has("local") else Vector2(0, 0)
		var p: Array = c["pos"]  # x, h, z: the quad centre is world (x, -h, z)
		var instance := MeshInstance3D.new()
		instance.mesh = quad(local.x, local.y)
		instance.material_override = m
		instance.position = Vector3(p[0] - local.x, -p[1], p[2] - local.y)
		root.add_child(instance)
		points.append(Vector2i(roundi(400.0 + 400.0 * p[0] / p[1]), roundi(100.0 + 400.0 * p[2] / p[1])))
	for i in 60:
		await process_frame
	await create_timer(1.0).timeout
	await process_frame
	var shot := root.get_texture().get_image()
	for i in cases.size():
		var px: Color = shot.get_pixelv(points[i])
		print("RESULT %s %d %d %d" % [cases[i]["name"], roundi(px.r * 255.0), roundi(px.g * 255.0), roundi(px.b * 255.0)])
	quit()
