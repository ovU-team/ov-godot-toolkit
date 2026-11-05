class_name OVDebugShell
extends Node3D
## The one debug shell. Every debug view is an OVDebugCategory registered here.
##
## Host contract:
## - Add the shell to the scene (it draws 3D in world space, so keep it at the
##   origin with an identity transform) and register categories, usually with
##   OVDebugCategories.install(shell).
## - Forward key events to handle_input() when the host wants the shell to see
##   them; it returns true when it used the event. Ctrl+Shift+F1 cycles
##   off -> compact -> full; Ctrl+Shift+Left/Right switch category in full.
##   The full header has an "x" button that turns the shell off; there is no
##   Escape binding, as Escape belongs to the game.
## - Set reserved_top to the height of the host's own top HUD band; no panel or
##   world label is placed in it.
## - Feed data either by pushing (publish(topic, data), e.g. "motion" frames) or
##   by pull providers (set_provider(category_id, callable)), which the shell
##   calls through each category's refresh() while it is on screen.
##
## Layout: compact shows one strip of the Overview category's values at the top
## right; full shows the active category as one column docked to the right edge,
## with its extra panels (e.g. formula text) placed in free space beside it.
##
## Sizing: panel and world-label text keep one physical size on every screen.
## Base sizes (OVDebugStyle, 96-dpi / 1x) are multiplied by ui_scale(): the
## display scale divided by the canvas stretch of the host window. When the
## panels do not fit at that scale the shell steps it down (not below
## min(1, requested)); a layout that still does not fit scrolls the column and
## reports layout_fits() == false. World labels always use the unreduced scale.
##
## 3D drawings: only the active category's (in full) and pinned categories'
## (in compact and full) are shown.

const Style = preload("debug_style.gd")

enum Mode { OFF, COMPACT, FULL }
const MODE_NAMES: Array[String] = ["off", "compact", "full"]
const KEY_MODIFIERS: int = KEY_MASK_CTRL | KEY_MASK_SHIFT
## Text-line steps, nearest first, a world label may move to clear panels and other labels.
## Scale steps the fit fallback takes.
const FIT_STEP: float = 0.125
const LABEL_SHIFTS: Array[int] = [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7, 8, -8, 9, -9, 10, -10, 11, -11, 12, -12]

signal mode_changed(mode: int)
signal active_category_changed(id: String)

## Height in pixels of the band at the top of the viewport the host keeps for its HUD.
@export var reserved_top: float = 0.0:
	set(value):
		reserved_top = maxf(value, 0.0)
		_queue_layout()

## Physical display scale the text follows. 0 reads the screen
## (screen_get_scale(), else DPI / 96, clamped to 1..3); captures set a fixed value.
@export var display_scale: float = 0.0:
	set(value):
		display_scale = maxf(value, 0.0)
		_queue_layout()

## Calls refresh() every frame while the shell is on.
@export var auto_refresh: bool = true

## Hides the 2D panels while keeping the 3D drawings.
@export var panels_visible: bool = true:
	set(value):
		panels_visible = value
		if _layer:
			_layer.visible = value

@export var canvas_layer: int = 64

## Current Mode; assigning it is set_mode().
var mode: int:
	get:
		return _mode
	set(value):
		set_mode(value)
## Whether rows show visibility check boxes; assigning it is set_edit_mode().
var edit_mode: bool:
	get:
		return _edit_mode
	set(value):
		set_edit_mode(value)

var _mode: int = Mode.OFF
var _edit_mode: bool = false

var _categories: Array[Node3D] = []
var _active: int = -1
var _pinned: Dictionary = {}
var _layer: CanvasLayer
var _column: PanelContainer
var _strip: PanelContainer
var _extras: Array[Control] = []
var _value_labels: Dictionary = {}
var _edit_checks: Dictionary = {}
var _strip_labels: Dictionary = {}
var _subtitle: Label
var _tabs: Dictionary = {}
## Widest value text seen per "category/key" at scale 1, so a value column only widens once.
var _value_widths: Dictionary = {}
var _fits: bool = true
var _ui_scale: float = 1.0
## Host canvas stretch the panel layer cancels, so panel text is rasterised at physical pixels.
var _pixel_ratio: float = 1.0
var _layout_queued: bool = false
var _placed: Array[Rect2] = []
var _placed_labels: Array[Dictionary] = []

