extends "../debug_category.gd"
## Base of the Movement, Collision and Network categories: draws the movement
## diagnostics recorded by the native motion classes.
##
## The category only reads values. It consumes "motion" frames built from
## OVMovementStep "diagnostics" (record_diagnostics = true),
## OVPredictionReplay.get_reconciliation_diagnostics() and
## OVPeerMotionContext.get_diagnostics(), and never recomputes movement.
## Every item of its groups stays listed. An item the native classes do not
## record shows "absent"; a frame without a source for it (no reconciliation in
## a single-player scene) shows "no source".
##
## Frame shape:
## {"tick": int, "local_id": String, "scenario": String (optional),
##  "actors": {id: {"position": Vector3, "diagnostics": {item: {"present", "value"}}}},
##  "reconciliation": {item: {"present", "value"}},  # optional
##  "peers": {id: {item: {"present", "value"}}}}      # optional
##
## A new movement item records its value natively, adds an ITEMS entry with its
## category and handles its key in _draw_item().

const Formulas = preload("../../motion/motion_formulas.gd")

## Metres drawn per m/s of velocity and per m/s^2 of acceleration.
const VELOCITY_SCALE: float = 0.25
const ACCELERATION_SCALE: float = 0.04
## Per-tick displacements are magnified so a 0.2 m move stays visible.
const DISPLACEMENT_SCALE: float = 5.0

const ITEMS: Array[Dictionary] = [
	{"key": "input_intent", "label": "Target velocity", "category": "movement", "color": Color(1.0, 1.0, 1.0)},
	{"key": "run_speed_cap", "label": "Speed cap", "category": "movement", "color": Color(0.85, 0.85, 0.85)},
	{"key": "run_acceleration", "label": "Acceleration", "category": "movement", "color": Color(0.2, 0.9, 0.3)},
	{"key": "air_control", "label": "Air control", "category": "movement", "color": Color(0.4, 0.8, 1.0)},
	{"key": "resistance", "label": "Drag", "category": "movement", "color": Color(1.0, 0.45, 0.1)},
	{"key": "gravity", "label": "Gravity", "category": "movement", "color": Color(0.7, 0.3, 1.0)},
	{"key": "velocity", "label": "Velocity", "category": "movement", "color": Color(1.0, 0.9, 0.1)},
	{"key": "ground_probe", "label": "Ground probe", "category": "movement", "color": Color(0.6, 0.6, 0.6)},
	{"key": "contact_normal", "label": "Contact normal", "category": "movement", "color": Color(0.1, 1.0, 1.0)},
	{"key": "support_normal", "label": "Support normal", "category": "movement", "color": Color(0.1, 0.6, 1.0)},
	{"key": "step_up_probe", "label": "Step-up probe", "category": "movement", "color": Color(0.9, 0.6, 0.9)},
	{"key": "ledge_probe", "label": "Ledge probe", "category": "movement", "color": Color(0.9, 0.9, 0.6)},
	{"key": "jump_delay", "label": "Jump delay", "category": "movement", "color": Color(0.9, 0.9, 0.9)},
	{"key": "edge_grace", "label": "Edge grace", "category": "movement", "color": Color(0.9, 0.9, 0.9)},
	{"key": "landing_recover", "label": "Landing recover", "category": "movement", "color": Color(0.9, 0.9, 0.9)},
	{"key": "collision_planes", "label": "Collision planes", "category": "collision", "color": Color(1.0, 0.2, 0.2)},
	{"key": "slide_retries", "label": "Slide retries", "category": "collision", "color": Color(1.0, 0.6, 0.6)},
	{"key": "player_contacts", "label": "Player contacts", "category": "collision", "color": Color(1.0, 0.3, 0.8)},
	{"key": "colliding_object", "label": "Colliding object", "category": "collision", "color": Color(1.0, 1.0, 0.5)},
	{"key": "clipped_move", "label": "Clipped move", "category": "collision", "color": Color(0.5, 1.0, 0.5)},
	{"key": "collision_notifications", "label": "Notifications", "category": "collision", "color": Color(1.0, 0.8, 0.4)},
	{"key": "predicted_position", "label": "Predicted position", "category": "network", "color": Color(1.0, 0.85, 0.2)},
	{"key": "authority_position", "label": "Authority position", "category": "network", "color": Color(0.2, 0.9, 1.0)},
	{"key": "correction", "label": "Correction", "category": "network", "color": Color(1.0, 0.25, 0.25)},
	{"key": "replayed_ticks", "label": "Replayed ticks", "category": "network", "color": Color(0.9, 0.5, 1.0)},
	{"key": "peer_received", "label": "Peer received", "category": "network", "color": Color(1.0, 0.4, 1.0)},
	{"key": "peer_extrapolated", "label": "Peer extrapolated", "category": "network", "color": Color(0.6, 0.4, 1.0)},
	{"key": "peer_prediction_ticks", "label": "Peer prediction", "category": "network", "color": Color(0.8, 0.8, 1.0)},
	{"key": "warp_path", "label": "Warp path", "category": "network", "color": Color(0.4, 1.0, 0.8)},
]

