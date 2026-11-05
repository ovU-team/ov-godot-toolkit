extends SceneTree
## Debug shell API: category registration (built-in and a later system's),
## Ctrl+Shift+F1 cycling off -> compact -> full, category switching by keys and
## tabs, drawings only for the active and pinned categories, edit mode check
## boxes, and provider values with "-" for unknown values.

const Checks = preload("res://tests/debug/debug_layout_checks.gd")
const Shell = preload("res://addons/ov_toolkit/resources/debug/debug_shell.gd")
const Category = preload("res://addons/ov_toolkit/resources/debug/debug_category.gd")
const Style = preload("res://addons/ov_toolkit/resources/debug/debug_style.gd")
const Scenarios = preload("res://tests/motion_debug/motion_scenarios.gd")

## A later system's category (UNB-024 collision geometry, animation, lighting).
class LightingCategory extends "res://addons/ov_toolkit/resources/debug/debug_category.gd":
	var draws: int = 0

	func _init() -> void:
		id = "lighting"
		title = "Lighting"

	func rows() -> Array[Dictionary]:
		return [{"key": "sun", "label": "Sun angle", "color": Color(1, 0.9, 0.4)}]

	func topics() -> PackedStringArray:
		return PackedStringArray(["lighting"])

	func consume(_topic: String, data: Variant) -> void:
		set_value("sun", "%.1f deg" % float(data))

	func draw_world() -> void:
		draws += 1
		line(Vector3.ZERO, Vector3.UP, Color.YELLOW)
		world_label(Vector3.UP, "sun", Color.YELLOW)

var checks: RefCounted

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	checks = Checks.new(self)
	var camera: Camera3D = Camera3D.new()
	var made: Array = checks.make(Vector2i(1280, 720), 1.0, 0.0)
	var viewport: SubViewport = made[0]
	var shell: Node3D = made[1]
	viewport.add_child(camera)
	camera.current = true
	camera.look_at_from_position(Vector3(2.2, 2.3, 3.4), Vector3(0.2, 0.75, -0.4), Vector3.UP)
	_test_registration(shell)
	await _test_cycling(shell)
	await _test_switching(shell)
	await _test_drawings(shell)
	await _test_edit_mode(shell)
	await _test_providers(shell)
	await _test_overview_rows(shell)
	await _test_close_button(shell)
	viewport.free()
	checks.finish("debug_shell_api")

func _key(keycode: Key, ctrl: bool = true, shift: bool = true, pressed: bool = true, echo: bool = false) -> InputEventKey:
	var event: InputEventKey = InputEventKey.new()
	event.keycode = keycode
	event.ctrl_pressed = ctrl
	event.shift_pressed = shift
	event.pressed = pressed
	event.echo = echo
	return event

func _test_registration(shell: Node3D) -> void:
	checks.check(Array(shell.call("category_ids")) == ["overview", "movement", "collision", "network", "performance", "world_collision"], "built_in_categories_in_tab_order")
	checks.check(shell.call("active_category_id") == "overview", "first_category_active")
	var unnamed: Node3D = Category.new()
	checks.check(not shell.call("register_category", unnamed), "empty_id_rejected")
	unnamed.free()
	var duplicate: Node3D = LightingCategory.new()
	duplicate.set("id", "movement")
	checks.check(not shell.call("register_category", duplicate), "duplicate_id_rejected")
	duplicate.free()
	var lighting: Node3D = LightingCategory.new()
	checks.check(shell.call("register_category", lighting), "later_system_registers")
	checks.check(shell.call("category_ids")[-1] == "lighting" and shell.call("get_category", "lighting") == lighting, "later_system_is_last_tab")
	checks.check(lighting.get("shell") == shell, "category_knows_its_shell")
	checks.check(not shell.call("set_provider", "missing", func() -> Dictionary: return {}), "provider_for_unknown_category_rejected")

func _test_cycling(shell: Node3D) -> void:
	checks.check(shell.get("mode") == Shell.Mode.OFF, "starts_off")
	var seen: Array[int] = []
	shell.connect("mode_changed", func(mode: int) -> void: seen.append(mode))
	checks.check(not shell.call("handle_input", _key(KEY_F1, true, false)), "ctrl_f1_alone_ignored")
	checks.check(not shell.call("handle_input", _key(KEY_F1, true, true, true, true)), "echo_ignored")
	checks.check(not shell.call("handle_input", _key(KEY_F1, true, true, false)), "release_ignored")
	checks.check(not shell.call("handle_input", InputEventMouseButton.new()), "mouse_ignored")
	var expected: Array[int] = [Shell.Mode.COMPACT, Shell.Mode.FULL, Shell.Mode.OFF]
	for mode: int in expected:
		checks.check(shell.call("handle_input", _key(KEY_F1)), "ctrl_shift_f1_used")
		await checks.settle()
		checks.check(shell.get("mode") == mode, "cycles_to_" + Shell.MODE_NAMES[mode])
		var rects: Dictionary = shell.call("panel_rects")
		checks.check(rects["strip"].has_area() == (mode == Shell.Mode.COMPACT) and rects["column"].has_area() == (mode == Shell.Mode.FULL), "panels_match_" + Shell.MODE_NAMES[mode])
	checks.check(seen == expected, "mode_changed_emitted")

