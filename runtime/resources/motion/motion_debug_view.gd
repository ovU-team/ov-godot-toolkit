class_name OVMotionDebugView
extends Node3D
## Draws the movement diagnostics recorded by the native motion classes.
##
## The view only reads values: show_frame() takes a frame built from
## OVMovementStep "diagnostics" (record_diagnostics = true),
## OVPredictionReplay.get_reconciliation_diagnostics() and
## OVPeerMotionContext.get_diagnostics(), and never recomputes movement.
## Every item in ITEMS stays in the legend. An item the native classes do not
## record is listed as "absent"; a frame without a source for it (for example
## no reconciliation in a single-player scene) lists it as "no source".
##
## Frame shape:
## {"tick": int, "local_id": String,
##  "actors": {id: {"position": Vector3, "diagnostics": {item: {"present", "value"}}}},
##  "reconciliation": {item: {"present", "value"}},  # optional
##  "peers": {id: {item: {"present", "value"}}}}      # optional
##
## A new movement system adds its drawing by recording the value natively,
## adding an ITEMS entry and handling its key in _draw_item().
##
## The formula panel (show_formulas, off by default) lists the original rules of
## OVMotionFormulas with the local actor's recorded values each tick.
##
## Text sizes scale with ui_scale, reduced when needed so the legend and the
## formula panel fit the viewport (see effective_scale()); panels never overlap
## and stay below reserved_top.
##
## Text sizes scale with ui_scale. Overlapping world labels are stacked in
## screen space when a Camera3D is current, and identical labels at one anchor
## are drawn once.

const Formulas = preload("motion_formulas.gd")

## Metres drawn per m/s of velocity and per m/s^2 of acceleration.
const VELOCITY_SCALE: float = 0.25
const ACCELERATION_SCALE: float = 0.04
## Per-tick displacements are magnified so a 0.2 m move stays visible.
const DISPLACEMENT_SCALE: float = 5.0

## World labels are fixed-size: their on-screen size is font size x pixel size x
## viewport height, so they follow the screen's pixel density without ui_scale.
const LABEL_FONT_SIZE: int = 15
const LABEL_PIXEL_SIZE: float = 0.001
## Text-line steps, nearest first, a label may move to clear panels and other labels.
const LABEL_SHIFTS: Array[int] = [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7, 8, -8, 9, -9, 10, -10, 11, -11, 12, -12]

const ITEMS: Array[Dictionary] = [
	{"key": "input_intent", "label": "Target velocity", "group": "Forces", "color": Color(1.0, 1.0, 1.0)},
	{"key": "run_speed_cap", "label": "Run speed cap (winning axis)", "group": "Forces", "color": Color(0.85, 0.85, 0.85)},
	{"key": "run_acceleration", "label": "Run acceleration and limit", "group": "Forces", "color": Color(0.2, 0.9, 0.3)},
	{"key": "air_control", "label": "Air control", "group": "Forces", "color": Color(0.4, 0.8, 1.0)},
	{"key": "resistance", "label": "Resistance and drag", "group": "Forces", "color": Color(1.0, 0.45, 0.1)},
	{"key": "gravity", "label": "Gravity", "group": "Forces", "color": Color(0.7, 0.3, 1.0)},
	{"key": "velocity", "label": "Velocity (measured, prepared)", "group": "Forces", "color": Color(1.0, 0.9, 0.1)},
	{"key": "ground_probe", "label": "Ground probe", "group": "Contact", "color": Color(0.6, 0.6, 0.6)},
	{"key": "contact_normal", "label": "Contact normal", "group": "Contact", "color": Color(0.1, 1.0, 1.0)},
	{"key": "support_normal", "label": "Support normal", "group": "Contact", "color": Color(0.1, 0.6, 1.0)},
	{"key": "step_up_probe", "label": "Step-up probe", "group": "Contact", "color": Color(0.9, 0.6, 0.9)},
	{"key": "ledge_probe", "label": "Ledge probe", "group": "Contact", "color": Color(0.9, 0.9, 0.6)},
	{"key": "collision_planes", "label": "Collision planes", "group": "Collision", "color": Color(1.0, 0.2, 0.2)},
	{"key": "slide_retries", "label": "Slide retries", "group": "Collision", "color": Color(1.0, 0.6, 0.6)},
	{"key": "player_contacts", "label": "Player-player contacts", "group": "Collision", "color": Color(1.0, 0.3, 0.8)},
	{"key": "colliding_object", "label": "Colliding object and contact point", "group": "Collision", "color": Color(1.0, 1.0, 0.5)},
	{"key": "clipped_move", "label": "Clipped move (requested, accepted)", "group": "Collision", "color": Color(0.5, 1.0, 0.5)},
	{"key": "collision_notifications", "label": "Collision notifications", "group": "Collision", "color": Color(1.0, 0.8, 0.4)},
	{"key": "predicted_position", "label": "Local predicted position", "group": "Multiplayer", "color": Color(1.0, 0.85, 0.2)},
	{"key": "authority_position", "label": "Authority position", "group": "Multiplayer", "color": Color(0.2, 0.9, 1.0)},
	{"key": "correction", "label": "Correction", "group": "Multiplayer", "color": Color(1.0, 0.25, 0.25)},
	{"key": "replayed_ticks", "label": "Replayed ticks", "group": "Multiplayer", "color": Color(0.9, 0.5, 1.0)},
	{"key": "peer_received", "label": "Peer last received state", "group": "Multiplayer", "color": Color(1.0, 0.4, 1.0)},
	{"key": "peer_extrapolated", "label": "Peer extrapolated position", "group": "Multiplayer", "color": Color(0.6, 0.4, 1.0)},
	{"key": "peer_prediction_ticks", "label": "Peer prediction ticks", "group": "Multiplayer", "color": Color(0.8, 0.8, 1.0)},
	{"key": "warp_path", "label": "Warp correction path", "group": "Multiplayer", "color": Color(0.4, 1.0, 0.8)},
	{"key": "jump_delay", "label": "Jump delay", "group": "Timers", "color": Color(0.9, 0.9, 0.9)},
	{"key": "edge_grace", "label": "Edge grace", "group": "Timers", "color": Color(0.9, 0.9, 0.9)},
	{"key": "landing_recover", "label": "Landing recover", "group": "Timers", "color": Color(0.9, 0.9, 0.9)},
]