func _ready() -> void:
	_layer = CanvasLayer.new()
	_layer.layer = canvas_layer
	_layer.visible = panels_visible
	add_child(_layer)
	get_viewport().size_changed.connect(_queue_layout)
	_layout()

func _process(_delta: float) -> void:
	if auto_refresh and mode != Mode.OFF:
		refresh()

# --- Categories -------------------------------------------------------------

## Adds a category as the last tab. Its id must be unique and non-empty.
func register_category(category: Node3D) -> bool:
	var category_id: String = category.get("id")
	if category_id == "" or has_category(category_id):
		push_warning("OVDebugShell: category id '%s' is empty or already registered" % category_id)
		return false
	category.set("shell", self)
	_categories.append(category)
	category.visible = false
	add_child(category)
	category.connect("layout_changed", _queue_layout)
	if _active < 0:
		_active = 0
	_queue_layout()
	return true

func unregister_category(category_id: String) -> bool:
	var index: int = _index_of(category_id)
	if index < 0:
		return false
	var category: Node3D = _categories[index]
	category.disconnect("layout_changed", _queue_layout)
	_categories.remove_at(index)
	_pinned.erase(category_id)
	remove_child(category)
	category.set("shell", null)
	if index < _active or _active >= _categories.size():
		_active -= 1
	_active = clampi(_active, -1 if _categories.is_empty() else 0, _categories.size() - 1)
	_queue_layout()
	return true

func has_category(category_id: String) -> bool:
	return _index_of(category_id) >= 0

func get_category(category_id: String) -> Node3D:
	var index: int = _index_of(category_id)
	return _categories[index] if index >= 0 else null

## Registered category ids in tab order.
func category_ids() -> PackedStringArray:
	var ids: PackedStringArray = PackedStringArray()
	for category: Node3D in _categories:
		ids.append(category.get("id"))
	return ids

func active_category_id() -> String:
	return _categories[_active].get("id") if _active >= 0 else ""

func set_active_category(category_id: String) -> bool:
	var index: int = _index_of(category_id)
	if index < 0:
		return false
	if index != _active:
		_active = index
		_layout_now()
		active_category_changed.emit(category_id)
	return true

## Moves `step` tabs, wrapping around.
func next_category(step: int = 1) -> String:
	if _categories.is_empty():
		return ""
	set_active_category(_categories[posmod(_active + step, _categories.size())].get("id"))
	return active_category_id()

## Sets which host callable a category reads in refresh().
func set_provider(category_id: String, provider: Callable) -> bool:
	var category: Node3D = get_category(category_id)
	if category == null:
		return false
	category.set("provider", provider)
	if mode != Mode.OFF:
		refresh()
	return true

# --- Modes ------------------------------------------------------------------

func set_mode(next: int) -> void:
	next = clampi(next, Mode.OFF, Mode.FULL)
	if next == _mode:
		return
	_mode = next
	_layout_now()
	mode_changed.emit(mode)

## off -> compact -> full -> off. Returns the new mode.
func cycle_mode() -> int:
	set_mode((mode + 1) % 3)
	return mode

func mode_name() -> String:
	return MODE_NAMES[mode]

## Keeps a category's 3D drawings visible while another category is viewed.
func set_pinned(category_id: String, pinned: bool) -> bool:
	if not has_category(category_id):
		return false
	if pinned:
		_pinned[category_id] = true
	else:
		_pinned.erase(category_id)
	_layout_now()
	return true

func is_pinned(category_id: String) -> bool:
	return _pinned.has(category_id)

func pinned_ids() -> PackedStringArray:
	var ids: PackedStringArray = PackedStringArray()
	for category: Node3D in _categories:
		if _pinned.has(category.get("id")):
			ids.append(category.get("id"))
	return ids