var _frame: Dictionary = {}
var _states: Dictionary = {}
var _item_values: Dictionary = {}
var _local_diagnostics: Dictionary = {}
var _player_size: Vector3 = OVPlayerContacts.get_size()

func rows() -> Array[Dictionary]:
	var defined: Array[Dictionary] = []
	for item: Dictionary in ITEMS:
		if item["category"] == id:
			defined.append({"key": item["key"], "label": item["label"], "color": item["color"]})
	return defined

func value_sample() -> String:
	return "0.00 m/s  -00.00, -00.00, -00.00"

func topics() -> PackedStringArray:
	return PackedStringArray(["motion"])

func subtitle() -> String:
	if _frame.is_empty():
		return ""
	var scenario: String = str(_frame.get("scenario", ""))
	return ("%s  tick %d" % [scenario, int(_frame.get("tick", 0))]).strip_edges()

func subtitle_sample() -> String:
	return "two_player  tick 000000"

func consume(_topic: String, data: Variant) -> void:
	_frame = data
	_evaluate(false)

func draw_world() -> void:
	if not _frame.is_empty():
		_evaluate(true)

## Keys of this category's items, in row order.
func item_keys() -> Array[String]:
	var keys: Array[String] = []
	for item: Dictionary in rows():
		keys.append(item["key"])
	return keys

## State of each item in the last frame: "drawn", "zero", "absent", "no source" or "off".
func item_states() -> Dictionary:
	return _states.duplicate()

func set_item_enabled(key: String, enabled: bool) -> void:
	_enabled[key] = enabled
	if not _frame.is_empty():
		_evaluate(false)
	super.set_item_enabled(key, enabled)

## Diagnostics of the local actor in the last frame.
func local_diagnostics() -> Dictionary:
	var local: Dictionary = _frame.get("actors", {}).get(_frame.get("local_id", "local"), {})
	return local.get("diagnostics", {})

# Computes every item's state and row value; draws as well when `draw`.
func _evaluate(draw: bool) -> void:
	_states.clear()
	_item_values.clear()
	_local_diagnostics = {}
	var local_id: String = _frame.get("local_id", "local")
	var actors: Dictionary = _frame.get("actors", {})
	for item: Dictionary in ITEMS:
		if item["category"] != id:
			continue
		var key: String = item["key"]
		var state: String = _draw_item(key, item["color"], _frame, actors, local_id, draw and is_item_enabled(key))
		_states[key] = "off" if not is_item_enabled(key) and state == "drawn" else state
	for item: Dictionary in rows():
		var key: String = item["key"]
		var state: String = _states.get(key, "absent")
		match state:
			"absent":
				set_value(key, "absent", "absent")
			"no source":
				set_value(key, "no source", "muted")
			_:
				set_value(key, _format(_row_value(key)), "value" if state == "drawn" else "muted")

