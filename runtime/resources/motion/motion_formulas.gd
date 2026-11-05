class_name OVMotionFormulas
extends RefCounted
## Original movement rules shown beside the motion debug view.
##
## ENTRIES is data: one entry per rule, so a later behaviour adds an entry and
## the panel code does not change. render() only substitutes values recorded by
## the native core (an actor's "diagnostics" dictionary); it never computes
## movement. Each entry cites the 2015 client addresses the rule was read from.
##
## Entry: {"id", "unb", "title", "address", "requires": [diagnostic keys that must
## be present, else the entry is not applicable this tick], "lines": [template]}.
## Template placeholders: {key}, {key:format}, {key.component} or
## {key.component:format}. component is x, y, z or len for a Vector3 value. format
## is a printf spec for numbers ("%.2f") or "when true|when false" for booleans;
## it is optional for strings and integers. A placeholder whose key was not
## recorded renders as "n/a".

const ENTRIES: Array[Dictionary] = [
	{
		"id": "unb014.run_speed", "unb": "UNB-014", "title": "Run speed",
		"address": "0x494409..0x494552, defaults 0x48c2e0",
		"requires": ["run_move", "run_speed"],
		"lines": [
			"speed = max(y > 0 ? 6 x y : 5 x |y|, 6 x |x|), side wins a tie",
			"move x = {run_move.x:%.2f}  y = {run_move.y:%.2f}",
			"speed = max({run_forward_speed:%.2f}, {run_side_speed:%.2f}) = {run_speed:%.2f} m/s  ({run_speed_axis})",
		],
	},
	{
		"id": "unb014.run_target", "unb": "UNB-014", "title": "Target velocity",
		"address": "0x494409..0x494552",
		"requires": ["run_direction", "input_intent"],
		"lines": [
			"direction = normalize(x, y) = ({run_direction.x:%.2f}, {run_direction.y:%.2f})",
			"target = direction x speed, turned by yaw = {input_intent.len:%.2f} m/s  ({input_intent.x:%.2f}, {input_intent.z:%.2f})",
		],
	},
	{
		"id": "unb014.run_clamp", "unb": "UNB-014", "title": "Acceleration clamp",
		"address": "0x494a11..0x494b2b",
		"requires": ["run_demand", "acceleration_limit"],
		"lines": [
			"limit = runForce 360 / mass 9 x TickSec 0.032 = {acceleration_limit:%.2f} m/s per tick",
			"|target - v| = {run_demand:%.2f}  vs  limit {acceleration_limit:%.2f}  ->  {run_clamped:clamped|within limit}",
			"run accel = {run_acceleration.len:%.1f} of {run_acceleration_limit:%.1f} m/s2",
		],
	},
]

static var _placeholder: RegEx = RegEx.create_from_string("\\{([a-z_]+)(?:\\.([a-z]+))?(?::([^}]*))?\\}")

## Entries of the debug view's formula panel, rendered for one actor's diagnostics.
## Returns [{"id", "unb", "title", "address", "applicable", "lines": [String],
## "bindings": [{"key", "component", "text"}]}] in ENTRIES order.
static func render_all(diagnostics: Dictionary) -> Array[Dictionary]:
	var rows: Array[Dictionary] = []
	for entry: Dictionary in ENTRIES:
		rows.append(render(entry, diagnostics))
	return rows

static func render(entry: Dictionary, diagnostics: Dictionary) -> Dictionary:
	var applicable: bool = true
	for key: String in entry["requires"]:
		applicable = applicable and diagnostics.get(key, {}).get("present", false)
	var lines: Array[String] = []
	var bindings: Array[Dictionary] = []
	if applicable:
		for template: String in entry["lines"]:
			lines.append(_substitute(template, diagnostics, bindings))
	return {"id": entry["id"], "unb": entry["unb"], "title": entry["title"], "address": entry["address"],
		"applicable": applicable, "lines": lines, "bindings": bindings}

## Number or text one placeholder shows for `diagnostics`; shared with tests that
## read the same recorded value independently of the panel.
static func format_value(diagnostics: Dictionary, key: String, component: String, spec: String) -> String:
	var entry: Dictionary = diagnostics.get(key, {})
	if not entry.get("present", false):
		return "n/a"
	var value: Variant = entry["value"]
	if value is Vector3 and component != "":
		value = value.length() if component == "len" else value[component]
	if value is bool:
		var words: PackedStringArray = spec.split("|")
		return words[0 if value else 1] if words.size() == 2 else str(value)
	if value is float or value is int:
		return number(spec, value) if spec != "" else str(value)
	return str(value)

## `value` formatted with a numeric printf spec, a negative zero ("-0.00", from a
## small negative value rounding to zero) shown without its sign.
static func number(spec: String, value: Variant) -> String:
	var text: String = spec % value
	if text.begins_with("-") and text.trim_prefix("-").replace("0", "").replace(".", "") == "":
		return text.trim_prefix("-")
	return text

## `value` with a fixed count of decimals, as number() formats it.
static func fixed(value: float, decimals: int) -> String:
	return number("%." + str(decimals) + "f", value)

## The widest text `template` can render, for sizing a label that must not
## change width from tick to tick.
static func widest_text(template: String) -> String:
	var text: String = ""
	var cursor: int = 0
	for match: RegExMatch in _placeholder.search_all(template):
		text += template.substr(cursor, match.get_start() - cursor)
		var spec: String = match.get_string(3)
		if spec.contains("|"):
			var words: PackedStringArray = spec.split("|")
			text += words[0] if words[0].length() >= words[-1].length() else words[-1]
		elif spec.contains("%."):
			text += "-000." + "0".repeat(int(spec.get_slice("%.", 1).trim_suffix("f")))
		else:
			text += "forward_side"
		cursor = match.get_end()
	return text + template.substr(cursor)

static func _substitute(template: String, diagnostics: Dictionary, bindings: Array[Dictionary]) -> String:
	var text: String = ""
	var cursor: int = 0
	for match: RegExMatch in _placeholder.search_all(template):
		text += template.substr(cursor, match.get_start() - cursor)
		var shown: String = format_value(diagnostics, match.get_string(1), match.get_string(2), match.get_string(3))
		bindings.append({"key": match.get_string(1), "component": match.get_string(2), "text": shown})
		text += shown
		cursor = match.get_end()
	return text + template.substr(cursor)