## Groups that start a new legend column.
const LEGEND_COLUMN_BREAKS: Array[String] = ["Collision", "Multiplayer"]

## Smallest scale the layout shrinks to when the panels do not fit.
const MIN_FIT_SCALE: float = 0.3
const FIT_STEP: float = 0.1

## Text and layout scale requested. 0 follows the display (screen scale, or DPI
## against 96); set a fixed value, as the capture tool does, for reproducible
## images. The scale in use is effective_scale(), reduced to fit the viewport.
@export var ui_scale: float = 0.0:
	set(value):
		ui_scale = value
		if _legend_layer:
			_rebuild_ui()

## Height in pixels of a band at the top of the viewport the host keeps for its
## own HUD. The view draws no 2D panel or world label into it.
@export var reserved_top: float = 0.0:
	set(value):
		reserved_top = maxf(value, 0.0)
		if _legend_layer:
			_rebuild_ui()

## Shows the formula panel of the local actor's original movement rules.
@export var show_formulas: bool = false:
	set(value):
		show_formulas = value
		if _formula_layer:
			_formula_layer.visible = value
		if _formula_toggle:
			_formula_toggle.set_pressed_no_signal(value)
		if value and not _frame.is_empty():
			_update_formulas(_frame)
		elif not value:
			_formula_rows.clear()

## Shows the 2D legend with per-item toggles.
@export var show_legend: bool = true:
	set(value):
		show_legend = value
		if _legend_layer:
			_legend_layer.visible = value

var _mesh: ImmediateMesh = ImmediateMesh.new()
var _mesh_instance: MeshInstance3D = MeshInstance3D.new()
var _labels: Array[Label3D] = []
var _label_count: int = 0
var _enabled: Dictionary = {}
var _states: Dictionary = {}
var _values: Dictionary = {}
var _frame: Dictionary = {}
var _local_diagnostics: Dictionary = {}
var _legend_layer: CanvasLayer
var _legend_rows: Dictionary = {}
var _title: Label
var _formula_layer: CanvasLayer
var _formula_toggle: CheckBox
var _formula_widgets: Array[Dictionary] = []
var _formula_rows: Array[Dictionary] = []
var _panels: Array[Control] = []
var _placed: Array[Rect2] = []
var _placed_labels: Array[Dictionary] = []
var _fit_scale: float = 0.0
var _fit_queued: bool = false
var _fitted: bool = true
var _player_size: Vector3 = OVPlayerContacts.get_size()

func _ready() -> void:
	var material: StandardMaterial3D = StandardMaterial3D.new()
	material.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	material.vertex_color_use_as_albedo = true
	material.no_depth_test = true
	material.render_priority = 10
	_mesh_instance.mesh = _mesh
	_mesh_instance.material_override = material
	_mesh_instance.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_mesh_instance)
	for item: Dictionary in ITEMS:
		_enabled[item["key"]] = _enabled.get(item["key"], true)
	get_viewport().size_changed.connect(_queue_fit)
	_fit_ui()
	if not _frame.is_empty():
		show_frame(_frame)

## Keys of every drawable item, in legend order.
func item_keys() -> Array[String]:
	var keys: Array[String] = []
	for item: Dictionary in ITEMS:
		keys.append(item["key"])
	return keys

## Turns one item's drawing on or off; it stays listed in the legend.
func set_item_enabled(key: String, enabled: bool) -> void:
	_enabled[key] = enabled
	if _legend_rows.has(key):
		(_legend_rows[key]["toggle"] as CheckBox).set_pressed_no_signal(enabled)
	if not _frame.is_empty():
		show_frame(_frame)

func is_item_enabled(key: String) -> bool:
	return _enabled.get(key, true)

## Formula rows of the last frame as OVMotionFormulas.render_all() returns them;
## empty while the panel is off.
func formula_rows() -> Array[Dictionary]:
	return _formula_rows.duplicate()

## Scale the layout uses: ui_scale (or the display's), reduced until the panels fit.
func effective_scale() -> float:
	return _scale()

## Whether the last layout fitted the viewport at the smallest allowed scale.
func layout_fits() -> bool:
	return _fitted

## Screen rectangles of the legend panels and the formula panel, as laid out.
func panel_rects() -> Dictionary:
	var legend: Array[Rect2] = []
	var formula: Rect2 = Rect2()
	for panel: Control in _panels:
		if panel.get_parent() == _formula_layer:
			formula = Rect2(panel.position, panel.size)
		else:
			legend.append(Rect2(panel.position, panel.size))
	return {"legend": legend, "formula": formula}

## Font size or length in pixels for a base size, with the effective scale applied (minimum 8 for text).
func scaled(base: float) -> int:
	return maxi(int(roundf(base * _scale())), 1)

func _scale() -> float:
	if _fit_scale > 0.0:
		return _fit_scale
	return _requested_scale()

