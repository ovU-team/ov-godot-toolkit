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

## Multiplier for the panels being built; set by OVDebugShell.
static var scale: float = 1.0

const BACKGROUND: Color = Color(0, 0, 0, 0.74)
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

static func panel() -> PanelContainer:
	var created: PanelContainer = PanelContainer.new()
	var style: StyleBoxFlat = StyleBoxFlat.new()
	style.bg_color = BACKGROUND
	style.set_content_margin_all(px(PADDING))
	created.add_theme_stylebox_override("panel", style)
	return created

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