# Returns the item's state and draws it when `draw`.
func _draw_item(key: String, color: Color, frame: Dictionary, actors: Dictionary, local_id: String, draw: bool) -> String:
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
					ring(base, speed * VELOCITY_SCALE, color.darkened(0.3))
					world_label(base + Vector3(0, -0.12, speed * VELOCITY_SCALE), "cap %s %s" % [Formulas.fixed(speed, 2), _value(d, "run_speed_axis", "")], color)
				return true)
		"ground_probe":
			return _for_actors(actors, local_id, ["ground_probe_origin", "ground_probe_end", "ground_probe_hit"], func(_position: Vector3, d: Dictionary) -> bool:
				var origin: Vector3 = _value(d, "ground_probe_origin")
				var end: Vector3 = _value(d, "ground_probe_end")
				var hit: Vector3 = _value(d, "ground_probe_hit")
				if draw:
					line(origin + Vector3(0, 0.25, 0), end, color)
					cross(hit, 0.15, color)
					world_label(hit + Vector3(0.2, 0.05, 0), "probe " + ("hit" if _value(d, "static_grounded", false) else "miss"), color)
				return true)
		"contact_normal", "support_normal":
			return _for_actors(actors, local_id, [key], func(position: Vector3, d: Dictionary) -> bool:
				var normal: Vector3 = _value(d, key)
				if normal == Vector3.ZERO:
					return false
				if draw:
					var base: Vector3 = position + (Vector3(0.12, 0, 0) if key == "support_normal" else Vector3.ZERO)
					arrow(base, base + normal * 0.8, color)
					var support: String = _value(d, "support_id", "")
					world_label(base + normal * 0.85, ("support " + (support if support != "" else "static")) if key == "support_normal" else "contact n", color)
				return true)
		"step_up_probe", "ledge_probe":
			return _for_actors(actors, local_id, [key], func(position: Vector3, d: Dictionary) -> bool:
				if draw:
					arrow(position, _value(d, key), color)
				return true)
		"collision_planes", "slide_retries", "colliding_object":
			return _draw_static(key, color, actors, local_id, draw)
		"player_contacts":
			return _for_actors(actors, local_id, ["player_contacts"], func(_position: Vector3, d: Dictionary) -> bool:
				var contacts: Array = _value(d, "player_contacts", [])
				for contact: Dictionary in contacts:
					if draw:
						plane(contact["point"], contact["normal"], 0.35, color)
						arrow(contact["point"], contact["point"] + Vector3(contact["normal"]) * 0.6, color)
						world_label(Vector3(contact["point"]) + Vector3(contact["normal"]) * 0.7, "contact " + str(contact["other"]), color)
				return not contacts.is_empty())
		"clipped_move":
			return _for_actors(actors, local_id, ["requested_motion", "clipped_motion"], func(position: Vector3, d: Dictionary) -> bool:
				var requested: Vector3 = _value(d, "requested_motion")
				var accepted: Vector3 = _value(d, "clipped_motion")
				if draw:
					var base: Vector3 = position + Vector3(0, 0.05, 0)
					arrow(base, base + requested * DISPLACEMENT_SCALE, color.darkened(0.5))
					arrow(base, base + accepted * DISPLACEMENT_SCALE, color)
					var segments: Array = _value(d, "segments", [])
					for segment: Dictionary in segments:
						line(Vector3(segment["from"]) + Vector3(0, 0.02, 0), Vector3(segment["to"]) + Vector3(0, 0.02, 0), color)
						if segment["event"]:
							cross(segment["to"], 0.06, color)
					if not requested.is_equal_approx(accepted):
						world_label(base + requested * DISPLACEMENT_SCALE, "clipped", color)
				return requested != Vector3.ZERO or accepted != Vector3.ZERO)
		"collision_notifications", "jump_delay", "edge_grace", "landing_recover":
			return _for_actors(actors, local_id, [key], func(position: Vector3, d: Dictionary) -> bool:
				var value: Variant = _value(d, key)
				if draw:
					world_label(position + Vector3(0, _player_size.y + 0.3, 0), "%s %s" % [key, str(value)], color)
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
					ring(base, limit * scale, color.darkened(0.55))
			"velocity":
				vector = _value(d, key)
				scale = VELOCITY_SCALE
				if draw:
					arrow(base + Vector3(0, 0.1, 0), base + Vector3(0, 0.1, 0) + Vector3(_value(d, "prepared_velocity")) * scale, color.darkened(0.45))
			"gravity":
				vector = Vector3(0, float(_value(d, key, 0.0)), 0)
			"resistance":
				vector = Vector3(_value(d, "planar_drag")) + Vector3(0, float(_value(d, "vertical_drag", 0.0)), 0)
			_:
				vector = _value(d, key)
		if vector == Vector3.ZERO:
			return false
		if draw:
			arrow(base, base + vector * scale, color)
			world_label(base + vector * scale, _force_label(key, vector, d), color)
		return true)

