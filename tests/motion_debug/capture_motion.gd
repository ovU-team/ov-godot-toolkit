extends SceneTree
## Plays one scripted movement scenario through OVDebugShell and saves PNGs.
##
## Run windowed (rendering is required), normally through
## tools/native/capture_motion_debug.py:
##   godot --path <project> --script res://tests/motion_debug/capture_motion.gd -- \
##     --scenario <name> --out <dir> [--ticks 5,20] [--frames] [--category movement]
##     [--mode full|compact] [--display-scale 1] [--size WxH] [--reserved-top 0]
##     [--formulas] [--expand] [--pin a,b]
## --display-scale (alias --ui-scale) is the fixed physical display scale panel
## text and world labels follow. Without --size the image is 1280x720 times
## that scale, standing in for a HiDPI screen. --formulas shows the formula text
## panel beside Movement; --expand expands the Movement captions; --pin pins
## categories. One simulation tick is advanced per captured image, independent
## of wall time. Images render in a fixed SubViewport, so window size and
## display scaling do not change them. Overview values come from the scenario
## (fps and ping are left unknown); Performance shows live engine values and is
## therefore not reproducible.
## <dir>/<category>-<mode>/<scenario>/tick_NNN.png holds the chosen ticks,
## .../frames/frame_NNN.png every tick with --frames, and .../manifest.json each
## image's item states, panel rectangles and text sizes.

const Scenarios = preload("res://tests/motion_debug/motion_scenarios.gd")
const Shell = preload("res://addons/ov_toolkit/resources/debug/debug_shell.gd")
const Categories = preload("res://addons/ov_toolkit/resources/debug/debug_categories.gd")
const Style = preload("res://addons/ov_toolkit/resources/debug/debug_style.gd")
const Movement = preload("res://addons/ov_toolkit/resources/debug/categories/movement_category.gd")
const BASE_SIZE: Vector2i = Vector2i(1280, 720)
const MOTION_CATEGORIES: Array[String] = ["movement", "collision", "network"]

var viewport: SubViewport
var camera: Camera3D
var shell: Node3D
var runner: RefCounted
var display_scale: float = 1.0
var size: Vector2i = BASE_SIZE
var frame: Dictionary = {}
var version: String = ""

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var options: Dictionary = _options()
	var scenario: String = options.get("scenario", "")
	var category: String = options.get("category", "movement")
	var mode_name: String = options.get("mode", "full")
	if scenario not in Scenarios.NAMES or not options.has("out") or mode_name not in ["compact", "full"]:
		push_error("usage: --scenario <%s> --out <dir> [--category id] [--mode compact|full] [--ticks a,b] [--frames] [--formulas] [--display-scale n]" % ", ".join(Scenarios.NAMES))
		quit(2)
		return
	var directory: String = String(options["out"]).path_join("%s-%s" % [category, mode_name]).path_join(scenario)
	DirAccess.make_dir_recursive_absolute(directory.path_join("frames") if options.has("frames") else directory)
	display_scale = float(options.get("display-scale", options.get("ui-scale", "1")))
	size = Vector2i(Vector2(BASE_SIZE) * display_scale)
	if options.has("size"):
		var parts: PackedStringArray = String(options["size"]).split("x")
		size = Vector2i(int(parts[0]), int(parts[1]))
	version = _addon_version()
	_build_scene(float(options.get("reserved-top", "0")))
	if not shell.call("set_active_category", category):
		push_error("unknown category " + category)
		quit(2)
		return
	for pinned: String in String(options.get("pin", "")).split(",", false):
		shell.call("set_pinned", pinned, true)
	shell.call("set_mode", Shell.Mode.COMPACT if mode_name == "compact" else Shell.Mode.FULL)
	var movement: Node3D = shell.call("get_category", "movement")
	if options.has("expand"):
		for entry_id: String in Movement.VISUAL_ENTRIES:
			movement.call("set_caption_expanded", entry_id, true)
	movement.set("show_formulas", options.has("formulas"))
	runner = Scenarios.new(scenario, viewport.get_node("World"), true)
	var chosen: Array[int] = []
	for part: String in String(options.get("ticks", "")).split(",", false):
		chosen.append(int(part))
	var manifest: Dictionary = {"scenario": scenario, "category": category, "mode": mode_name, "size": [size.x, size.y],
		"display_scale": display_scale, "reserved_top": float(options.get("reserved-top", "0")),
		"hud_font_size": Style.HUD_FONT_SIZE, "world_label_size": shell.call("world_label_size"),
		"panel_font_size": 0, "ui_scale": 0.0,
		"formulas": options.has("formulas"), "expanded": options.has("expand"), "pinned": Array(shell.call("pinned_ids")),
		"reproducible": category != "performance", "images": {}}
	for index: int in runner.length():
		frame = runner.step()
		if frame.is_empty():
			quit(1)
			return
		var focus: Vector3 = frame["positions"]["local"]
		camera.look_at_from_position(focus + Vector3(2.2, 2.3, 3.4), focus + Vector3(0.2, 0.75, -0.4), Vector3.UP)
		shell.call("publish", "motion", frame)  # after the camera, which label placement reads
		shell.call("refresh")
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
			manifest["images"][name] = _describe(tick, options.has("formulas"))
	manifest["layout_fits"] = shell.call("layout_fits")
	manifest["panel_font_size"] = shell.call("panel_font_size")
	manifest["ui_scale"] = shell.call("ui_scale")
	var file: FileAccess = FileAccess.open(directory.path_join("manifest.json"), FileAccess.WRITE)
	file.store_string(JSON.stringify(manifest, "  ", true) + "\n")
	file.close()
	print("MOTION_CAPTURE_OK ", scenario)
	quit(0)