## Edit mode shows a visibility check box on every row.
func set_edit_mode(enabled: bool) -> void:
	if enabled == _edit_mode:
		return
	_edit_mode = enabled
	_layout_now()

## Whether a category's 3D drawings are on screen.
func draws_world(category: Node3D) -> bool:
	if mode == Mode.OFF:
		return false
	return _pinned.has(category.get("id")) or (mode == Mode.FULL and _active >= 0 and _categories[_active] == category)

# --- Input and data ---------------------------------------------------------

## Handles the shell's keys; returns true when the event was used.
func handle_input(event: InputEvent) -> bool:
	var key: InputEventKey = event as InputEventKey
	if key == null or not key.pressed or key.echo or key.get_modifiers_mask() != KEY_MODIFIERS:
		return false
	match key.keycode:
		KEY_F1:
			cycle_mode()
			return true
		KEY_LEFT, KEY_RIGHT:
			if mode != Mode.FULL or _categories.is_empty():
				return false
			next_category(-1 if key.keycode == KEY_LEFT else 1)
			return true
	return false

## Gives `data` to every category that lists `topic`, then redraws.
func publish(topic: String, data: Variant) -> void:
	for category: Node3D in _categories:
		if topic in category.call("topics"):
			category.call("consume", topic, data)
	_redraw_world()
	_sync_values()

## Pulls provider values for the categories on screen.
func refresh() -> void:
	if mode == Mode.COMPACT and has_category("overview"):
		get_category("overview").call("refresh")
	elif mode == Mode.FULL and _active >= 0:
		_categories[_active].call("refresh")
	_sync_values()

# --- Layout queries ---------------------------------------------------------

## Rebuilds the panels now (a category's content changed shape).
func relayout() -> void:
	_layout_now()

## Whether the last layout fitted the viewport without scrolling.
func layout_fits() -> bool:
	return _fits

## Screen rectangles of the panels on screen: {"column": Rect2, "strip": Rect2,
## "extras": [Rect2]}; an absent panel is an empty Rect2.
func panel_rects() -> Dictionary:
	var extras: Array[Rect2] = []
	for panel: Control in _extras:
		extras.append(_canvas_rect(panel))
	return {"column": _canvas_rect(_column) if _column else Rect2(),
		"strip": _canvas_rect(_strip) if _strip else Rect2(), "extras": extras}

# A panel's rectangle in the host viewport's canvas coordinates.
func _canvas_rect(panel: Control) -> Rect2:
	return Rect2(panel.position / _pixel_ratio, panel.size / _pixel_ratio)

## The shell's 2D layer, for tests and captures.
func panel_layer() -> CanvasLayer:
	return _layer

## Value label of a row in the column or the strip, or null.
func value_label(key: String) -> Label:
	return _value_labels.get(key, _strip_labels.get(key, null))

func tab_button(category_id: String) -> Button:
	return _tabs.get(category_id, null)

func edit_check(key: String) -> CheckBox:
	return _edit_checks.get(key, null)

## Physical display scale: display_scale, or the screen's when it is 0.
func effective_display_scale() -> float:
	if display_scale > 0.0:
		return display_scale
	var scale: float = DisplayServer.screen_get_scale()
	if scale <= 1.0:
		scale = DisplayServer.screen_get_dpi() / 96.0
	return clampf(scale, 1.0, 3.0)

## Physical pixels per canvas pixel: the host window's content stretch, 1 in a SubViewport.
func canvas_pixel_ratio() -> float:
	var viewport: Viewport = get_viewport() if is_inside_tree() else null
	var window: Window = viewport as Window
	if window == null:
		return 1.0
	var visible: Vector2 = window.get_visible_rect().size
	if visible.x <= 0.0 or visible.y <= 0.0:
		return 1.0
	return maxf(minf(window.size.x / visible.x, window.size.y / visible.y), 0.01)

## Scale that gives base sizes their physical size in canvas pixels (world labels).
func requested_ui_scale() -> float:
	return effective_display_scale() / canvas_pixel_ratio()

## Scale the panels were built at, in physical pixels: the display scale, or less
## when they did not fit. The panel layer cancels the host's canvas stretch, so
## panel text is drawn at its final pixel size instead of being stretched.
func ui_scale() -> float:
	return _ui_scale