## Arrow tip text; target and run acceleration also show their magnitude and limit.
func _force_label(key: String, vector: Vector3, d: Dictionary) -> String:
	match key:
		"input_intent":
			return "target %s m/s" % Formulas.fixed(vector.length(), 2)
		"run_acceleration":
			return "run accel " + _run_acceleration_text(d)
	return {"air_control": "air control", "gravity": "gravity", "velocity": "velocity", "resistance": "drag"}.get(key, key)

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
							plane(point, normal, 0.5, color)
							arrow(point, point + normal * 0.5, color)
					"slide_retries":
						var axis_name: String = "direct" if int(query["axis"]) < 0 else ["x", "y", "z"][int(query["axis"])]
						var end: Vector3 = origin + Vector3(query["displacement"]) * DISPLACEMENT_SCALE
						arrow(origin + Vector3(0, 0.1, 0), end + Vector3(0, 0.1, 0), color if query["blocked"] else Color(0.4, 1.0, 0.4))
						if query["blocked"]:
							world_label(end + Vector3(0, 0.2, 0), "retry " + axis_name + " blocked", color)
					"colliding_object":
						if query["blocked"] and int(query["axis"]) < 0:
							var point: Vector3 = centre - normal * _player_size.x * 0.5
							cross(point, 0.12, color)
							var collider: String = query["collider"] if query["collider"] != "" else "unknown"
							world_label(point + Vector3(0, 0.45, 0), "%s (%s)" % [collider, query["error"]], color)
		return not collisions.is_empty())

func _draw_reconciliation(key: String, color: Color, frame: Dictionary, draw: bool) -> String:
	if not frame.has("reconciliation"):
		return "no source"
	var r: Dictionary = frame["reconciliation"]
	if not r.get(key, {}).get("present", false):
		return "absent"
	var value: Variant = r[key]["value"]
	_item_values[key] = value
	match key:
		"predicted_position", "authority_position":
			if draw:
				_feet_box(value, color)
				world_label(Vector3(value) + Vector3(0, _player_size.y + (0.15 if key == "predicted_position" else 0.4), 0), "predicted" if key == "predicted_position" else "authority @%d" % int(r["state_tick"]["value"]), color)
			return "drawn"
		"correction":
			var predicted: Vector3 = r["predicted_position"]["value"]
			if Vector3(value) == Vector3.ZERO:
				return "zero"
			if draw:
				var base: Vector3 = predicted + Vector3(0, _player_size.y * 0.5, 0)
				arrow(base, base + Vector3(value), color)
				world_label(base + Vector3(value) + Vector3(0, 0.2, 0), "correction %s m" % Formulas.fixed(Vector3(value).length(), 3), color)
			return "drawn"
		"replayed_ticks":
			var path: Array = r.get("replay_path", {}).get("value", [])
			if draw:
				for index: int in range(1, path.size()):
					line(Vector3(path[index - 1]) + Vector3(0, 0.03, 0), Vector3(path[index]) + Vector3(0, 0.03, 0), color)
					cross(path[index], 0.05, color)
				if not path.is_empty():
					world_label(Vector3(path[-1]) + Vector3(0, -0.2, 0), "replayed %d" % int(value), color)
			return "drawn" if int(value) > 0 else "zero"
	return "absent"

