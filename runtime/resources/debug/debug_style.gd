extends RefCounted
## Sizes, colours and widget factories shared by the debug shell and its categories.
##
## Text keeps one physical size on every screen: base sizes are canvas pixels
## at a 96-dpi / 1x display and are multiplied by `scale`, which OVDebugShell
## sets from the display scale before it builds panels (see
## OVDebugShell.ui_scale()). Factories and font_size() read `scale` when called,
## so build widgets only inside a shell layout or category build_*() call.

## Font size of the client HUD's top-left "world:" label at 1x.
const HUD_FONT_SIZE: int = 11
## Panel text at 1x: the HUD's font and style, one point larger.
const PANEL_FONT_SIZE: int = 12
## World labels at 1x: never smaller than panel text, as they sit over the scene.
const WORLD_LABEL_FONT_SIZE: int = 13
const WORLD_LABEL_OUTLINE: int = 4

## Space between panels and the viewport edge (not scaled).
const GAP: float = 6.0
## Base (1x) sizes scaled with `scale`.
const PADDING: float = 5.0
const SWATCH: float = 8.0
const COLUMN_MIN_WIDTH: float = 240.0
## Widest a value may grow before it is cut with an ellipsis (full text in its tooltip).
const VALUE_MAX_WIDTH: float = 220.0

## Multiplier for the panels being built; set by OVDebugShell.
static var scale: float = 1.0

const BACKGROUND: Color = Color(0.055, 0.067, 0.086, 0.90)
const BORDER: Color = Color(0.24, 0.32, 0.44, 0.85)
const INPUT_BG: Color = Color(0.08, 0.10, 0.13, 0.95)
const TEXT: Color = Color(1, 1, 1)
const MUTED: Color = Color(0.62, 0.62, 0.62)
const ABSENT: Color = Color(1.0, 0.45, 0.45)
const ACCENT: Color = Color(0.6, 0.85, 1.0)
const ACTIVE_TAB: Color = Color(0.22, 0.32, 0.45, 0.95)

## Text shown for a value the host or the recording did not supply.
const UNKNOWN: String = "-"

## Tone names set_value() accepts, and the colour each one shows in.
const TONES: Dictionary = {"value": TEXT, "muted": MUTED, "absent": ABSENT, "accent": ACCENT}

## Panel font size in canvas pixels at `ui_scale`.
static func font_size(ui_scale: float = scale) -> int:
	return maxi(roundi(PANEL_FONT_SIZE * ui_scale), 8)

## A base (1x) length at the current scale.
static func px(base: float) -> float:
	return roundf(base * scale)

## World label font size in canvas pixels at `ui_scale`.
static func world_label_size(ui_scale: float) -> int:
	return maxi(roundi(WORLD_LABEL_FONT_SIZE * ui_scale), 8)

static func label(text: String = "", color: Color = TEXT) -> Label:
	var created: Label = Label.new()
	created.text = text
	created.add_theme_font_size_override("font_size", font_size())
	created.add_theme_constant_override("line_spacing", 0)
	created.add_theme_color_override("font_color", color)
	created.mouse_filter = Control.MOUSE_FILTER_IGNORE
	return created

## Small flat button; toggle buttons show their pressed state with a filled background.
static func button(text: String, toggle: bool = false) -> Button:
	var created: Button = Button.new()
	created.text = text
	created.toggle_mode = toggle
	created.focus_mode = Control.FOCUS_NONE
	created.add_theme_font_size_override("font_size", font_size())
	for state: String in ["normal", "hover", "pressed", "hover_pressed", "disabled", "focus"]:
		var style: StyleBoxFlat = StyleBoxFlat.new()
		style.bg_color = ACTIVE_TAB if state.contains("pressed") else Color(1, 1, 1, 0.08 if state == "hover" else 0.0)
		style.content_margin_left = px(4.0)
		style.content_margin_right = px(4.0)
		style.content_margin_top = px(1.0)
		style.content_margin_bottom = px(1.0)
		created.add_theme_stylebox_override(state, style)
	return created

## Check box without padding, as tall as one text line.
static func check(text: String = "") -> CheckBox:
	var created: CheckBox = CheckBox.new()
	created.text = text
	created.focus_mode = Control.FOCUS_NONE
	created.add_theme_font_size_override("font_size", font_size())
	created.add_theme_constant_override("h_separation", roundi(px(2.0)))
	for state: String in ["normal", "hover", "pressed", "hover_pressed", "disabled", "focus"]:
		created.add_theme_stylebox_override(state, StyleBoxEmpty.new())
	return created

## Applies the shared dark translucent bordered Debug UI style to any PanelContainer.
static func apply_panel_style(target: PanelContainer, pad: float = PADDING) -> void:
	var style: StyleBoxFlat = StyleBoxFlat.new()
	style.bg_color = BACKGROUND
	style.set_border_width_all(1)
	style.border_color = BORDER
	style.set_corner_radius_all(roundi(px(6.0)))
	style.set_content_margin_all(px(pad))
	target.add_theme_stylebox_override("panel", style)

static func panel() -> PanelContainer:
	var created: PanelContainer = PanelContainer.new()
	apply_panel_style(created)
	return created

