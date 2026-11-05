extends SceneTree
## Plays one scripted movement scenario with OVMotionDebugView and saves PNGs.
##
## Run windowed (rendering is required), normally through
## tools/native/capture_motion_debug.py:
##   godot --path <project> --script res://tests/motion_debug/capture_motion.gd -- \
##     --scenario <name> --out <dir> [--ticks 5,20] [--frames] [--formulas] [--ui-scale 1] [--size WxH] [--reserved-top 0]
## --ui-scale fixes the view's text scale (never the display's) and renders at
## that multiple of 1280x720, standing in for a HiDPI screen; --formulas turns
## the formula panel on. --size sets the image size instead (the view then shrinks
## its scale to fit); --reserved-top keeps that many pixels at the top free of 2D panels. One simulation tick is advanced per captured image, independent of wall time.
## Images render in a fixed SubViewport (1280x720 times --ui-scale), so window
## size and display scaling do not change them. <dir>/<scenario>/tick_NNN.png holds the chosen
## ticks, <dir>/<scenario>/frames/frame_NNN.png every tick when --frames is
## given, and <dir>/<scenario>/manifest.json each image's item states.

const Scenarios = preload("res://tests/motion_debug/motion_scenarios.gd")
const DebugView = preload("res://addons/ov_toolkit/resources/motion/motion_debug_view.gd")
const BASE_SIZE: Vector2i = Vector2i(1280, 720)

var viewport: SubViewport
var camera: Camera3D
var view: Node3D
var runner: RefCounted
var ui_scale: float = 1.0
var size: Vector2i = BASE_SIZE

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var options: Dictionary = _options()
	var scenario: String = options.get("scenario", "")
	if scenario not in Scenarios.NAMES or not options.has("out"):
		push_error("usage: --scenario <%s> --out <dir> [--ticks a,b] [--frames] [--formulas] [--ui-scale n]" % ", ".join(Scenarios.NAMES))
		quit(2)
		return
	var directory: String = String(options["out"]).path_join(scenario)
	DirAccess.make_dir_recursive_absolute(directory.path_join("frames") if options.has("frames") else directory)
	ui_scale = float(options.get("ui-scale", "1"))
	size = Vector2i(Vector2(BASE_SIZE) * ui_scale)
	if options.has("size"):
		var parts: PackedStringArray = String(options["size"]).split("x")
		size = Vector2i(int(parts[0]), int(parts[1]))
	_build_scene(options.has("formulas"), float(options.get("reserved-top", "0")))
	runner = Scenarios.new(scenario, viewport.get_node("World"), true)
	var chosen: Array[int] = []
	for part: String in String(options.get("ticks", "")).split(",", false):
		chosen.append(int(part))
	var manifest: Dictionary = {"scenario": scenario, "size": [size.x, size.y], "ui_scale": ui_scale, "reserved_top": float(options.get("reserved-top", "0")), "effective_scale": 0.0, "formulas": options.has("formulas"), "images": {}}
	for index: int in runner.length():
		var frame: Dictionary = runner.step()
		if frame.is_empty():
			quit(1)
			return
		var focus: Vector3 = frame["positions"]["local"]
		camera.look_at_from_position(focus + Vector3(2.2, 2.3, 3.4), focus + Vector3(0.2, 0.75, -0.4), Vector3.UP)
		view.show_frame(frame)  # after the camera, which label stacking reads
		# Draw synchronously: a background or occluded window may stop scheduling frames.
		await process_frame
		RenderingServer.force_draw(false)
		RenderingServer.force_draw(false)
		var tick: int = frame["tick"]
		var image: Image = viewport.get_texture().get_image()
		var names: Array[String] = []
		if options.has("frames"):
			names.append("frames/frame_%03d.png" % tick)
		if tick in chosen:
			names.append("tick_%03d.png" % tick)
		for name: String in names:
			image.save_png(directory.path_join(name))
			var entry: Dictionary = {"tick": tick, "items": view.item_states()}
			if options.has("formulas"):
				entry["formulas"] = view.formula_rows().map(func(row: Dictionary) -> Dictionary: return {"id": row["id"], "lines": row["lines"]})
			manifest["images"][name] = entry
	manifest["effective_scale"] = view.effective_scale()
	var file: FileAccess = FileAccess.open(directory.path_join("manifest.json"), FileAccess.WRITE)
	file.store_string(JSON.stringify(manifest, "  ", true) + "\n")
	file.close()
	print("MOTION_CAPTURE_OK ", scenario)
	quit(0)

func _options() -> Dictionary:
	var options: Dictionary = {}
	var args: PackedStringArray = OS.get_cmdline_user_args()
	var index: int = 0
	while index < args.size():
		var name: String = args[index].trim_prefix("--")
		if name == "frames" or name == "formulas":
			options[name] = true
		elif index + 1 < args.size():
			options[name] = args[index + 1]
			index += 1
		index += 1
	return options

func _build_scene(formulas: bool, reserved_top: float) -> void:
	viewport = SubViewport.new()
	viewport.size = size
	viewport.msaa_3d = Viewport.MSAA_DISABLED
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	root.add_child(viewport)
	var world: Node3D = Node3D.new()
	world.name = "World"
	viewport.add_child(world)
	var environment: WorldEnvironment = WorldEnvironment.new()
	environment.environment = Environment.new()
	environment.environment.background_mode = Environment.BG_COLOR
	environment.environment.background_color = Color(0.13, 0.14, 0.17)
	environment.environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.environment.ambient_light_color = Color(0.8, 0.8, 0.8)
	world.add_child(environment)
	camera = Camera3D.new()
	camera.fov = 50.0
	world.add_child(camera)
	camera.current = true
	world.add_child(_static_geometry())
	view = DebugView.new()
	view.ui_scale = ui_scale
	view.show_formulas = formulas
	view.reserved_top = reserved_top
	world.add_child(view)

## Floor grid and the scenario wall, drawn as plain geometry behind the overlay.
func _static_geometry() -> MeshInstance3D:
	var mesh: ImmediateMesh = ImmediateMesh.new()
	mesh.surface_begin(Mesh.PRIMITIVE_LINES)
	for line: int in range(-40, 41):
		var color: Color = Color(0.32, 0.34, 0.38) if line % 5 else Color(0.45, 0.47, 0.52)
		for points: Array in [[Vector3(line, 0, -80), Vector3(line, 0, 40)], [Vector3(-40, 0, line * 2 - 20), Vector3(40, 0, line * 2 - 20)]]:
			mesh.surface_set_color(color)
			mesh.surface_add_vertex(points[0])
			mesh.surface_set_color(color)
			mesh.surface_add_vertex(points[1])
	var low: Vector3 = Scenarios.WALL_MIN
	var high: Vector3 = Scenarios.WALL_MAX
	for index: int in 8:
		for axis: int in 3:
			if index & (1 << axis):
				continue
			var a: Vector3 = Vector3(high.x if index & 1 else low.x, high.y if index & 2 else low.y, high.z if index & 4 else low.z)
			var other: int = index | (1 << axis)
			var b: Vector3 = Vector3(high.x if other & 1 else low.x, high.y if other & 2 else low.y, high.z if other & 4 else low.z)
			mesh.surface_set_color(Color(0.85, 0.85, 0.9))
			mesh.surface_add_vertex(a)
			mesh.surface_set_color(Color(0.85, 0.85, 0.9))
			mesh.surface_add_vertex(b)
	mesh.surface_end()
	var material: StandardMaterial3D = StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	var instance: MeshInstance3D = MeshInstance3D.new()
	instance.mesh = mesh
	instance.material_override = material
	return instance