func _requested_scale() -> float:
	if ui_scale > 0.0:
		return ui_scale
	var scale: float = DisplayServer.screen_get_scale()
	if scale <= 1.0:
		scale = DisplayServer.screen_get_dpi() / 96.0
	return clampf(scale, 1.0, 4.0)

func _font(base: float) -> int:
	return maxi(scaled(base), 8)

## State of each item in the last frame: "drawn", "zero", "absent", "no source" or "off".
func item_states() -> Dictionary:
	return _states.duplicate()

## Draws one frame; see the class description for its shape.
func show_frame(frame: Dictionary) -> void:
	_frame = frame
	if not is_inside_tree():
		return
	_mesh.clear_surfaces()
	_label_count = 0
	_begin_label_layout()
	_states.clear()
	_values.clear()
	_local_diagnostics = {}
	_mesh.surface_begin(Mesh.PRIMITIVE_LINES)
	var local_id: String = frame.get("local_id", "local")
	var actors: Dictionary = frame.get("actors", {})
	for item: Dictionary in ITEMS:
		var key: String = item["key"]
		var state: String = _draw_item(key, item["color"], frame, actors, local_id)
		_states[key] = "off" if not is_item_enabled(key) and state == "drawn" else state
	_line(global_position, global_position, Color.TRANSPARENT)  # keeps the surface valid when nothing else was drawn
	_mesh.surface_end()
	for index: int in range(_label_count, _labels.size()):
		_labels[index].visible = false
	_update_legend(frame)
	_update_formulas(frame)

# Returns the item's state and draws it when enabled.
func _draw_item(key: String, color: Color, frame: Dictionary, actors: Dictionary, local_id: String) -> String:
	var draw: bool = is_item_enabled(key)
	match key:
		"input_intent", "run_acceleration", "air_control", "gravity", "velocity", "resistance":
			return _draw_forces(key, color, actors, local_id, draw)
		"run_speed_cap":
			return _for_actors(actors, local_id, ["run_speed", "run_speed_axis"], func(position: Vector3, d: Dictionary) -> bool:
				var speed: float = _value(d, "run_speed", 0.0)
				if speed <= 0.0:
					return false
				if draw:
					var base: Vector3 = position + Vector3(0, _player_size.y * 0.5, 0)
					_ring(base, speed * VELOCITY_SCALE, color.darkened(0.3))
					_label(base + Vector3(0, -0.12, speed * VELOCITY_SCALE), "cap %s %s" % [Formulas.fixed(speed, 2), _value(d, "run_speed_axis", "")], color)
				return true)
		"ground_probe":
			return _for_actors(actors, local_id, ["ground_probe_origin", "ground_probe_end", "ground_probe_hit"], func(position: Vector3, d: Dictionary) -> bool:
				var origin: Vector3 = _value(d, "ground_probe_origin")
				var end: Vector3 = _value(d, "ground_probe_end")
				var hit: Vector3 = _value(d, "ground_probe_hit")
				if draw:
					_line(origin + Vector3(0, 0.25, 0), end, color)
					_cross(hit, 0.15, color)
					_label(hit + Vector3(0.2, 0.05, 0), "probe " + ("hit" if _value(d, "static_grounded", false) else "miss"), color)
				return true)
		"contact_normal", "support_normal":
			return _for_actors(actors, local_id, [key], func(position: Vector3, d: Dictionary) -> bool:
				var normal: Vector3 = _value(d, key)
				if normal == Vector3.ZERO:
					return false
				if draw:
					var base: Vector3 = position + (Vector3(0.12, 0, 0) if key == "support_normal" else Vector3.ZERO)
					_arrow(base, base + normal * 0.8, color)
					var support: String = _value(d, "support_id", "")
					_label(base + normal * 0.85, ("support " + (support if support != "" else "static")) if key == "support_normal" else "contact n", color)
				return true)
		"step_up_probe", "ledge_probe":
			return _for_actors(actors, local_id, [key], func(position: Vector3, d: Dictionary) -> bool:
				if draw:
					_arrow(position, _value(d, key), color)
				return true)
		"collision_planes", "slide_retries", "colliding_object":
			return _draw_static(key, color, actors, local_id, draw)
		"player_contacts":
			return _for_actors(actors, local_id, ["player_contacts"], func(_position: Vector3, d: Dictionary) -> bool:
				var contacts: Array = _value(d, "player_contacts", [])
				for contact: Dictionary in contacts:
					if draw:
						_plane(contact["point"], contact["normal"], 0.35, color)
						_arrow(contact["point"], contact["point"] + Vector3(contact["normal"]) * 0.6, color)
						_label(Vector3(contact["point"]) + Vector3(contact["normal"]) * 0.7, "contact " + str(contact["other"]), color)
				return not contacts.is_empty())
		"clipped_move":
			return _for_actors(actors, local_id, ["requested_motion", "clipped_motion"], func(position: Vector3, d: Dictionary) -> bool:
				var requested: Vector3 = _value(d, "requested_motion")
				var accepted: Vector3 = _value(d, "clipped_motion")
				if draw:
					var base: Vector3 = position + Vector3(0, 0.05, 0)
					_arrow(base, base + requested * DISPLACEMENT_SCALE, color.darkened(0.5))
					_arrow(base, base + accepted * DISPLACEMENT_SCALE, color)
					var segments: Array = _value(d, "segments", [])
					for segment: Dictionary in segments:
						_line(Vector3(segment["from"]) + Vector3(0, 0.02, 0), Vector3(segment["to"]) + Vector3(0, 0.02, 0), color)
						if segment["event"]:
							_cross(segment["to"], 0.06, color)
					if not requested.is_equal_approx(accepted):
						_label(base + requested * DISPLACEMENT_SCALE, "clipped", color)
				return requested != Vector3.ZERO or accepted != Vector3.ZERO)
		"collision_notifications", "jump_delay", "edge_grace", "landing_recover":
			return _for_actors(actors, local_id, [key], func(position: Vector3, d: Dictionary) -> bool:
				var value: Variant = _value(d, key)
				if draw:
					_label(position + Vector3(0, _player_size.y + 0.3, 0), "%s %s" % [key, str(value)], color)
				return true)
		"predicted_position", "authority_position", "correction", "replayed_ticks":
			return _draw_reconciliation(key, color, frame, draw)
		"peer_received", "peer_extrapolated", "peer_prediction_ticks", "warp_path":
			return _draw_peers(key, color, frame, draw)
	return "absent"

