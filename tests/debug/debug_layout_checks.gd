extends RefCounted
## Layout assertions shared by the debug shell tests and scaffolded category tests.
##
## verify() requires, for one laid-out shell: every panel inside the viewport
## and below the reserved band, no two panels overlapping, the layout fitting
## without scrolling, every control inside its panel, no text wider than its
## control, and the physical-size rule: every panel text control at
## OVDebugStyle.font_size(ui_scale), ui_scale equal to the display scale when
## the viewport is at least 1280x720 times that scale (else reduced by the fit
## fallback, never below min(1, scale)), and world labels at the unreduced
## display scale, never smaller than panel text.

const Shell = preload("res://addons/ov_toolkit/resources/debug/debug_shell.gd")
const Categories = preload("res://addons/ov_toolkit/resources/debug/debug_categories.gd")
const Style = preload("res://addons/ov_toolkit/resources/debug/debug_style.gd")

const SIZES: Array[Vector2i] = [Vector2i(800, 600), Vector2i(1280, 720), Vector2i(2560, 1440)]
const SCALES: Array[float] = [1.0, 2.0]
const RESERVED: Array[float] = [0.0, 40.0]
const MODES: Array[int] = [Shell.Mode.OFF, Shell.Mode.COMPACT, Shell.Mode.FULL]

var tree: SceneTree
var checks: int = 0
var failures: int = 0
var cases: int = 0

func _init(scene_tree: SceneTree) -> void:
	tree = scene_tree

func check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("DEBUG_SHELL_ASSERTION_FAILED " + label)

## [SubViewport, shell] with every built-in category installed.
func make(size: Vector2i, scale: float, reserved: float) -> Array:
	var viewport: SubViewport = SubViewport.new()
	viewport.size = size
	tree.root.add_child(viewport)
	var shell: Node3D = Shell.new()
	shell.display_scale = scale
	shell.reserved_top = reserved
	shell.auto_refresh = false
	Categories.install(shell)
	viewport.add_child(shell)
	return [viewport, shell]

## Lets deferred container sorting and queued layouts run.
func settle() -> void:
	for index: int in 3:
		await tree.process_frame

## Every size, display scale and reserved band, at every mode, with
## `category_id` active. `prepare` (optional) is called with the shell first.
func layout_matrix(category_id: String, prepare: Callable = Callable()) -> void:
	for size: Vector2i in SIZES:
		for scale: float in SCALES:
			for reserved: float in RESERVED:
				for mode: int in MODES:
					var made: Array = make(size, scale, reserved)
					var shell: Node3D = made[1]
					check(shell.call("set_active_category", category_id), "category_registered_" + category_id)
					if prepare.is_valid():
						prepare.call(shell)
					shell.call("set_mode", mode)
					shell.call("refresh")
					await settle()
					var name: String = "%s_%s_%dx%d_scale_%s_reserved_%d" % [category_id, Shell.MODE_NAMES[mode], size.x, size.y, scale, reserved]
					verify(shell, size, reserved, name)
					made[0].free()

func verify(shell: Node3D, size: Vector2i, reserved: float, name: String) -> void:
	cases += 1
	var rects: Dictionary = shell.call("panel_rects")
	var mode: int = shell.get("mode")
	var panels: Array[Rect2] = []
	if rects["column"].has_area():
		panels.append(rects["column"])
	if rects["strip"].has_area():
		panels.append(rects["strip"])
	panels.append_array(rects["extras"])
	match mode:
		Shell.Mode.OFF:
			check(panels.is_empty(), "off_shows_no_panel_" + name)
		Shell.Mode.COMPACT:
			check(rects["strip"].has_area() and not rects["column"].has_area(), "compact_shows_only_the_strip_" + name)
		Shell.Mode.FULL:
			check(rects["column"].has_area() and not rects["strip"].has_area(), "full_shows_the_column_" + name)
			check(absf(rects["column"].end.x - (size.x - Style.GAP)) < 0.5, "column_docked_right_" + name)
	check(shell.call("layout_fits"), "layout_fits_" + name)
	var requested: float = shell.call("requested_ui_scale")
	var ui_scale: float = shell.call("ui_scale")
	check(ui_scale <= requested + 1e-6 and ui_scale >= minf(requested, 1.0) - 1e-6, "ui_scale_within_fit_fallback_" + name)
	if size.x >= 1280.0 * requested and size.y >= 720.0 * requested:
		check(is_equal_approx(ui_scale, requested), "text_scale_follows_display_" + name)
	var font_size: int = Style.font_size(ui_scale)
	check(shell.call("panel_font_size") == font_size, "panel_font_size_reported_" + name)
	check(shell.call("world_label_size") == Style.world_label_size(requested), "world_label_physical_size_" + name)
	check(shell.call("world_label_size") >= Style.font_size(requested), "world_label_not_smaller_than_text_" + name)
	var viewport: Rect2 = Rect2(Vector2.ZERO, Vector2(size))
	for index: int in panels.size():
		var rect: Rect2 = panels[index]
		check(viewport.encloses(rect), "panel_%d_inside_viewport_%s" % [index, name])
		check(rect.position.y >= reserved, "panel_%d_below_reserved_%s" % [index, name])
		for other: int in range(index + 1, panels.size()):
			check(not rect.intersects(panels[other]), "panels_%d_%d_do_not_overlap_%s" % [index, other, name])
	var layer: CanvasLayer = shell.call("panel_layer")
	for panel: Node in layer.get_children():
		_verify_text(panel as Control, panel as Control, name, font_size)

func _verify_text(panel: Control, node: Control, name: String, font_size: int) -> void:
	if node == null or not node.is_visible_in_tree():
		return
	var label: String = "%s_%s" % [node.name, name]
	check(Rect2(panel.global_position, panel.size).grow(0.5).encloses(node.get_global_rect()), "inside_panel_" + label)
	if node is Label or node is Button:  # Button includes CheckBox
		check(node.get_theme_font_size("font_size") == font_size, "panel_font_size_%d_%s" % [font_size, label])
		var text: String = node.get("text")
		var width: float = node.get_theme_font("font").get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, font_size).x
		var room: float = node.size.x
		if node is Button:
			room -= node.get_theme_stylebox("normal").get_minimum_size().x
		check(width <= room + 0.5, "text_not_clipped_%s_%s" % [text, label])
	for child: Node in node.get_children():
		if child is Control:
			_verify_text(panel, child, name, font_size)

func finish(scope: String) -> void:
	print(JSON.stringify({"scope": scope, "checks": checks, "failures": failures, "cases": cases, "ok": failures == 0}))
	if failures == 0:
		print(scope.to_upper() + "_OK")
	tree.quit(0 if failures == 0 else 1)