## Panel font size in physical pixels.
func panel_font_size() -> int:
	return Style.font_size(_ui_scale)

## Pixel size of world label text (never reduced by the fit fallback).
func world_label_size() -> int:
	return Style.world_label_size(requested_ui_scale())

## Label3D.pixel_size that makes one label pixel one screen pixel with the
## current camera (fixed_size labels).
func world_label_pixel_size() -> float:
	var height: float = get_viewport().get_visible_rect().size.y if is_inside_tree() else 720.0
	var camera: Camera3D = get_viewport().get_camera_3d() if is_inside_tree() else null
	if camera != null and camera.keep_aspect == Camera3D.KEEP_WIDTH:
		height = get_viewport().get_visible_rect().size.x
	if camera != null and camera.projection == Camera3D.PROJECTION_ORTHOGONAL:
		return 1.0 / height
	var fov: float = camera.fov if camera != null else 75.0
	return 2.0 * tan(deg_to_rad(fov) * 0.5) / height

## Screen size, in pixels, of a world label's text.
func estimated_label_size(text: String) -> Vector2:
	var font: Font = ThemeDB.fallback_font
	var size: int = world_label_size()
	return Vector2(font.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1, size).x + Style.WORLD_LABEL_OUTLINE, font.get_height(size))

# --- World labels -----------------------------------------------------------

## World position for a label, or null when the same text is already drawn at
## this anchor. With a current camera, a label whose screen rectangle meets an
## earlier label, a panel or the reserved band moves down (then up) one text
## line at a time.
func place_world_label(position: Vector3, text: String) -> Variant:
	var camera: Camera3D = get_viewport().get_camera_3d() if is_inside_tree() else null
	if camera == null or camera.is_position_behind(position):
		for other: Dictionary in _placed_labels:
			if other["text"] == text and other["anchor"] is Vector3 and Vector3(other["anchor"]).distance_to(position) < 0.05:
				return null
		_placed_labels.append({"text": text, "anchor": position})
		return position
	var screen: Vector2 = camera.unproject_position(position)
	var size: Vector2 = estimated_label_size(text)
	for other: Dictionary in _placed_labels:
		if other["text"] == text and other["anchor"] is Vector2 and Vector2(other["anchor"]).distance_to(screen) < size.y:
			return null
	var shift: int = 0
	for attempt: int in LABEL_SHIFTS:
		var rect: Rect2 = Rect2(screen + Vector2(0, attempt * size.y) - size * 0.5, size)
		var blocked: bool = false
		for other: Rect2 in _placed:
			blocked = blocked or other.intersects(rect)
		if not blocked:
			shift = attempt
			break
	_placed.append(Rect2(screen + Vector2(0, shift * size.y) - size * 0.5, size))
	_placed_labels.append({"text": text, "anchor": screen})
	if shift == 0:
		return position
	var depth: float = -(camera.global_transform.affine_inverse() * position).z
	return camera.project_position(screen + Vector2(0, shift * size.y), depth)

func _begin_world_labels() -> void:
	_placed.clear()
	_placed_labels.clear()
	if reserved_top > 0.0:
		_placed.append(Rect2(Vector2(-1.0e5, -1.0e5), Vector2(2.0e5, 1.0e5 + reserved_top)))
	if not panels_visible:
		return
	for panel: Control in _panels():
		_placed.append(_canvas_rect(panel))

func _redraw_world() -> void:
	if not is_inside_tree():
		return
	_begin_world_labels()
	for category: Node3D in _categories:
		var shown: bool = draws_world(category)
		category.visible = shown
		if shown:
			category.call("redraw_world")
		else:
			category.call("clear_world")

func _item_toggled(category: Node3D, key: String, enabled: bool) -> void:
	if _categories.has(category) and _edit_checks.has(key) and _active >= 0 and _categories[_active] == category:
		(_edit_checks[key] as CheckBox).set_pressed_no_signal(enabled)
	_redraw_world()
	_sync_values()