func _draw_forces(key: String, color: Color, actors: Dictionary, local_id: String, draw: bool) -> String:
	var sources: Array = {"input_intent": ["input_intent"], "run_acceleration": ["run_acceleration"],
		"air_control": ["air_control"], "gravity": ["gravity"], "velocity": ["velocity", "prepared_velocity"],
		"resistance": ["planar_drag", "vertical_drag"]}[key]
	return _for_actors(actors, local_id, sources, func(position: Vector3, d: Dictionary) -> bool:
		var base: Vector3 = position + Vector3(0, _player_size.y * 0.5, 0)
		var vector: Vector3
		var scale: float = ACCELERATION_SCALE
		match key:
			"input_intent":
				vector = _value(d, key)
				scale = VELOCITY_SCALE
			"run_acceleration":
				# Drawn below the target arrow, which it parallels while accelerating.
				base.y -= _player_size.y * 0.3
				vector = _value(d, key)
				var limit: float = _value(d, "run_acceleration_limit", 0.0)
				if draw and limit > 0.0 and bool(_value(d, "rooted", false)):
					_ring(base, limit * scale, color.darkened(0.55))
			"velocity":
				vector = _value(d, key)
				scale = VELOCITY_SCALE
				if draw:
					_arrow(base + Vector3(0, 0.1, 0), base + Vector3(0, 0.1, 0) + Vector3(_value(d, "prepared_velocity")) * scale, color.darkened(0.45))
			"gravity":
				vector = Vector3(0, float(_value(d, key, 0.0)), 0)
			"resistance":
				vector = Vector3(_value(d, "planar_drag")) + Vector3(0, float(_value(d, "vertical_drag", 0.0)), 0)
			_:
				vector = _value(d, key)
		if vector == Vector3.ZERO:
			return false
		if draw:
			_arrow(base, base + vector * scale, color)
			_label(base + vector * scale, _force_label(key, vector, d), color)
		return true)

## Arrow tip text; target and run acceleration also show their magnitude and limit.
func _force_label(key: String, vector: Vector3, d: Dictionary) -> String:
	match key:
		"input_intent":
			return "target %s m/s" % Formulas.fixed(vector.length(), 2)
		"run_acceleration":
			return "run accel " + _run_acceleration_text(d)
	return _short(key)

func _run_acceleration_text(d: Dictionary) -> String:
	var magnitude: float = Vector3(_value(d, "run_acceleration")).length()
	if not d.get("run_acceleration_limit", {}).get("present", false):
		return "%s m/s2" % Formulas.fixed(magnitude, 1)
	var limit: float = _value(d, "run_acceleration_limit", 0.0)
	return "%s / %s m/s2%s" % [Formulas.fixed(magnitude, 1), Formulas.fixed(limit, 1), "  clamped" if magnitude >= limit - 0.001 else ""]

func _draw_static(key: String, color: Color, actors: Dictionary, local_id: String, draw: bool) -> String:
	return _for_actors(actors, local_id, ["static_collisions"], func(_position: Vector3, d: Dictionary) -> bool:
		var collisions: Array = _value(d, "static_collisions", [])
		for collision: Dictionary in collisions:
			for query: Dictionary in collision["queries"]:
				var origin: Vector3 = query["origin"]
				var normal: Vector3 = query["normal"]
				var centre: Vector3 = origin + Vector3(0, _player_size.y * 0.5, 0)
				if not draw:
					continue
				match key:
					"collision_planes":
						if query["blocked"] and normal != Vector3.ZERO:
							var point: Vector3 = centre - normal * _player_size.x * 0.5
							_plane(point, normal, 0.5, color)
							_arrow(point, point + normal * 0.5, color)
					"slide_retries":
						var axis_name: String = "direct" if int(query["axis"]) < 0 else ["x", "y", "z"][int(query["axis"])]
						var end: Vector3 = origin + Vector3(query["displacement"]) * DISPLACEMENT_SCALE
						_arrow(origin + Vector3(0, 0.1, 0), end + Vector3(0, 0.1, 0), color if query["blocked"] else Color(0.4, 1.0, 0.4))
						if query["blocked"]:
							_label(end + Vector3(0, 0.2, 0), "retry " + axis_name + " blocked", color)
					"colliding_object":
						if query["blocked"] and int(query["axis"]) < 0:
							var point: Vector3 = centre - normal * _player_size.x * 0.5
							_cross(point, 0.12, color)
							var collider: String = query["collider"] if query["collider"] != "" else "unknown"
							_label(point + Vector3(0, 0.45, 0), "%s (%s)" % [collider, query["error"]], color)
		return not collisions.is_empty())

