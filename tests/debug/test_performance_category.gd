extends SceneTree
## Performance category: registered with the built-in categories, shows engine
## values it reads itself ("-" when the sampler has none) and host provider rows,
## and its panels fit every window size, display scale and reserved band at
## every compactness level, with and without host rows.

const Checks = preload("res://tests/debug/debug_layout_checks.gd")
const Categories = preload("res://addons/ov_toolkit/resources/debug/debug_categories.gd")
const CATEGORY_ID: String = "performance"
## The client's current F3 panel content, as a host would feed it.
const HOST_ROWS: Array[Dictionary] = [
	{"key": "frame", "label": "Frame avg / p95 / p99", "value": "16.67 / 18.20 / 21.04 ms"},
	{"key": "max", "label": "Max / jitter", "value": "33.40 / 1.20 ms"},
	{"key": "physics", "label": "Physics", "value": "0.42 ms"},
	{"key": "primitives", "label": "Primitives", "value": "182340"},
	{"key": "nodes", "label": "Nodes", "value": "4210"},
]

var checks: RefCounted

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	checks = Checks.new(self)
	var ids: Array[String] = []
	for category: Node3D in Categories.create_all():
		ids.append(category.get("id"))
		category.free()
	checks.check(ids.count(CATEGORY_ID) == 1, "registered_once")
	await _check_provider()
	await checks.layout_matrix(CATEGORY_ID)
	await checks.layout_matrix(CATEGORY_ID, func(shell: Node3D) -> void:
		shell.call("set_provider", CATEGORY_ID, func() -> Array[Dictionary]: return HOST_ROWS))
	checks.finish("debug_performance_category")

func _check_provider() -> void:
	var made: Array = checks.make(Vector2i(1280, 720), 1.0, 0.0)
	var shell: Node3D = made[1]
	shell.call("set_active_category", CATEGORY_ID)
	shell.call("set_mode", 2)
	var category: Node3D = shell.call("get_category", CATEGORY_ID)
	shell.call("refresh")
	await checks.settle()
	for key: String in ["fps", "frame_ms", "draw_calls", "memory"]:
		var label: Label = shell.call("value_label", key)
		checks.check(label != null and label.text != "-" and label.text != "", "engine_value_read_" + key)
	category.set("engine_sampler", func() -> Dictionary: return {"fps": "60"})
	shell.call("refresh")
	checks.check(category.call("value_text", "fps") == "60" and category.call("value_text", "memory") == "-", "missing_engine_value_shows_unknown")
	shell.call("set_provider", CATEGORY_ID, func() -> Array[Dictionary]: return HOST_ROWS)
	await checks.settle()
	for row: Dictionary in HOST_ROWS:
		var label: Label = shell.call("value_label", "host:" + row["key"])
		checks.check(label != null and label.text == row["value"], "host_row_on_screen_" + row["key"])
	shell.call("set_provider", CATEGORY_ID, func() -> Dictionary: return {"Ping": null})
	await checks.settle()
	checks.check(shell.call("value_label", "host:frame") == null, "host_rows_follow_provider")
	var ping: Label = shell.call("value_label", "host:Ping")
	checks.check(ping != null and ping.text == "-", "missing_host_value_shows_unknown")
	made[0].free()