# --- Layout -----------------------------------------------------------------

func _panels() -> Array[Control]:
	var panels: Array[Control] = []
	if _column:
		panels.append(_column)
	if _strip:
		panels.append(_strip)
	panels.append_array(_extras)
	return panels

func _index_of(category_id: String) -> int:
	for index: int in _categories.size():
		if _categories[index].get("id") == category_id:
			return index
	return -1

func _queue_layout() -> void:
	if _layout_queued or _layer == null:
		return
	_layout_queued = true
	_layout_deferred.call_deferred()

func _layout_deferred() -> void:
	if _layout_queued and is_inside_tree():
		_layout()

func _layout_now() -> void:
	if _layer != null and is_inside_tree():
		_layout()

func _area() -> Rect2:
	var viewport_size: Vector2 = get_viewport().get_visible_rect().size * _pixel_ratio
	var top: float = reserved_top * _pixel_ratio
	return Rect2(Vector2(Style.GAP, top + Style.GAP), viewport_size - Vector2(Style.GAP * 2.0, top + Style.GAP * 2.0))

func _layout() -> void:
	_layout_queued = false
	_pixel_ratio = canvas_pixel_ratio()
	_layer.transform = Transform2D.IDENTITY.scaled(Vector2.ONE / _pixel_ratio)
	var requested: float = effective_display_scale()
	var floor_scale: float = minf(requested, 1.0)
	var scale: float = requested
	while true:
		_build(scale)
		if _fits or scale <= floor_scale:
			break
		scale = maxf(scale - FIT_STEP, floor_scale)
	_sync_values()
	_redraw_world()

func _build(scale: float) -> void:
	_ui_scale = scale
	Style.scale = scale
	for child: Node in _layer.get_children():
		_layer.remove_child(child)
		child.free()
	_column = null
	_strip = null
	_subtitle = null
	_extras.clear()
	_value_labels.clear()
	_edit_checks.clear()
	_strip_labels.clear()
	_tabs.clear()
	_fits = true
	var area: Rect2 = _area()
	if mode == Mode.COMPACT:
		_build_strip(area)
	elif mode == Mode.FULL and _active >= 0:
		_build_column(area, _categories[_active])

func _value_width(category: Node3D, key: String, label: Control) -> float:
	var sample: String = category.call("sample_for", key) if category.has_method("sample_for") else category.call("value_sample")
	var width: float = maxf(Style.text_width(label, sample), ceilf(_value_widths.get(category.get("id") + "/" + key, 0.0) * _ui_scale))
	return minf(width, Style.px(Style.VALUE_MAX_WIDTH))