func _draw_reconciliation(key: String, color: Color, frame: Dictionary, draw: bool) -> String:
	if not frame.has("reconciliation"):
		return "no source"
	var r: Dictionary = frame["reconciliation"]
	var source_key: String = {"predicted_position": "predicted_position", "authority_position": "authority_position",
		"correction": "correction", "replayed_ticks": "replayed_ticks"}[key]
	if not r.get(source_key, {}).get("present", false):
		return "absent"
	var value: Variant = r[source_key]["value"]
	_values[key] = value
	match key:
		"predicted_position", "authority_position":
			if draw:
				_box(value, color)
				_label(Vector3(value) + Vector3(0, _player_size.y + (0.15 if key == "predicted_position" else 0.4), 0), "predicted" if key == "predicted_position" else "authority @%d" % int(r["state_tick"]["value"]), color)
			return "drawn"
		"correction":
			var predicted: Vector3 = r["predicted_position"]["value"]
			if Vector3(value) == Vector3.ZERO:
				return "zero"
			if draw:
				var base: Vector3 = predicted + Vector3(0, _player_size.y * 0.5, 0)
				_arrow(base, base + Vector3(value), color)
				_label(base + Vector3(value) + Vector3(0, 0.2, 0), "correction %s m" % Formulas.fixed(Vector3(value).length(), 3), color)
			return "drawn"
		"replayed_ticks":
			var path: Array = r.get("replay_path", {}).get("value", [])
			if draw:
				for index: int in range(1, path.size()):
					_line(Vector3(path[index - 1]) + Vector3(0, 0.03, 0), Vector3(path[index]) + Vector3(0, 0.03, 0), color)
					_cross(path[index], 0.05, color)
				if not path.is_empty():
					_label(Vector3(path[-1]) + Vector3(0, -0.2, 0), "replayed %d" % int(value), color)
			return "drawn" if int(value) > 0 else "zero"
	return "absent"

func _draw_peers(key: String, color: Color, frame: Dictionary, draw: bool) -> String:
	if not frame.has("peers"):
		return "no source"
	var peers: Dictionary = frame["peers"]
	var state: String = "absent"
	for id: String in peers:
		var p: Dictionary = peers[id]
		var source_key: String = {"peer_received": "received_position", "peer_extrapolated": "extrapolated_position",
			"peer_prediction_ticks": "prediction_ticks", "warp_path": "warp_path"}[key]
		if not p.get(source_key, {}).get("present", false):
			continue
		var value: Variant = p[source_key]["value"]
		_values[key] = value
		state = "drawn"
		if not draw:
			continue
		match key:
			"peer_received":
				_box(value, color)
				if p.get("received_velocity", {}).get("present", false):
					var base: Vector3 = Vector3(value) + Vector3(0, _player_size.y, 0)
					_arrow(base, base + Vector3(p["received_velocity"]["value"]) * VELOCITY_SCALE, color)
				_label(Vector3(value) + Vector3(0, _player_size.y + 0.15, 0), "%s received @%d" % [id, int(p["received_tick"]["value"])], color)
			"peer_extrapolated":
				_box(value, color)
				_line(p["received_position"]["value"], value, color)
			"peer_prediction_ticks":
				_label(Vector3(p["extrapolated_position"]["value"]) + Vector3(0, _player_size.y + 0.4, 0), "prediction %s ticks" % Formulas.fixed(float(value), 2), color)
			"warp_path":
				var path: Array = value
				for index: int in range(1, path.size()):
					_line(path[index - 1], path[index], color)
	return state

# Applies fn(position, diagnostics) to every actor that recorded all `sources`.
# fn returns whether the value was non-zero; the local actor's value is shown in the legend.
func _for_actors(actors: Dictionary, local_id: String, sources: Array, fn: Callable) -> String:
	if actors.is_empty():
		return "no source"
	var state: String = "absent"
	for id: String in actors:
		var actor: Dictionary = actors[id]
		var d: Dictionary = actor.get("diagnostics", {})
		var present: bool = true
		for source: String in sources:
			present = present and d.get(source, {}).get("present", false)
		if not present:
			continue
		if state == "absent":
			state = "zero"
		if id == local_id:
			_values[sources[0]] = d[sources[0]]["value"]
			_local_diagnostics = d
		if fn.call(Vector3(actor.get("position", Vector3.ZERO)), d):
			state = "drawn"
	return state

func _value(d: Dictionary, key: String, fallback: Variant = Vector3.ZERO) -> Variant:
	var entry: Dictionary = d.get(key, {})
	return entry["value"] if entry.get("present", false) else fallback

func _short(key: String) -> String:
	return {"input_intent": "intent", "run_acceleration": "run accel", "air_control": "air control",
		"gravity": "gravity", "velocity": "velocity", "resistance": "drag"}.get(key, key)

func _line(from: Vector3, to: Vector3, color: Color) -> void:
	_mesh.surface_set_color(color)
	_mesh.surface_add_vertex(from - global_position)
	_mesh.surface_set_color(color)
	_mesh.surface_add_vertex(to - global_position)

func _arrow(from: Vector3, to: Vector3, color: Color) -> void:
	_line(from, to, color)
	var direction: Vector3 = to - from
	var length: float = direction.length()
	if length < 0.0001:
		return
	direction /= length
	var side: Vector3 = direction.cross(Vector3.UP if absf(direction.y) < 0.9 else Vector3.RIGHT).normalized()
	var head: float = minf(0.15, length * 0.35)
	_line(to, to - direction * head + side * head * 0.5, color)
	_line(to, to - direction * head - side * head * 0.5, color)

