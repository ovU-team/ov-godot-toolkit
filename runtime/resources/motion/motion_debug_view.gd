class_name OVMotionDebugView
extends Node3D
## Compatibility wrapper for hosts written against the standalone motion debug
## view. New hosts use OVDebugShell with OVDebugCategories.install() instead.
##
## It owns an OVDebugShell with the Movement, Collision and Network categories,
## starts in full mode on Movement with Collision and Network pinned (so every
## motion drawing shows, as before), and passes show_frame() frames to the
## shell as "motion" data. The frame shape is the one documented on
## categories/motion_category.gd.
##
## Differences from the standalone view: the legend is the shell's single
## right-docked column with category tabs; ui_scale is the shell's physical
## display_scale (0 reads the screen and the window's canvas stretch), and
## effective_scale() is the scale the panels were built at after the fit
## fallback; panel_rects() reports the column as the only "legend" rectangle;
## scaled() is gone.

const Shell = preload("../debug/debug_shell.gd")
const Movement = preload("../debug/categories/movement_category.gd")
const Collision = preload("../debug/categories/collision_category.gd")
const Network = preload("../debug/categories/network_category.gd")

## Physical display scale panel text and world labels follow; 0 reads the screen.
@export var ui_scale: float = 0.0:
	set(value):
		ui_scale = value
		_shell.display_scale = value

## Height in pixels of a band at the top of the viewport the host keeps for its HUD.
@export var reserved_top: float = 0.0:
	set(value):
		reserved_top = maxf(value, 0.0)
		_shell.reserved_top = reserved_top

## Shows the formula text panel beside the Movement column.
@export var show_formulas: bool = false:
	set(value):
		show_formulas = value
		_movement.show_formulas = value

## Shows the 2D panels; the 3D drawings stay either way.
@export var show_legend: bool = true:
	set(value):
		show_legend = value
		_shell.panels_visible = value

var _shell: Node3D = Shell.new()
var _movement: Node3D = Movement.new()
var _categories: Array[Node3D] = [_movement, Collision.new(), Network.new()]

func _init() -> void:
	_shell.name = "DebugShell"
	for category: Node3D in _categories:
		_shell.call("register_category", category)
	_shell.call("set_pinned", "collision", true)
	_shell.call("set_pinned", "network", true)
	_shell.call("set_mode", Shell.Mode.FULL)
	add_child(_shell)

## The shell this view wraps.
func shell() -> Node3D:
	return _shell

## Keys of every drawable item, in row order across the three categories.
func item_keys() -> Array[String]:
	var keys: Array[String] = []
	for category: Node3D in _categories:
		keys.append_array(category.call("item_keys"))
	return keys

## Turns one item's drawing on or off; it stays listed.
func set_item_enabled(key: String, enabled: bool) -> void:
	var category: Node3D = _owner(key)
	if category != null:
		category.call("set_item_enabled", key, enabled)

func is_item_enabled(key: String) -> bool:
	var category: Node3D = _owner(key)
	return category.call("is_item_enabled", key) if category != null else true

## State of each item in the last frame: "drawn", "zero", "absent", "no source" or "off".
func item_states() -> Dictionary:
	var states: Dictionary = {}
	for category: Node3D in _categories:
		states.merge(category.call("item_states"))
	return states

## Formula rows of the last frame; empty while the formula panel is off.
func formula_rows() -> Array[Dictionary]:
	return _movement.call("formula_rows")

## Scale the panels use: the requested scale, reduced when needed to fit.
func effective_scale() -> float:
	return _shell.call("ui_scale")

func layout_fits() -> bool:
	return _shell.call("layout_fits")

## {"legend": [column rectangle], "formula": formula panel rectangle or empty}.
func panel_rects() -> Dictionary:
	var rects: Dictionary = _shell.call("panel_rects")
	var legend: Array[Rect2] = []
	if rects["column"].has_area():
		legend.append(rects["column"])
	return {"legend": legend, "formula": rects["extras"][0] if not rects["extras"].is_empty() else Rect2()}

## Screen size, in pixels, of a world label's text.
func estimated_label_size(text: String) -> Vector2:
	return _shell.call("estimated_label_size", text)

## Draws one frame; see categories/motion_category.gd for its shape.
func show_frame(frame: Dictionary) -> void:
	_shell.call("publish", "motion", frame)

func _owner(key: String) -> Node3D:
	for category: Node3D in _categories:
		if key in category.call("item_keys"):
			return category
	return null