func _test_switching(shell: Node3D) -> void:
	checks.check(not shell.call("handle_input", _key(KEY_RIGHT)), "switch_keys_unused_while_off")
	shell.call("set_mode", Shell.Mode.COMPACT)
	checks.check(not shell.call("handle_input", _key(KEY_RIGHT)), "switch_keys_unused_in_compact")
	shell.call("set_mode", Shell.Mode.FULL)
	checks.check(shell.call("handle_input", _key(KEY_RIGHT)) and shell.call("active_category_id") == "movement", "ctrl_shift_right_next")
	checks.check(shell.call("handle_input", _key(KEY_LEFT)) and shell.call("active_category_id") == "overview", "ctrl_shift_left_previous")
	checks.check(shell.call("handle_input", _key(KEY_LEFT)) and shell.call("active_category_id") == "lighting", "switching_wraps")
	checks.check(not shell.call("handle_input", _key(KEY_RIGHT, true, false)), "right_without_shift_ignored")
	var tab: Button = shell.call("tab_button", "collision")
	checks.check(tab != null and tab.is_visible_in_tree() and not tab.button_pressed, "tab_per_category")
	tab.pressed.emit()
	await checks.settle()
	checks.check(shell.call("active_category_id") == "collision", "clicking_tab_switches")
	checks.check((shell.call("tab_button", "collision") as Button).button_pressed, "active_tab_pressed")
	checks.check(not shell.call("set_active_category", "missing"), "unknown_category_not_activated")

func _test_drawings(shell: Node3D) -> void:
	var holder: Node3D = Node3D.new()
	root.add_child(holder)
	var runner: RefCounted = Scenarios.new("two_player", holder, true)
	var frame: Dictionary = {}
	for index: int in 20:
		frame = runner.step()
	var lighting: Node3D = shell.call("get_category", "lighting")
	shell.call("set_active_category", "movement")
	lighting.set("draws", 0)
	shell.call("publish", "motion", frame)
	shell.call("publish", "lighting", 42.0)
	var movement: Node3D = shell.call("get_category", "movement")
	var network: Node3D = shell.call("get_category", "network")
	checks.check(movement.visible and not movement.call("world_labels").is_empty(), "active_category_draws")
	for other: String in ["overview", "collision", "network", "performance", "lighting"]:
		checks.check(not shell.call("get_category", other).visible, "inactive_category_hidden_" + other)
	checks.check(lighting.get("draws") == 0, "hidden_category_draw_world_not_called")
	checks.check(not network.call("item_states").is_empty(), "hidden_category_still_reads_its_data")
	checks.check(shell.call("set_pinned", "network", true) and shell.call("is_pinned", "network"), "pin")
	shell.call("set_active_category", "collision")
	checks.check(network.visible and not network.call("world_labels").is_empty() and not movement.visible, "pinned_category_draws_while_another_viewed")
	checks.check((shell.call("tab_button", "network") as Button).get_theme_color("font_color") != (shell.call("tab_button", "movement") as Button).get_theme_color("font_color"), "pinned_tab_marked")
	var pin: Button = shell.call("panel_layer").find_child("Pin", true, false)
	pin.button_pressed = true
	await checks.settle()
	checks.check(shell.call("is_pinned", "collision"), "header_pin_button_pins_active")
	shell.call("set_mode", Shell.Mode.COMPACT)
	checks.check(network.visible and shell.call("get_category", "collision").visible and not shell.call("get_category", "movement").visible, "compact_draws_only_pinned")
	shell.call("set_mode", Shell.Mode.OFF)
	checks.check(not network.visible, "off_draws_nothing")
	shell.call("set_pinned", "collision", false)
	shell.call("set_pinned", "network", false)
	checks.check(Array(shell.call("pinned_ids")).is_empty(), "unpin")
	shell.call("set_mode", Shell.Mode.FULL)
	shell.call("set_active_category", "lighting")
	checks.check(lighting.get("draws") > 0 and lighting.visible, "later_system_draws_when_active")
	var label: Label = shell.call("value_label", "sun")
	checks.check(label != null and label.text == "42.0 deg", "pushed_value_on_screen")
	shell.call("set_active_category", "movement")
	holder.free()