func _ring(centre: Vector3, radius: float, color: Color) -> void:
	var segments: int = 32
	for index: int in segments:
		var a: float = TAU * index / segments
		var b: float = TAU * (index + 1) / segments
		_line(centre + Vector3(cos(a), 0, sin(a)) * radius, centre + Vector3(cos(b), 0, sin(b)) * radius, color)

func _cross(point: Vector3, size: float, color: Color) -> void:
	_line(point - Vector3(size, 0, 0), point + Vector3(size, 0, 0), color)
	_line(point - Vector3(0, size, 0), point + Vector3(0, size, 0), color)
	_line(point - Vector3(0, 0, size), point + Vector3(0, 0, size), color)

func _plane(point: Vector3, normal: Vector3, half: float, color: Color) -> void:
	var tangent: Vector3 = normal.cross(Vector3.UP if absf(normal.y) < 0.9 else Vector3.RIGHT).normalized() * half
	var bitangent: Vector3 = normal.cross(tangent).normalized() * half
	var corners: Array[Vector3] = [point + tangent + bitangent, point - tangent + bitangent, point - tangent - bitangent, point + tangent - bitangent]
	for index: int in 4:
		_line(corners[index], corners[(index + 1) % 4], color)
	_line(corners[0], corners[2], color)
	_line(corners[1], corners[3], color)

func _box(feet: Vector3, color: Color) -> void:
	var half: Vector3 = Vector3(_player_size.x * 0.5, 0, _player_size.z * 0.5)
	var low: Vector3 = feet - half
	var high: Vector3 = feet + half + Vector3(0, _player_size.y, 0)
	var corners: Array[Vector3] = []
	for index: int in 8:
		corners.append(Vector3(high.x if index & 1 else low.x, high.y if index & 2 else low.y, high.z if index & 4 else low.z))
	for edge: Array in [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]]:
		_line(corners[edge[0]], corners[edge[1]], color)

func _label(position: Vector3, text: String, color: Color) -> void:
	var placed: Variant = _place_label(position, text)
	if placed == null:
		return
	position = placed
	if _label_count == _labels.size():
		var created: Label3D = Label3D.new()
		created.billboard = BaseMaterial3D.BILLBOARD_ENABLED
		created.no_depth_test = true
		created.fixed_size = true
		created.pixel_size = LABEL_PIXEL_SIZE
		created.font_size = LABEL_FONT_SIZE
		created.outline_size = 4
		created.render_priority = 20
		created.outline_render_priority = 19
		add_child(created)
		_labels.append(created)
	var label: Label3D = _labels[_label_count]
	_label_count += 1
	label.visible = true
	label.text = text
	label.modulate = color
	label.global_position = position

## Screen rectangle size, in pixels, a world label's text occupies (an estimate).
func estimated_label_size(text: String) -> Vector2:
	var font: float = LABEL_FONT_SIZE * LABEL_PIXEL_SIZE * get_viewport().get_visible_rect().size.y
	return Vector2(text.length() * font * 0.55 + font * 0.5, font * 1.2)

func _begin_label_layout() -> void:
	_placed.clear()
	_placed_labels.clear()
	if not is_inside_tree():
		return
	if reserved_top > 0.0:
		_placed.append(Rect2(Vector2.ZERO, Vector2(get_viewport().get_visible_rect().size.x, reserved_top)))
	for panel: Control in _panels:
		if panel.is_visible_in_tree():
			_placed.append(panel.get_global_rect())

# World position for a label, or null when the same text is already drawn at this
# anchor. With a current camera, a label whose screen rectangle meets an earlier
# label or a panel moves down (then up) in steps of one text line.
func _place_label(position: Vector3, text: String) -> Variant:
	var camera: Camera3D = get_viewport().get_camera_3d() if is_inside_tree() else null
	if camera == null or camera.is_position_behind(position):
		for other: Dictionary in _placed_labels:
			if other["text"] == text and Vector3(other["anchor"]).distance_to(position) < 0.05:
				return null
		_placed_labels.append({"text": text, "anchor": position})
		return position
	var screen: Vector2 = camera.unproject_position(position)
	var size: Vector2 = estimated_label_size(text)
	for other: Dictionary in _placed_labels:
		if other["text"] == text and Vector2(other["anchor"]).distance_to(screen) < size.y:
			return null
	var shift: int = 0
	var rect: Rect2 = Rect2(screen - size * 0.5, size)
	for attempt: int in LABEL_SHIFTS:
		rect = Rect2(screen + Vector2(0, attempt * size.y) - size * 0.5, size)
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