func _build_column(area: Rect2, category: Node3D) -> void:
	_column = Style.panel()
	_column.name = "DebugColumn"
	_layer.add_child(_column)
	var scroll: ScrollContainer = ScrollContainer.new()
	scroll.horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	scroll.vertical_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED
	_column.add_child(scroll)
	var body: VBoxContainer = Style.rows(4)
	scroll.add_child(body)
	var category_id: String = category.get("id")
	var header: HBoxContainer = Style.line(6)
	header.add_child(Style.label(category.get("title"), Style.ACCENT))
	_subtitle = Style.label("", Style.MUTED)
	_subtitle.custom_minimum_size.x = Style.text_width(_subtitle, category.call("subtitle_sample"))
	header.add_child(_subtitle)
	var spacer: Control = Control.new()
	spacer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	spacer.mouse_filter = Control.MOUSE_FILTER_IGNORE
	header.add_child(spacer)
	var pin: Button = Style.button("pin", true)
	pin.name = "Pin"
	pin.button_pressed = is_pinned(category_id)
	pin.toggled.connect(func(on: bool) -> void: set_pinned.call_deferred(category_id, on))
	header.add_child(pin)
	var edit: Button = Style.button("edit", true)
	edit.name = "Edit"
	edit.button_pressed = edit_mode
	edit.toggled.connect(func(on: bool) -> void: set_edit_mode.call_deferred(on))
	header.add_child(edit)
	var close: Button = Style.button("x")
	close.name = "Close"
	close.pressed.connect(func() -> void: set_mode.call_deferred(Mode.OFF))
	header.add_child(close)
	body.add_child(header)
	var tabs: VBoxContainer = Style.rows(1)
	body.add_child(tabs)
	var visuals: Control = category.call("build_visuals")
	if visuals != null:
		body.add_child(visuals)
	var rows: VBoxContainer = Style.rows(0)
	body.add_child(rows)
	var definitions: Array[Dictionary] = category.call("rows")
	var name_width: float = 0.0
	for definition: Dictionary in definitions:
		name_width = maxf(name_width, Style.text_width(rows, definition["label"]))
	for definition: Dictionary in definitions:
		var key: String = definition["key"]
		var row: HBoxContainer = Style.line(4)
		row.add_child(Style.swatch(definition.get("color", Style.MUTED)))
		if edit_mode:
			var check: CheckBox = Style.check()
			check.button_pressed = category.call("is_item_enabled", key)
			check.toggled.connect(func(on: bool) -> void: category.call("set_item_enabled", key, on))
			row.add_child(check)
			_edit_checks[key] = check
		var name_label: Label = Style.label(definition["label"])
		name_label.custom_minimum_size.x = name_width
		row.add_child(name_label)
		var value: Label = Style.label(Style.UNKNOWN)
		value.clip_text = true
		value.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
		value.mouse_filter = Control.MOUSE_FILTER_PASS
		value.custom_minimum_size.x = _value_width(category, key, value)
		row.add_child(value)
		rows.add_child(row)
		_value_labels[key] = value
	var width: float = maxf(body.get_combined_minimum_size().x, Style.px(Style.COLUMN_MIN_WIDTH))
	_fill_tabs(tabs, width)
	var content: Vector2 = body.get_combined_minimum_size()
	content.x = maxf(content.x, width)
	var inner_height: float = area.size.y - Style.px(Style.PADDING) * 2.0
	if content.y > inner_height:
		_fits = false
		scroll.vertical_scroll_mode = ScrollContainer.SCROLL_MODE_SHOW_ALWAYS
		content.y = maxf(inner_height, 0.0)
		content.x += scroll.get_v_scroll_bar().get_combined_minimum_size().x
	scroll.custom_minimum_size = content
	var size: Vector2 = _column.get_combined_minimum_size()
	if size.x > area.size.x:
		_fits = false
	_column.size = size
	_column.position = Vector2(maxf(area.end.x - size.x, area.position.x), area.position.y)
	var placed: Array[Rect2] = [Rect2(_column.position, size)]
	for panel: Control in category.call("build_extra_panels"):
		_layer.add_child(panel)
		var panel_size: Vector2 = panel.get_combined_minimum_size()
		var preferred: Array[Vector2] = [Vector2(area.position.x, area.end.y - panel_size.y), Vector2(area.position.x, area.position.y)]
		var spot: Variant = _free_spot(area, placed, panel_size, preferred)
		panel.size = panel_size
		panel.position = spot if spot != null else area.position
		_fits = _fits and spot != null
		placed.append(Rect2(panel.position, panel_size))
		_extras.append(panel)

# Tab buttons in lines no wider than `width`.
func _fill_tabs(tabs: VBoxContainer, width: float) -> void:
	var line: HBoxContainer = null
	var used: float = 0.0
	for category: Node3D in _categories:
		var category_id: String = category.get("id")
		var tab: Button = Style.button(category.get("title"), true)
		tab.name = "Tab_" + category_id
		tab.button_pressed = _active >= 0 and _categories[_active] == category
		if _pinned.has(category_id):
			tab.add_theme_color_override("font_color", Style.ACCENT)
			tab.add_theme_color_override("font_pressed_color", Style.ACCENT)
		tab.pressed.connect(func() -> void: set_active_category.call_deferred(category_id))
		if line == null:
			line = Style.line(2)
			tabs.add_child(line)
		line.add_child(tab)
		var tab_width: float = tab.get_combined_minimum_size().x
		if used > 0.0 and used + Style.px(2.0) + tab_width > width:
			line.remove_child(tab)
			line = Style.line(2)
			tabs.add_child(line)
			line.add_child(tab)
			used = 0.0
		used += tab_width + (Style.px(2.0) if used > 0.0 else 0.0)
		_tabs[category_id] = tab