func _draw_peers(key: String, color: Color, frame: Dictionary, draw: bool) -> String:
	if not frame.has("peers"):
		return "no source"
	var peers: Dictionary = frame["peers"]
	var state: String = "absent"
	var source_key: String = {"peer_received": "received_position", "peer_extrapolated": "extrapolated_position",
		"peer_prediction_ticks": "prediction_ticks", "warp_path": "warp_path"}[key]
	for peer_id: String in peers:
		var p: Dictionary = peers[peer_id]
		if not p.get(source_key, {}).get("present", false):
			continue
		var value: Variant = p[source_key]["value"]
		_item_values[key] = value
		state = "drawn"
		if not draw:
			continue
		match key:
			"peer_received":
				_feet_box(value, color)
				if p.get("received_velocity", {}).get("present", false):
					var base: Vector3 = Vector3(value) + Vector3(0, _player_size.y, 0)
					arrow(base, base + Vector3(p["received_velocity"]["value"]) * VELOCITY_SCALE, color)
				world_label(Vector3(value) + Vector3(0, _player_size.y + 0.15, 0), "%s received @%d" % [peer_id, int(p["received_tick"]["value"])], color)
			"peer_extrapolated":
				_feet_box(value, color)
				line(p["received_position"]["value"], value, color)
			"peer_prediction_ticks":
				world_label(Vector3(p["extrapolated_position"]["value"]) + Vector3(0, _player_size.y + 0.4, 0), "prediction %s ticks" % Formulas.fixed(float(value), 2), color)
			"warp_path":
				var path: Array = value
				for index: int in range(1, path.size()):
					line(path[index - 1], path[index], color)
	return state

# Applies fn(position, diagnostics) to every actor that recorded all `sources`.
# fn returns whether the value was non-zero; the local actor's value is shown in the row.
func _for_actors(actors: Dictionary, local_id: String, sources: Array, fn: Callable) -> String:
	if actors.is_empty():
		return "no source"
	var state: String = "absent"
	for actor_id: String in actors:
		var actor: Dictionary = actors[actor_id]
		var d: Dictionary = actor.get("diagnostics", {})
		var present: bool = true
		for source: String in sources:
			present = present and d.get(source, {}).get("present", false)
		if not present:
			continue
		if state == "absent":
			state = "zero"
		if actor_id == local_id:
			_item_values[sources[0]] = d[sources[0]]["value"]
			_local_diagnostics = d
		if fn.call(Vector3(actor.get("position", Vector3.ZERO)), d):
			state = "drawn"
	return state

func _value(d: Dictionary, key: String, fallback: Variant = Vector3.ZERO) -> Variant:
	var entry: Dictionary = d.get(key, {})
	return entry["value"] if entry.get("present", false) else fallback

func _feet_box(feet: Vector3, color: Color) -> void:
	var half: Vector3 = Vector3(_player_size.x * 0.5, 0, _player_size.z * 0.5)
	box(feet - half, feet + half + Vector3(0, _player_size.y, 0), color)

func _row_value(key: String) -> Variant:
	var source: String = {"resistance": "planar_drag", "ground_probe": "ground_probe_origin",
		"collision_planes": "static_collisions", "slide_retries": "static_collisions",
		"colliding_object": "static_collisions", "clipped_move": "requested_motion"}.get(key, key)
	match key:
		"input_intent":
			var target: Vector3 = _item_values.get("input_intent", Vector3.ZERO)
			return "%s m/s  %s" % [Formulas.fixed(target.length(), 2), _format(target)]
		"run_speed_cap":
			return "%s m/s %s" % [Formulas.fixed(float(_item_values.get("run_speed", 0.0)), 2), _value(_local_diagnostics, "run_speed_axis", "")]
		"run_acceleration":
			return _run_acceleration_text(_local_diagnostics)
	var value: Variant = _item_values.get(source, _item_values.get(key, null))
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
		return "%s, %s, %s" % [Formulas.fixed(value.x, 2), Formulas.fixed(value.y, 2), Formulas.fixed(value.z, 2)]
	if value is float:
		return Formulas.fixed(value, 3)
	if value == null:
		return Style.UNKNOWN
	return str(value)