func _test_edit_mode(shell: Node3D) -> void:
	checks.check(shell.call("edit_check", "velocity") == null, "no_check_boxes_outside_edit_mode")
	var edit: Button = shell.call("panel_layer").find_child("Edit", true, false)
	edit.button_pressed = true
	await checks.settle()
	checks.check(shell.get("edit_mode"), "header_toggle_enters_edit_mode")
	var check: CheckBox = shell.call("edit_check", "velocity")
	checks.check(check != null and check.button_pressed, "check_box_per_row")
	check.button_pressed = false
	var movement: Node3D = shell.call("get_category", "movement")
	checks.check(not movement.call("is_item_enabled", "velocity") and movement.call("item_states")["velocity"] == "off", "unchecked_item_is_off")
	checks.check((shell.call("value_label", "velocity") as Label) != null, "hidden_item_stays_listed")
	movement.call("set_item_enabled", "velocity", true)
	checks.check(check.button_pressed, "check_box_follows_item_state")
	shell.set("edit_mode", false)
	checks.check(shell.call("edit_check", "velocity") == null, "leaving_edit_mode_hides_check_boxes")

func _test_providers(shell: Node3D) -> void:
	shell.call("set_mode", Shell.Mode.COMPACT)
	shell.call("refresh")
	await checks.settle()
	for key: String in ["world", "torque", "godot", "version", "tick", "fps", "ping"]:
		var label: Label = shell.call("value_label", key)
		checks.check(label != null and label.text == "-", "unknown_overview_value_shows_dash_" + key)
	shell.call("set_provider", "overview", func() -> Dictionary: return {"world": "Hub2012", "torque": Vector3(1, -2, 3), "fps": 59.6, "ping": 41.2})
	shell.call("refresh")
	var expected: Dictionary = {"world": "Hub2012", "torque": "1.00 -2.00 3.00", "fps": "60", "ping": "41 ms", "tick": "-"}
	for key: String in expected:
		checks.check((shell.call("value_label", key) as Label).text == expected[key], "overview_value_%s" % key)
	shell.call("publish", "overview", {"world": "Pushed"})
	checks.check((shell.call("value_label", "world") as Label).text == "Pushed", "overview_accepts_pushed_values")

func _test_close_button(shell: Node3D) -> void:
	shell.call("set_mode", Shell.Mode.COMPACT)
	await checks.settle()
	checks.check(shell.call("panel_layer").find_child("Close", true, false) == null, "no_close_button_in_compact")
	shell.call("set_mode", Shell.Mode.FULL)
	await checks.settle()
	var close: Button = shell.call("panel_layer").find_child("Close", true, false)
	checks.check(close != null and close.text == "x" and close.is_visible_in_tree(), "full_header_has_close_button")
	close.pressed.emit()
	await checks.settle()
	checks.check(shell.get("mode") == Shell.Mode.OFF and shell.call("panel_layer").get_child_count() == 0, "close_button_turns_shell_off")
	checks.check(not shell.call("handle_input", _key(KEY_ESCAPE, false, false)), "escape_not_bound")

func _test_overview_rows(shell: Node3D) -> void:
	shell.call("set_active_category", "overview")
	shell.call("set_provider", "overview", func() -> Dictionary: return {"tick": 7, "rows": [
		{"key": "state", "label": "State", "value": "running"}, {"key": "avatar", "label": "Avatar", "value": "Player"}]})
	shell.call("set_mode", Shell.Mode.FULL)
	await checks.settle()
	var overview: Node3D = shell.call("get_category", "overview")
	var keys: Array = overview.call("rows").map(func(row: Dictionary) -> String: return row["key"])
	checks.check(keys == ["world", "torque", "godot", "version", "tick", "fps", "ping", "host:state", "host:avatar"], "host_rows_follow_fixed_rows")
	var state: Label = shell.call("value_label", "host:state")
	checks.check(state != null and state.text == "running" and (shell.call("value_label", "host:avatar") as Label).text == "Player", "host_rows_shown_in_full")
	checks.check((shell.call("value_label", "tick") as Label).text == "7", "fixed_rows_still_shown")
	shell.call("set_mode", Shell.Mode.COMPACT)
	await checks.settle()
	checks.check(shell.call("value_label", "host:state") == null and shell.call("value_label", "tick") != null, "host_rows_absent_from_compact")
	shell.call("set_provider", "overview", func() -> Dictionary: return {})
	shell.call("set_mode", Shell.Mode.FULL)
	await checks.settle()
	checks.check(shell.call("value_label", "host:state") == null, "host_rows_follow_provider")
	var long_text: String = "Avatar: generated skinned mesh · 52-bone rig · animation tracks loaded · extra detail"
	shell.call("set_provider", "overview", func() -> Dictionary: return {"rows": [{"key": "avatar", "label": "Avatar", "value": long_text}]})
	shell.call("refresh")
	await checks.settle()
	await checks.settle()
	var avatar: Label = shell.call("value_label", "host:avatar")
	var limit: float = Style.VALUE_MAX_WIDTH * float(shell.call("ui_scale")) + 1.0
	checks.check(avatar != null and avatar.size.x <= limit and avatar.clip_text, "long_value_capped")
	checks.check(avatar != null and avatar.text == long_text and avatar.tooltip_text == long_text, "long_value_kept_in_tooltip")
	shell.call("set_provider", "overview", func() -> Dictionary: return {})
	shell.call("set_mode", Shell.Mode.OFF)
