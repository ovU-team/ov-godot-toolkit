extends SceneTree
## UNB-022 formula gate: on every tick of the run scenario, each number the
## formula panel shows equals the core's recorded diagnostics for that tick, the
## panel is off until toggled, each rule cites its 2015 addresses, and world
## labels do not overlap.

const Scenarios = preload("res://tests/motion_debug/motion_scenarios.gd")
const DebugView = preload("res://addons/ov_toolkit/resources/motion/motion_debug_view.gd")
const Formulas = preload("res://addons/ov_toolkit/resources/motion/motion_formulas.gd")

var checks: int = 0
var failures: int = 0
var placeholder: RegEx = RegEx.create_from_string("\\{([a-z_]+)(?:\\.([a-z]+))?(?::([^}]*))?\\}")
var negative_zero: RegEx = RegEx.create_from_string("^-0(\\.0+)?$")
var number: RegEx = RegEx.create_from_string("-?\\d+(?:\\.\\d+)?")

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	# The headless window is 64x64; label stacking needs a realistic screen.
	root.size = Vector2i(1280, 720)
	await process_frame
	_test_registry()
	_check(Formulas.number("%.2f", -0.001) == "0.00" and Formulas.number("%.2f", -0.0) == "0.00", "negative_zero_prints_unsigned")
	_check(Formulas.number("%.2f", -0.006) == "-0.01" and Formulas.fixed(-1.5, 1) == "-1.5", "other_negatives_keep_sign")
	var camera: Camera3D = Camera3D.new()
	root.add_child(camera)
	camera.current = true
	var view: Node3D = DebugView.new()
	view.ui_scale = 1.0
	root.add_child(view)
	_check(not view.show_formulas and view.formula_rows().is_empty(), "panel_is_off_by_default")
	var holder: Node3D = Node3D.new()
	root.add_child(holder)
	var runner: RefCounted = Scenarios.new("run", holder, true)
	view.show_frame({"scenario": "run", "tick": 0, "local_id": "local", "actors": {}})
	_check(view.formula_rows().is_empty(), "no_rows_while_off")
	view.show_formulas = true
	var ticks: int = 0
	var seen_clamped: Array[bool] = []
	for index: int in runner.length():
		var frame: Dictionary = runner.step()
		if frame.is_empty():
			break
		var focus: Vector3 = frame["positions"]["local"]
		camera.look_at_from_position(focus + Vector3(2.2, 2.3, 3.4), focus + Vector3(0.2, 0.75, -0.4), Vector3.UP)
		view.show_frame(frame)
		ticks += 1
		var diagnostics: Dictionary = frame["actors"]["local"]["diagnostics"]
		_check_panel(view, diagnostics, ticks)
		_check_label_overlap(view, camera, ticks)
		seen_clamped.append(bool(diagnostics["run_clamped"]["value"]))
	_check(ticks == Scenarios.LENGTHS["run"], "run_scenario_completes")
	_check(true in seen_clamped and false in seen_clamped, "run_scenario_shows_clamped_and_unclamped")
	view.show_formulas = false
	_check(view.formula_rows().is_empty(), "panel_toggles_off")
	holder.free()
	view.free()
	_test_not_applicable()
	print(JSON.stringify({"scope": "native_motion_formulas", "checks": checks, "failures": failures, "ok": failures == 0}))
	if failures == 0:
		print("NATIVE_MOTION_FORMULAS_OK")
	quit(0 if failures == 0 else 1)

func _test_registry() -> void:
	var ids: Dictionary = {}
	for entry: Dictionary in Formulas.ENTRIES:
		_check(not ids.has(entry["id"]), "formula_id_unique_" + entry["id"])
		ids[entry["id"]] = true
		_check(String(entry["id"]).begins_with("unb014.") and entry["unb"] == "UNB-014", "formula_names_outcome_" + entry["id"])
		_check(RegEx.create_from_string("^0x[0-9a-f]{6}\\.\\.0x[0-9a-f]{6}").search(entry["address"]) != null, "formula_cites_address_range_" + entry["id"])
		_check(entry["title"] != "" and not entry["lines"].is_empty(), "formula_has_title_and_lines_" + entry["id"])
	_check(Formulas.ENTRIES.size() >= 3, "unb014_entries_present")