func _build_strip(area: Rect2) -> void:
	var overview: Node3D = get_category("overview")
	if overview == null:
		return
	_strip = Style.panel()
	_strip.name = "DebugStrip"
	_layer.add_child(_strip)
	var lines: VBoxContainer = Style.rows(0)
	_strip.add_child(lines)
	var limit: float = area.size.x - Style.px(Style.PADDING) * 2.0
	var line: HBoxContainer = null
	var used: float = 0.0
	for definition: Dictionary in overview.call("strip_rows"):
		var key: String = definition["key"]
		var item: HBoxContainer = Style.line(3)
		item.add_child(Style.label(definition.get("short", definition["label"]), Style.MUTED))
		var value: Label = Style.label(Style.UNKNOWN)
		value.custom_minimum_size.x = _value_width(overview, key, value)
		item.add_child(value)
		if line == null:
			line = Style.line(12)
			lines.add_child(line)
		line.add_child(item)
		var item_width: float = item.get_combined_minimum_size().x
		if used > 0.0 and used + Style.px(12.0) + item_width > limit:
			line.remove_child(item)
			line = Style.line(12)
			lines.add_child(line)
			line.add_child(item)
			used = 0.0
		used += item_width + (Style.px(12.0) if used > 0.0 else 0.0)
		_strip_labels[key] = value
	var size: Vector2 = _strip.get_combined_minimum_size()
	_fits = size.x <= area.size.x and size.y <= area.size.y
	_strip.size = size
	_strip.position = Vector2(maxf(area.end.x - size.x, area.position.x), area.position.y)

# First candidate spot inside `area` that meets no placed rectangle (with a gap).
func _free_spot(area: Rect2, placed: Array[Rect2], size: Vector2, preferred: Array[Vector2]) -> Variant:
	var candidates: Array[Vector2] = preferred.duplicate()
	var generic: Array[Vector2] = [area.position]
	for rect: Rect2 in placed:
		generic.append(Vector2(rect.position.x - Style.GAP - size.x, rect.position.y))
		generic.append(Vector2(rect.position.x - Style.GAP - size.x, area.end.y - size.y))
		generic.append(Vector2(rect.position.x, rect.end.y + Style.GAP))
	generic.sort_custom(func(a: Vector2, b: Vector2) -> bool: return a.y < b.y or (a.y == b.y and a.x < b.x))
	candidates.append_array(generic)
	for candidate: Vector2 in candidates:
		var rect: Rect2 = Rect2(candidate, size)
		if not area.grow(0.01).encloses(rect):
			continue
		var clear: bool = true
		for other: Rect2 in placed:
			clear = clear and not other.grow(Style.GAP * 0.5).intersects(rect)
		if clear:
			return candidate
	return null

# Copies category values into the panel labels. A value wider than its column
# widens that column once (remembered per key) and lays the panel out again.
func _sync_values() -> void:
	Style.scale = _ui_scale
	var widened: bool = false
	if _column != null and _active >= 0:
		var category: Node3D = _categories[_active]
		_subtitle.text = category.call("subtitle")
		widened = _copy_values(category, _value_labels) or widened
	if _strip != null:
		widened = _copy_values(get_category("overview"), _strip_labels) or widened
	if widened:
		_queue_layout()

func _copy_values(category: Node3D, labels: Dictionary) -> bool:
	var widened: bool = false
	for key: String in labels:
		var label: Label = labels[key]
		label.text = category.call("value_text", key)
		label.add_theme_color_override("font_color", Style.TONES.get(category.call("value_tone", key), Style.TEXT))
		label.tooltip_text = label.text
		var width: float = minf(Style.text_width(label, label.text), Style.px(Style.VALUE_MAX_WIDTH))
		if width > label.custom_minimum_size.x:
			_value_widths[category.get("id") + "/" + key] = width / _ui_scale
			widened = true
	return widened
