extends "../debug_category.gd"
## Overview: where the player is and what is running. Its values also fill the
## shell's compact strip.
##
## Provider contract: provider.call() returns a Dictionary with any of
## "world" (String), "torque" and "godot" (Vector3 coordinates), "version"
## (String), "tick" (int), "fps" (number) and "ping" (milliseconds). A missing
## key shows OVDebugStyle.UNKNOWN. The same Dictionary can be pushed with
## OVDebugShell.publish("overview", values).

const ROWS: Array[Dictionary] = [
	{"key": "world", "label": "World", "short": "world", "color": Color(0.6, 0.85, 1.0), "sample": "Hub2012_Underground"},
	{"key": "torque", "label": "Torque position", "short": "torque", "color": Color(1.0, 0.75, 0.3), "sample": "-00000.00 -00000.00 -0000.00"},
	{"key": "godot", "label": "Godot position", "short": "godot", "color": Color(0.5, 0.9, 0.5), "sample": "-00000.00 -0000.00 -00000.00"},
	{"key": "version", "label": "Version", "short": "ver", "color": Color(0.8, 0.8, 0.8), "sample": "0.00.00-dev+0000000"},
	{"key": "tick", "label": "Tick", "short": "tick", "color": Color(0.8, 0.8, 0.8), "sample": "00000000"},
	{"key": "fps", "label": "FPS", "short": "fps", "color": Color(0.4, 1.0, 0.6), "sample": "0000"},
	{"key": "ping", "label": "Ping", "short": "ping", "color": Color(1.0, 0.6, 0.6), "sample": "0000 ms"},
]

func _init() -> void:
	id = "overview"
	title = "Overview"

func rows() -> Array[Dictionary]:
	return ROWS

func sample_for(key: String) -> String:
	for row: Dictionary in ROWS:
		if row["key"] == key:
			return row["sample"]
	return value_sample()

func topics() -> PackedStringArray:
	return PackedStringArray(["overview"])

func consume(_topic: String, data: Variant) -> void:
	_show(data if data is Dictionary else {})

func refresh() -> void:
	if provider.is_valid():
		var values: Variant = provider.call()
		_show(values if values is Dictionary else {})

func _show(values: Dictionary) -> void:
	for row: Dictionary in ROWS:
		var key: String = row["key"]
		if not values.has(key) or values[key] == null:
			set_value(key, Style.UNKNOWN, "muted")
			continue
		set_value(key, format_value(key, values[key]))

## Text one overview value shows as.
static func format_value(key: String, value: Variant) -> String:
	if value is Vector3:
		return "%.2f %.2f %.2f" % [value.x, value.y, value.z]
	match key:
		"fps":
			return "%d" % roundi(float(value))
		"tick":
			return "%d" % int(value)
		"ping":
			return "%d ms" % roundi(float(value))
	return str(value)