## Compact dark LineEdit matching Debug UI panels.
static func line_edit(placeholder: String = "") -> LineEdit:
	var created: LineEdit = LineEdit.new()
	created.placeholder_text = placeholder
	created.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	created.add_theme_font_size_override("font_size", font_size())
	var style: StyleBoxFlat = StyleBoxFlat.new()
	style.bg_color = INPUT_BG
	style.set_border_width_all(1)
	style.border_color = BORDER
	style.set_corner_radius_all(roundi(px(4.0)))
	style.content_margin_left = px(6.0)
	style.content_margin_right = px(6.0)
	style.content_margin_top = px(3.0)
	style.content_margin_bottom = px(3.0)
	created.add_theme_stylebox_override("normal", style)
	created.add_theme_stylebox_override("focus", style)
	return created

## Draggable window title bar with title label and optional close button.
static func title_bar(title_text: String, on_close: Callable = Callable()) -> HBoxContainer:
	var bar: HBoxContainer = line(4)
	bar.mouse_filter = Control.MOUSE_FILTER_STOP
	var title: Label = label(title_text, ACCENT)
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	bar.add_child(title)
	if on_close.is_valid():
		var close_btn: Button = button("×")
		close_btn.pressed.connect(on_close)
		bar.add_child(close_btn)
	return bar

## Makes `window` draggable by `handle`, clamping its position inside the viewport.
static func make_draggable(window: Control, handle: Control) -> void:
	handle.mouse_filter = Control.MOUSE_FILTER_STOP
	var state: Dictionary = {"dragging": false, "offset": Vector2.ZERO}
	handle.gui_input.connect(func(event: InputEvent) -> void:
		if event is InputEventMouseButton:
			var mb := event as InputEventMouseButton
			if mb.button_index == MOUSE_BUTTON_LEFT:
				state["dragging"] = mb.pressed
				if mb.pressed:
					state["offset"] = window.get_global_mouse_position() - window.position
		elif event is InputEventMouseMotion and bool(state["dragging"]):
			var vp: Vector2 = window.get_viewport_rect().size if window.get_viewport() != null else Vector2(1280.0, 720.0)
			var next_pos: Vector2 = window.get_global_mouse_position() - (state["offset"] as Vector2)
			window.position = Vector2(
				clampf(next_pos.x, 0.0, maxf(0.0, vp.x - window.size.x)),
				clampf(next_pos.y, 0.0, maxf(0.0, vp.y - px(28.0))),
			)
	)

static func swatch(color: Color) -> ColorRect:
	var created: ColorRect = ColorRect.new()
	created.color = color
	created.custom_minimum_size = Vector2(px(SWATCH), px(SWATCH))
	created.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	created.mouse_filter = Control.MOUSE_FILTER_IGNORE
	return created

static func rows(separation: int = 0) -> VBoxContainer:
	var created: VBoxContainer = VBoxContainer.new()
	created.add_theme_constant_override("separation", roundi(separation * scale))
	created.mouse_filter = Control.MOUSE_FILTER_IGNORE
	return created

static func line(separation: int = 4) -> HBoxContainer:
	var created: HBoxContainer = HBoxContainer.new()
	created.add_theme_constant_override("separation", roundi(separation * scale))
	created.mouse_filter = Control.MOUSE_FILTER_IGNORE
	return created

## Width of `text` at the panel font size in `control`'s font.
static func text_width(control: Control, text: String) -> float:
	return ceilf(control.get_theme_font("font").get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, font_size()).x)

## Sparkline of the samples it was given, with optional horizontal reference
## lines. It reads only its own samples: the host or category decides what they
## are. The vertical axis runs from 0 to max(`floor_value`, largest sample).
class Graph extends Control:
	## Graph height in text lines.
	const HEIGHT_LINES: float = 4.0
	const LINE_COLOR: Color = Color(1.0, 0.85, 0.3)
	const REFERENCE_COLOR: Color = Color(1, 1, 1, 0.28)

	## Samples drawn left to right, oldest first.
	var samples: PackedFloat32Array = PackedFloat32Array():
		set(value):
			samples = value
			queue_redraw()
	## Values that get a faint horizontal line.
	var references: PackedFloat32Array = PackedFloat32Array()
	## Smallest value the vertical axis spans.
	var floor_value: float = 1.0
	## Sample count the width spans; a shorter history fills from the left.
	var capacity: int = 2

	var _points: PackedVector2Array = PackedVector2Array()

	func _init(height: float) -> void:
		custom_minimum_size = Vector2(0.0, height)
		mouse_filter = Control.MOUSE_FILTER_IGNORE

	## Top of the vertical axis for the current samples.
	func axis_top() -> float:
		var top: float = floor_value
		for value: float in samples:
			top = maxf(top, value)
		return top

	## Point of a value at index `index` in a graph `area` big.
	func point_for(index: int, value: float, area: Vector2, top: float) -> Vector2:
		var x: float = area.x * index / maxf(capacity - 1, 1)
		return Vector2(x, area.y - clampf(value / top, 0.0, 1.0) * area.y)

	## The polyline last drawn (or what _draw would draw now), one point per sample.
	func points() -> PackedVector2Array:
		_points.resize(samples.size())
		var top: float = axis_top()
		for index: int in samples.size():
			_points[index] = point_for(index, samples[index], size, top)
		return _points

	func _draw() -> void:
		var top: float = axis_top()
		for value: float in references:
			var y: float = size.y - clampf(value / top, 0.0, 1.0) * size.y
			draw_line(Vector2(0.0, y), Vector2(size.x, y), REFERENCE_COLOR, 1.0)
		if samples.size() >= 2:
			draw_polyline(points(), LINE_COLOR, 1.0)

## Graph widget at the shell's font-derived height.
static func graph() -> Graph:
	return Graph.new(Graph.HEIGHT_LINES * ceilf(ThemeDB.fallback_font.get_height(font_size())))
