extends "motion_category.gd"
## Movement: forces, contact probes and jump timers, with the UNB-014 run rule
## as visuals above the rows.
##
## Visuals (local actor, recorded diagnostics only):
## - speed candidates: forward/back (run_forward_speed) and side (run_side_speed)
##   bars, the winner (run_speed_axis) highlighted, the cap (run_speed) marked;
## - clamp gauge: |target - v| (run_demand) against the per-tick limit
##   (acceleration_limit), the clamped state (run_clamped) shown.
## Each visual has a one-line caption with its 2015 address; expanding it shows
## the rule's first formula line. Every number a visual shows is listed by
## visual_bindings() with the label that shows it.
##
## show_formulas adds the full formula text panel of OVMotionFormulas beside
## the column, for explainer captures.

const Bar = preload("../debug_bar.gd")

## Display range of the speed candidate bars, m/s (display only).
const SPEED_SPAN: float = 7.0
## The clamp gauge spans this many limits, so the limit marker sits mid-bar.
const CLAMP_SPAN_LIMITS: float = 2.0
const BAR_WIDTH: float = 130.0
const FORWARD_COLOR: Color = Color(1.0, 1.0, 1.0)
const SIDE_COLOR: Color = Color(0.55, 0.8, 1.0)
const CLAMP_COLOR: Color = Color(0.2, 0.9, 0.3)
## Formula entries the two visuals illustrate, in visual order.
const VISUAL_ENTRIES: Array[String] = ["unb014.run_speed", "unb014.run_clamp"]

## Shows the formula text panel of the local actor's original movement rules.
var show_formulas: bool = false:
	set(value):
		show_formulas = value
		_formula_rows.clear()
		if value and not _frame.is_empty():
			_formula_rows = Formulas.render_all(local_diagnostics())
		if shell != null:
			shell.call("relayout")

var _expanded: Dictionary = {}
var _widgets: Dictionary = {}
var _captions: Dictionary = {}
var _bindings: Array[Dictionary] = []
var _formula_widgets: Array[Dictionary] = []
var _formula_rows: Array[Dictionary] = []

func _init() -> void:
	id = "movement"
	title = "Movement"

func consume(topic: String, data: Variant) -> void:
	super.consume(topic, data)
	_update_visuals()
	_update_formulas()

## Formula rows of the last frame as OVMotionFormulas.render_all() returns them;
## empty while show_formulas is off.
func formula_rows() -> Array[Dictionary]:
	return _formula_rows.duplicate()

## Numbers the visuals show this tick: [{"key", "component", "spec", "text", "node": Label}].
func visual_bindings() -> Array[Dictionary]:
	return _bindings.duplicate()

## Visual widgets: {"forward_bar", "side_bar", "clamp_bar": OVDebugBar,
## "forward_name", "clamp_state": Label}; empty while not built.
func visual_widgets() -> Dictionary:
	return _widgets.duplicate() if is_instance_valid(_widgets.get("forward_bar")) else {}

## Caption of one visual: {"button": Button, "detail": Label}, by formula id.
func caption(entry_id: String) -> Dictionary:
	return _captions.get(entry_id, {})

func set_caption_expanded(entry_id: String, expanded: bool) -> void:
	_expanded[entry_id] = expanded
	layout_changed.emit()

func is_caption_expanded(entry_id: String) -> bool:
	return _expanded.get(entry_id, false)