# Every line the panel shows, number by number, against the tick's diagnostics.
func _check_panel(view: Node3D, d: Dictionary, tick: int) -> void:
	var rows: Array[Dictionary] = view.formula_rows()
	_check(rows.size() == Formulas.ENTRIES.size(), "row_per_entry_tick_%d" % tick)
	var shown: Array[String] = []
	_collect_text(view, shown)
	for index: int in mini(rows.size(), Formulas.ENTRIES.size()):
		var entry: Dictionary = Formulas.ENTRIES[index]
		var row: Dictionary = rows[index]
		_check(row["applicable"] and row["id"] == entry["id"] and row["address"] == entry["address"], "row_applicable_%s_tick_%d" % [entry["id"], tick])
		for line_index: int in entry["lines"].size():
			var template: String = entry["lines"][line_index]
			var expected: String = ""
			var cursor: int = 0
			for match: RegExMatch in placeholder.search_all(template):
				expected += template.substr(cursor, match.get_start() - cursor)
				var text: String = _recorded_text(d, match.get_string(1), match.get_string(2), match.get_string(3))
				expected += text
				_check_number(d, match, text, "%s_tick_%d" % [match.get_string(0), tick])
				cursor = match.get_end()
			expected += template.substr(cursor)
			_check(row["lines"][line_index] == expected, "line_equals_recorded_%s_%d_tick_%d" % [entry["id"], line_index, tick])
			_check(shown.has(expected), "line_is_on_screen_%s_%d_tick_%d" % [entry["id"], line_index, tick])

# The shown number is the recorded value rounded to the placeholder's precision.
func _check_number(d: Dictionary, match: RegExMatch, text: String, label: String) -> void:
	var value: Variant = d[match.get_string(1)]["value"]
	if value is Vector3 and match.get_string(2) != "":
		value = value.length() if match.get_string(2) == "len" else value[match.get_string(2)]
	if not (value is float):
		return
	var decimals: int = int(match.get_string(3).trim_prefix("%.").trim_suffix("f"))
	_check(absf(float(text) - float(value)) <= 0.5 * pow(10.0, -decimals) + 1e-9, "number_matches_recording_" + label)

func _recorded_text(d: Dictionary, key: String, component: String, spec: String) -> String:
	var value: Variant = d[key]["value"]
	if value is Vector3 and component != "":
		value = value.length() if component == "len" else value[component]
	if value is bool:
		return spec.split("|")[0 if value else 1]
	if value is float:
		return _normalize_zero(spec % value)
	return str(value)

# A negative zero ("-0.00") is shown as "0.00"; every other text is unchanged.
func _normalize_zero(text: String) -> String:
	return text.substr(1) if negative_zero.search(text) != null else text

func _collect_text(node: Node, into: Array[String]) -> void:
	if node is Label and (node as Label).is_visible_in_tree():
		into.append((node as Label).text)
	for child: Node in node.get_children():
		_collect_text(child, into)

# World labels, as the view estimates their screen rectangles, never intersect.
func _check_label_overlap(view: Node3D, camera: Camera3D, tick: int) -> void:
	var rects: Array[Rect2] = []
	var texts: Array[String] = []
	for child: Node in view.get_children():
		if child is Label3D and (child as Label3D).visible:
			var label: Label3D = child
			var screen: Vector2 = camera.unproject_position(label.global_position)
			var size: Vector2 = view.estimated_label_size(label.text)
			rects.append(Rect2(screen - size * 0.5, size).grow(-0.5))
			texts.append(label.text)
	for a: int in rects.size():
		for b: int in range(a + 1, rects.size()):
			_check(not rects[a].intersects(rects[b]), "labels_do_not_overlap_%s_%s_tick_%d" % [texts[a], texts[b], tick])

func _test_not_applicable() -> void:
	var holder: Node3D = Node3D.new()
	root.add_child(holder)
	var runner: RefCounted = Scenarios.new("walk", holder, true)
	var view: Node3D = DebugView.new()
	view.show_formulas = true
	root.add_child(view)
	view.show_frame(runner.step())
	for row: Dictionary in view.formula_rows():
		# Only the clamp applies to a caller that passes a target velocity instead of raw move input.
		_check(row["applicable"] == (row["id"] == "unb014.run_clamp"), "rule_applicability_without_raw_move_" + row["id"])
	holder.free()
	view.free()

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("NATIVE_MOTION_ASSERTION_FAILED " + label)