func _build_legend() -> void:
	_legend_layer = CanvasLayer.new()
	_legend_layer.layer = 10
	_legend_layer.visible = show_legend
	add_child(_legend_layer)
	_panels.clear()
	var columns: Node = _legend_layer
	var value_width: float = _legend_value_width()
	var rows: VBoxContainer
	var group: String = ""
	for item: Dictionary in ITEMS:
		if item["group"] != group:
			if rows == null or item["group"] in LEGEND_COLUMN_BREAKS:
				rows = _legend_column(columns)
				if _title == null:
					_title = Label.new()
					_title.add_theme_font_size_override("font_size", _font(12))
					_title.clip_text = true
					rows.add_child(_title)
					_formula_toggle = CheckBox.new()
					_formula_toggle.text = "Formula panel"
					_formula_toggle.button_pressed = show_formulas
					_formula_toggle.focus_mode = Control.FOCUS_NONE
					_formula_toggle.add_theme_font_size_override("font_size", _font(10))
					_formula_toggle.add_theme_constant_override("h_separation", scaled(2))
					_formula_toggle.toggled.connect(func(on: bool) -> void: show_formulas = on)
					rows.add_child(_formula_toggle)
			group = item["group"]
			var header: Label = Label.new()
			header.text = group
			header.add_theme_font_size_override("font_size", _font(11))
			header.add_theme_color_override("font_color", Color(0.75, 0.75, 0.75))
			rows.add_child(header)
		var row: HBoxContainer = HBoxContainer.new()
		row.add_theme_constant_override("separation", scaled(3))
		var swatch: ColorRect = ColorRect.new()
		swatch.color = item["color"]
		swatch.custom_minimum_size = Vector2(9, 9) * _scale()
		swatch.size_flags_vertical = Control.SIZE_SHRINK_CENTER
		row.add_child(swatch)
		var toggle: CheckBox = CheckBox.new()
		toggle.text = item["label"]
		toggle.button_pressed = is_item_enabled(item["key"])
		toggle.focus_mode = Control.FOCUS_NONE
		toggle.add_theme_font_size_override("font_size", _font(10))
		toggle.add_theme_constant_override("h_separation", scaled(2))
		toggle.custom_minimum_size = Vector2(205, 0) * _scale()
		toggle.toggled.connect(set_item_enabled.bind(item["key"]))
		row.add_child(toggle)
		var value: Label = Label.new()
		value.add_theme_font_size_override("font_size", _font(10))
		value.custom_minimum_size = Vector2(value_width, 0)
		value.clip_text = true
		row.add_child(value)
		rows.add_child(row)
		_legend_rows[item["key"]] = {"toggle": toggle, "value": value}
	_build_formula_panel()

# Fixed width of a legend value, wide enough for the longest value text so a
# column keeps its size from tick to tick.
func _legend_value_width() -> float:
	var label: Label = Label.new()
	var font: Font = label.get_theme_font("font")
	label.free()
	var widest: float = 170.0 * _scale()
	for sample: String in ["drawn  -00.00 m/s (-00.00, -00.00, -00.00)", "drawn  -00.00 m/s forward_side", "drawn  -00.0 / -00.0 m/s2  clamped", "drawn  00 collisions, 00 queries"]:
		widest = maxf(widest, font.get_string_size(sample, HORIZONTAL_ALIGNMENT_LEFT, -1, _font(10)).x)
	return ceilf(widest)

func _legend_column(columns: Node) -> VBoxContainer:
	var panel: PanelContainer = PanelContainer.new()
	var style: StyleBoxFlat = StyleBoxFlat.new()
	style.bg_color = Color(0, 0, 0, 0.72)
	style.set_content_margin_all(5.0 * _scale())
	panel.add_theme_stylebox_override("panel", style)
	columns.add_child(panel)
	_panels.append(panel)
	var rows: VBoxContainer = VBoxContainer.new()
	rows.add_theme_constant_override("separation", -roundi(_font(10) * 0.4))
	panel.add_child(rows)
	return rows

# The panel's widgets are created for each entry's template lines once; _update_formulas() fills them.
func _build_formula_panel() -> void:
	_formula_layer = CanvasLayer.new()
	_formula_layer.layer = 11
	_formula_layer.visible = show_formulas
	add_child(_formula_layer)
	var panel: PanelContainer = PanelContainer.new()
	var style: StyleBoxFlat = StyleBoxFlat.new()
	style.bg_color = Color(0, 0, 0, 0.78)
	style.set_content_margin_all(6.0 * _scale())
	panel.add_theme_stylebox_override("panel", style)
	_formula_layer.add_child(panel)
	_panels.append(panel)
	var rows: VBoxContainer = VBoxContainer.new()
	rows.add_theme_constant_override("separation", scaled(1))
	panel.add_child(rows)
	_formula_widgets.clear()
	for entry: Dictionary in Formulas.ENTRIES:
		var heading: Label = Label.new()
		heading.add_theme_font_size_override("font_size", _font(11))
		heading.add_theme_color_override("font_color", Color(0.6, 0.85, 1.0))
		heading.text = "%s  %s    2015 client %s" % [entry["unb"], entry["title"], entry["address"]]
		rows.add_child(heading)
		var lines: Array[Label] = []
		for index: int in maxi(entry["lines"].size(), 1):
			var line: Label = Label.new()
			line.add_theme_font_size_override("font_size", _font(11))
			line.clip_text = true
			if index < entry["lines"].size():
				line.custom_minimum_size.x = ceilf(line.get_theme_font("font").get_string_size(Formulas.widest_text(entry["lines"][index]), HORIZONTAL_ALIGNMENT_LEFT, -1, _font(11)).x)
			rows.add_child(line)
			lines.append(line)
		_formula_widgets.append({"heading": heading, "lines": lines})
	_fitted = _place_panels()

func _update_formulas(frame: Dictionary) -> void:
	_formula_rows.clear()
	if not show_formulas or _formula_widgets.is_empty():
		return
	var local: Dictionary = frame.get("actors", {}).get(frame.get("local_id", "local"), {})
	_formula_rows = Formulas.render_all(local.get("diagnostics", {}))
	for index: int in _formula_rows.size():
		var row: Dictionary = _formula_rows[index]
		var lines: Array = _formula_widgets[index]["lines"]
		for line_index: int in lines.size():
			var label: Label = lines[line_index]
			if row["applicable"]:
				label.text = row["lines"][line_index]
				label.add_theme_color_override("font_color", Color(1, 1, 1))
			else:
				label.text = "no raw move input this tick" if line_index == 0 else ""
				label.add_theme_color_override("font_color", Color(0.6, 0.6, 0.6))
			label.visible = line_index == 0 or row["applicable"]