func build_visuals() -> Control:
	_widgets.clear()
	_captions.clear()
	var box: VBoxContainer = Style.rows(1)
	box.name = "MovementVisuals"
	var name_width: float = Style.text_width(box, "forward")
	var number_width: float = Style.text_width(box, "-00.00")
	for axis: String in ["forward", "side"]:
		var row: HBoxContainer = Style.line(4)
		var name_label: Label = Style.label(axis, Style.MUTED)
		name_label.custom_minimum_size.x = name_width
		row.add_child(name_label)
		var bar: Control = Bar.new(Style.px(BAR_WIDTH), Style.px(Bar.BAR_HEIGHT))
		bar.span = SPEED_SPAN
		bar.color = FORWARD_COLOR if axis == "forward" else SIDE_COLOR
		row.add_child(bar)
		var value: Label = Style.label()
		value.custom_minimum_size.x = number_width
		value.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
		row.add_child(value)
		box.add_child(row)
		_widgets[axis + "_name"] = name_label
		_widgets[axis + "_bar"] = bar
		_widgets[axis + "_value"] = value
	var cap: HBoxContainer = Style.line(4)
	cap.add_child(Style.label("cap", Style.MUTED))
	_widgets["cap_value"] = Style.label()
	cap.add_child(_widgets["cap_value"])
	cap.add_child(Style.label("m/s", Style.MUTED))
	_widgets["cap_axis"] = Style.label()
	cap.add_child(_widgets["cap_axis"])
	box.add_child(cap)
	_add_caption(box, VISUAL_ENTRIES[0])
	var gauge: HBoxContainer = Style.line(4)
	var gauge_name: Label = Style.label("clamp", Style.MUTED)
	gauge_name.custom_minimum_size.x = name_width
	gauge.add_child(gauge_name)
	var clamp_bar: Control = Bar.new(Style.px(BAR_WIDTH), Style.px(Bar.BAR_HEIGHT))
	clamp_bar.color = CLAMP_COLOR
	gauge.add_child(clamp_bar)
	_widgets["clamp_bar"] = clamp_bar
	_widgets["demand_value"] = Style.label()
	_widgets["demand_value"].custom_minimum_size.x = number_width
	_widgets["demand_value"].horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	gauge.add_child(_widgets["demand_value"])
	box.add_child(gauge)
	var limit: HBoxContainer = Style.line(4)
	limit.add_child(Style.label("|target - v|  vs  limit", Style.MUTED))
	_widgets["limit_value"] = Style.label()
	limit.add_child(_widgets["limit_value"])
	limit.add_child(Style.label("m/s per tick", Style.MUTED))
	_widgets["clamp_state"] = Style.label()
	limit.add_child(_widgets["clamp_state"])
	box.add_child(limit)
	_add_caption(box, VISUAL_ENTRIES[1])
	_update_visuals()
	return box

func build_extra_panels() -> Array[Control]:
	_formula_widgets.clear()
	if not show_formulas:
		return []
	var panel: PanelContainer = Style.panel()
	panel.name = "FormulaPanel"
	var rows: VBoxContainer = Style.rows(0)
	panel.add_child(rows)
	for entry: Dictionary in Formulas.ENTRIES:
		var heading: Label = Style.label("%s  %s    2015 client %s" % [entry["unb"], entry["title"], entry["address"]], Style.ACCENT)
		rows.add_child(heading)
		var lines: Array[Label] = []
		for index: int in maxi(entry["lines"].size(), 1):
			var line_label: Label = Style.label()
			if index < entry["lines"].size():
				line_label.custom_minimum_size.x = Style.text_width(line_label, Formulas.widest_text(entry["lines"][index]))
			rows.add_child(line_label)
			lines.append(line_label)
		_formula_widgets.append({"heading": heading, "lines": lines})
	_update_formulas()
	return [panel]

func _add_caption(box: VBoxContainer, entry_id: String) -> void:
	var entry: Dictionary = _entry(entry_id)
	var expanded: bool = is_caption_expanded(entry_id)
	var button: Button = Style.button("%s %s  2015 %s" % ["-" if expanded else "+", entry["title"], entry["address"]])
	button.alignment = HORIZONTAL_ALIGNMENT_LEFT
	button.add_theme_color_override("font_color", Style.MUTED)
	button.pressed.connect(func() -> void: set_caption_expanded(entry_id, not is_caption_expanded(entry_id)))
	box.add_child(button)
	var detail: Label = Style.label("", Style.TEXT)
	detail.visible = expanded
	detail.custom_minimum_size.x = Style.text_width(detail, Formulas.widest_text(entry["lines"][0])) if expanded else 0.0
	box.add_child(detail)
	_captions[entry_id] = {"button": button, "detail": detail}