func _describe(tick: int, formulas: bool) -> Dictionary:
	var states: Dictionary = {}
	for category_id: String in MOTION_CATEGORIES:
		states.merge(shell.call("get_category", category_id).call("item_states"))
	var rects: Dictionary = shell.call("panel_rects")
	var panels: Dictionary = {"column": _rect(rects["column"]), "strip": _rect(rects["strip"]), "extras": rects["extras"].map(_rect)}
	var entry: Dictionary = {"tick": tick, "items": states, "panels": panels}
	var movement: Node3D = shell.call("get_category", "movement")
	entry["visuals"] = movement.call("visual_bindings").map(func(binding: Dictionary) -> Dictionary: return {"key": binding["key"], "text": binding["text"]})
	if formulas:
		entry["formulas"] = movement.call("formula_rows").map(func(row: Dictionary) -> Dictionary: return {"id": row["id"], "lines": row["lines"]})
	return entry

func _rect(rect: Rect2) -> Array:
	return [rect.position.x, rect.position.y, rect.size.x, rect.size.y]

## Overview values the scenario can supply; fps and ping stay unknown.
func _overview() -> Dictionary:
	var rows: Array[Dictionary] = [{"key": "state", "label": "State", "value": "scripted"}, {"key": "source", "label": "Source", "value": "motion scenario"}]
	if frame.is_empty():
		return {"world": "scenario", "version": version, "rows": rows}
	var position: Vector3 = frame["positions"]["local"]
	return {"world": "scenario " + str(frame["scenario"]), "godot": position,
		"torque": Vector3(position.x, -position.z, position.y), "version": version, "tick": frame["tick"], "rows": rows}

## A fixed frame-time trace so the Performance graph is the same in every capture.
func _performance() -> Dictionary:
	var samples: PackedFloat32Array = PackedFloat32Array()
	for index: int in 240:
		samples.append(16.7 + 4.0 * sin(index * 0.15) + (22.0 if index % 61 == 0 else 0.0))
	return {"frame_samples": samples}

func _addon_version() -> String:
	var text: String = FileAccess.get_file_as_string("res://addons/ov_toolkit/manifest.json")
	var parsed: Variant = JSON.parse_string(text) if text != "" else null
	return str(parsed.get("version", "")) if parsed is Dictionary else ""

func _options() -> Dictionary:
	var options: Dictionary = {}
	var args: PackedStringArray = OS.get_cmdline_user_args()
	var index: int = 0
	while index < args.size():
		var name: String = args[index].trim_prefix("--")
		if name in ["frames", "formulas", "expand"]:
			options[name] = true
		elif index + 1 < args.size():
			options[name] = args[index + 1]
			index += 1
		index += 1
	return options

func _build_scene(reserved_top: float) -> void:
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
	shell = Shell.new()
	shell.display_scale = display_scale
	shell.reserved_top = reserved_top
	shell.auto_refresh = false
	Categories.install(shell)
	shell.call("set_provider", "overview", _overview)
	shell.call("set_provider", "performance", _performance)
	world.add_child(shell)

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
