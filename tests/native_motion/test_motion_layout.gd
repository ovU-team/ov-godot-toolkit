extends SceneTree
## The motion debug view (the OVDebugShell compatibility wrapper) fits its
## column and formula panel in the viewport at every size, display scale and
## reserved band: inside it, below reserved_top, never overlapping, with every
## panel font at the shell's physical size for the scale it fitted at.

const DebugView = preload("res://addons/ov_toolkit/resources/motion/motion_debug_view.gd")
const Style = preload("res://addons/ov_toolkit/resources/debug/debug_style.gd")
const SIZES: Array[Vector2i] = [Vector2i(1280, 720), Vector2i(1024, 600), Vector2i(800, 600), Vector2i(2560, 1440)]
const SCALES: Array[float] = [1.0, 2.0, 3.0]
const RESERVED: Array[float] = [0.0, 40.0]

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	await process_frame
	for size: Vector2i in SIZES:
		for scale: float in SCALES:
			for reserved: float in RESERVED:
				await _check_layout(size, scale, reserved)
	await _check_resize()
	print(JSON.stringify({"scope": "native_motion_layout", "checks": checks, "failures": failures, "ok": failures == 0}))
	quit(0 if failures == 0 else 1)

func _make(size: Vector2i, scale: float, reserved: float) -> Array:
	var viewport: SubViewport = SubViewport.new()
	viewport.size = size
	root.add_child(viewport)
	var view: Node3D = DebugView.new()
	view.ui_scale = scale
	view.reserved_top = reserved
	view.show_formulas = true
	viewport.add_child(view)
	return [viewport, view]

func _check_layout(size: Vector2i, scale: float, reserved: float) -> void:
	var made: Array = _make(size, scale, reserved)
	var view: Node3D = made[1]
	await process_frame
	await process_frame
	_verify(view, size, "%dx%d_scale_%s_reserved_%d" % [size.x, size.y, scale, reserved], reserved)
	made[0].free()

func _verify(view: Node3D, size: Vector2i, name: String, reserved: float) -> void:
	var rects: Dictionary = view.panel_rects()
	var panels: Array[Rect2] = []
	panels.append_array(rects["legend"])
	panels.append(rects["formula"])
	_check(panels.size() == 2 and rects["formula"].has_area(), "column_and_formula_panel_" + name)
	_check(view.layout_fits(), "layout_reports_fit_" + name)
	_check(view.effective_scale() <= view.ui_scale + 1e-6 and view.effective_scale() >= 1.0 - 1e-6, "scale_within_fit_fallback_" + name)
	var viewport: Rect2 = Rect2(Vector2.ZERO, Vector2(size))
	for index: int in panels.size():
		var rect: Rect2 = panels[index]
		_check(rect.size.x > 0.0 and rect.size.y > 0.0, "panel_%d_has_size_%s" % [index, name])
		_check(viewport.encloses(rect), "panel_%d_inside_viewport_%s" % [index, name])
		_check(rect.position.y >= reserved, "panel_%d_below_reserved_%s" % [index, name])
		for other: int in range(index + 1, panels.size()):
			_check(not rect.intersects(panels[other]), "panels_%d_%d_do_not_intersect_%s" % [index, other, name])
	var sizes: Dictionary = {}
	_font_sizes(view, sizes)
	_check(sizes.keys() == [Style.font_size(view.effective_scale())], "fonts_at_physical_size_%s" % name)

func _font_sizes(node: Node, into: Dictionary) -> void:
	if node is Control and (node as Control).has_theme_font_size_override("font_size"):
		into[(node as Control).get_theme_font_size("font_size")] = true
	for child: Node in node.get_children():
		_font_sizes(child, into)

# Resizing the viewport lays the view out again.
func _check_resize() -> void:
	var made: Array = _make(Vector2i(1280, 720), 2.0, 40.0)
	var viewport: SubViewport = made[0]
	var view: Node3D = made[1]
	var before: float = view.effective_scale()
	viewport.size = Vector2i(800, 600)
	await process_frame
	await process_frame
	_verify(view, Vector2i(800, 600), "resized_to_800x600", 40.0)
	_check(view.effective_scale() < before, "resize_shrinks_scale")
	viewport.size = Vector2i(2560, 1440)
	await process_frame
	await process_frame
	_verify(view, Vector2i(2560, 1440), "resized_to_2560x1440", 40.0)
	viewport.free()

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("NATIVE_MOTION_ASSERTION_FAILED " + label)