func _entry(entry_id: String) -> Dictionary:
	for entry: Dictionary in Formulas.ENTRIES:
		if entry["id"] == entry_id:
			return entry
	return {}

func _present(d: Dictionary, key: String) -> bool:
	return d.get(key, {}).get("present", false)

# Shows the recorded number with the formula panel's formatting and records the binding.
func _bind(d: Dictionary, key: String, spec: String, label: Label) -> void:
	var text: String = Formulas.format_value(d, key, "", spec)
	label.text = text
	label.add_theme_color_override("font_color", Style.MUTED if text == "n/a" else Style.TEXT)
	_bindings.append({"key": key, "component": "", "spec": spec, "text": text, "node": label})

func _update_visuals() -> void:
	_bindings.clear()
	if not is_instance_valid(_widgets.get("forward_bar")):
		return
	var d: Dictionary = local_diagnostics()
	var axis: String = str(_value(d, "run_speed_axis", ""))
	var cap: float = float(_value(d, "run_speed", -1.0)) if _present(d, "run_speed") else -1.0
	var move: Vector3 = _value(d, "run_move", Vector3.ZERO)
	_widgets["forward_name"].text = "forward" if move.y > 0.0 or not _present(d, "run_move") else "back"
	for name: String in ["forward", "side"]:
		var key: String = "run_%s_speed" % name
		var bar: Control = _widgets[name + "_bar"]
		bar.value = float(_value(d, key, 0.0))
		bar.marker = cap
		bar.highlighted = axis == name or (name == "forward" and axis == "backward")
		_bind(d, key, "%.2f", _widgets[name + "_value"])
	_bind(d, "run_speed", "%.2f", _widgets["cap_value"])
	_bind(d, "run_speed_axis", "", _widgets["cap_axis"])
	var limit: float = float(_value(d, "acceleration_limit", 0.0))
	var clamp_bar: Control = _widgets["clamp_bar"]
	clamp_bar.span = limit * CLAMP_SPAN_LIMITS if limit > 0.0 else 1.0
	clamp_bar.value = float(_value(d, "run_demand", 0.0))
	clamp_bar.marker = limit if _present(d, "acceleration_limit") else -1.0
	clamp_bar.highlighted = bool(_value(d, "run_clamped", false))
	_bind(d, "run_demand", "%.2f", _widgets["demand_value"])
	_bind(d, "acceleration_limit", "%.2f", _widgets["limit_value"])
	_bind(d, "run_clamped", "clamped|within limit", _widgets["clamp_state"])
	for entry_id: String in _captions:
		var detail: Label = _captions[entry_id]["detail"]
		var rendered: Dictionary = Formulas.render(_entry(entry_id), d)
		detail.text = rendered["lines"][0] if rendered["applicable"] else "not applicable this tick"

func _update_formulas() -> void:
	_formula_rows.clear()
	if not show_formulas:
		return
	_formula_rows = Formulas.render_all(local_diagnostics())
	if _formula_widgets.is_empty() or not is_instance_valid(_formula_widgets[0]["heading"]):
		return
	for index: int in _formula_rows.size():
		var row: Dictionary = _formula_rows[index]
		var lines: Array = _formula_widgets[index]["lines"]
		for line_index: int in lines.size():
			var label: Label = lines[line_index]
			if row["applicable"]:
				label.text = row["lines"][line_index]
				label.add_theme_color_override("font_color", Style.TEXT)
			else:
				# Blank lines keep their height so the panel never grows after layout.
				label.text = "no raw move input this tick" if line_index == 0 else " "
				label.add_theme_color_override("font_color", Style.MUTED)