# Rebuilds the 2D layers after ui_scale, reserved_top or the viewport changes.
func _rebuild_ui() -> void:
	_fit_ui()
	if not _frame.is_empty():
		show_frame(_frame)

func _queue_fit() -> void:
	if _fit_queued or _legend_layer == null:
		return
	_fit_queued = true
	_fit_deferred.call_deferred()

func _fit_deferred() -> void:
	_fit_queued = false
	if _legend_layer != null and is_inside_tree():
		_rebuild_ui()

# Builds the panels at the requested scale and steps the scale down until
# _place_panels() finds room for every panel.
func _fit_ui() -> void:
	var scale: float = _requested_scale()
	while true:
		if _legend_layer != null:
			_legend_layer.free()
			_formula_layer.free()
		_legend_rows.clear()
		_title = null
		_formula_toggle = null
		_formula_widgets.clear()
		_fit_scale = scale
		_build_legend()
		if _fitted or scale <= MIN_FIT_SCALE:
			return
		scale = maxf(scale - FIT_STEP, MIN_FIT_SCALE)

# Positions the panels inside the viewport below reserved_top. Legend panels go,
# in order, to the topmost then leftmost free spot beside or below a placed
# panel, which wraps them to further rows and fills space under a short column.
# The formula panel takes a bottom corner when free, else the same kind of spot.
# False when a panel does not fit.
func _place_panels() -> bool:
	var viewport_size: Vector2 = get_viewport().get_visible_rect().size
	var gap: float = float(scaled(6))
	var area: Rect2 = Rect2(Vector2(gap, reserved_top + gap), viewport_size - Vector2(gap * 2.0, reserved_top + gap * 2.0))
	var placed: Array[Rect2] = []
	var fits: bool = true
	for panel: Control in _panels:
		var size: Vector2 = panel.get_combined_minimum_size()
		var preferred: Array[Vector2] = []
		if panel.get_parent() == _formula_layer:
			preferred = [Vector2(area.position.x, area.end.y - size.y), Vector2(area.end.x - size.x, area.end.y - size.y)]
		var spot: Variant = _free_spot(area, placed, size, gap, preferred)
		panel.size = size
		panel.position = spot if spot != null else area.position
		fits = fits and spot != null
		placed.append(Rect2(panel.position, size))
	return fits

func _free_spot(area: Rect2, placed: Array[Rect2], size: Vector2, gap: float, preferred: Array[Vector2]) -> Variant:
	var candidates: Array[Vector2] = preferred.duplicate()
	var generic: Array[Vector2] = [area.position]
	for rect: Rect2 in placed:
		generic.append(Vector2(rect.end.x + gap, rect.position.y))
		generic.append(Vector2(rect.position.x, rect.end.y + gap))
		generic.append(Vector2(area.position.x, rect.end.y + gap))
	generic.sort_custom(func(a: Vector2, b: Vector2) -> bool: return a.y < b.y or (a.y == b.y and a.x < b.x))
	candidates.append_array(generic)
	for candidate: Vector2 in candidates:
		var rect: Rect2 = Rect2(candidate, size)
		if not area.grow(0.01).encloses(rect):
			continue
		var clear: bool = true
		for other: Rect2 in placed:
			clear = clear and not other.grow(gap * 0.5).intersects(rect)
		if clear:
			return candidate
	return null

func _update_legend(frame: Dictionary) -> void:
	if _legend_rows.is_empty():
		return
	_title.text = "Motion debug  %s  tick %d" % [str(frame.get("scenario", "")), int(frame.get("tick", 0))]
	for item: Dictionary in ITEMS:
		var key: String = item["key"]
		var row: Dictionary = _legend_rows[key]
		var state: String = _states.get(key, "absent")
		var text: String = state
		if state in ["drawn", "zero", "off"]:
			text = state + "  " + _format(_legend_value(key))
		var label: Label = row["value"]
		label.text = text
		label.add_theme_color_override("font_color", Color(1.0, 0.45, 0.45) if state == "absent" else (Color(0.6, 0.6, 0.6) if state != "drawn" else Color(1, 1, 1)))

func _legend_value(key: String) -> Variant:
	var source: String = {"resistance": "planar_drag", "ground_probe": "ground_probe_origin",
		"collision_planes": "static_collisions", "slide_retries": "static_collisions",
		"colliding_object": "static_collisions", "clipped_move": "requested_motion"}.get(key, key)
	match key:
		"input_intent":
			var target: Vector3 = _values.get("input_intent", Vector3.ZERO)
			return "%s m/s %s" % [Formulas.fixed(target.length(), 2), _format(target)]
		"run_speed_cap":
			return "%s m/s %s" % [Formulas.fixed(float(_values.get("run_speed", 0.0)), 2), _value(_local_diagnostics, "run_speed_axis", "")]
		"run_acceleration":
			return _run_acceleration_text(_local_diagnostics)
	var value: Variant = _values.get(source, _values.get(key, null))
	if value is Array:
		if source == "static_collisions":
			var retries: int = 0
			for collision: Dictionary in value:
				retries += collision["queries"].size()
			return "%d collisions, %d queries" % [value.size(), retries]
		return "%d" % value.size()
	return value

func _format(value: Variant) -> String:
	if value is Vector3:
		return "(%s, %s, %s)" % [Formulas.fixed(value.x, 2), Formulas.fixed(value.y, 2), Formulas.fixed(value.z, 2)]
	if value is float:
		return Formulas.fixed(value, 3)
	if value == null:
		return ""
	return str(value)
