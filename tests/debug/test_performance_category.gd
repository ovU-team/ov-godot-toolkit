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
	await _check_graph()
	await checks.layout_matrix(CATEGORY_ID)
	await checks.layout_matrix(CATEGORY_ID, func(shell: Node3D) -> void:
		shell.call("set_provider", CATEGORY_ID, func() -> Array[Dictionary]: return HOST_ROWS))
	await checks.layout_matrix(CATEGORY_ID, func(shell: Node3D) -> void:
		shell.call("set_provider", CATEGORY_ID, func() -> Dictionary: return {"frame_samples": _full_samples()}))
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

func _full_samples() -> PackedFloat32Array:
	var samples: PackedFloat32Array = PackedFloat32Array()
	for index: int in 240:
		samples.append(16.7 + 30.0 * absf(sin(index * 0.21)))
	return samples

func _check_graph() -> void:
	var made: Array = checks.make(Vector2i(1280, 720), 1.0, 0.0)
	var shell: Node3D = made[1]
	shell.call("set_active_category", CATEGORY_ID)
	shell.call("set_mode", 2)
	var category: Node3D = shell.call("get_category", CATEGORY_ID)
	await checks.settle()
	var graph: Control = shell.call("panel_layer").find_child("FrameGraph", true, false)
	checks.check(graph != null and graph.is_visible_in_tree(), "graph_above_rows")
	var rows_y: float = (shell.call("value_label", "fps") as Label).global_position.y
	checks.check(graph.global_position.y + graph.size.y <= rows_y, "graph_before_rows")
	checks.check(is_equal_approx(graph.custom_minimum_size.y, 4.0 * ceilf(ThemeDB.fallback_font.get_height(shell.call("panel_font_size")))), "graph_height_from_font")
	var given: PackedFloat32Array = PackedFloat32Array([10.0, 16.7, 33.3, 5.0, 60.0])
	shell.call("set_provider", CATEGORY_ID, func() -> Dictionary: return {"frame_samples": given})
	await checks.settle()
	var points: PackedVector2Array = graph.call("points")
	checks.check(points.size() == given.size(), "one_point_per_sample")
	var top: float = maxf(50.0, 60.0)
	for index: int in given.size():
		var expected: Vector2 = Vector2(graph.size.x * index / 239.0, graph.size.y - given[index] / top * graph.size.y)
		checks.check(points[index].is_equal_approx(expected), "point_matches_sample_%d" % index)
	checks.check(graph.references.size() == 2 and is_equal_approx(graph.references[0], 16.7) and is_equal_approx(graph.references[1], 33.3), "reference_lines")
	checks.check(shell.call("value_label", "host:frame_samples") == null, "frame_samples_is_not_a_row")
	shell.call("set_provider", CATEGORY_ID, func() -> Dictionary: return {"rows": HOST_ROWS, "frame_samples": given})
	await checks.settle()
	graph = shell.call("panel_layer").find_child("FrameGraph", true, false)
	var labelled: Label = shell.call("value_label", "host:nodes")
	checks.check(labelled != null and labelled.text == "4210" and graph.call("points").size() == given.size(), "rows_and_samples_in_one_dictionary")
	shell.call("set_provider", CATEGORY_ID, Callable())
	category.call("record_frame", 12.0)
	checks.check(category.call("frame_samples").size() >= 1 and is_equal_approx(category.call("frame_samples")[-1], 12.0), "records_engine_frames_without_host")
	for index: int in 300:
		category.call("record_frame", 20.0)
	checks.check(category.call("frame_samples").size() == 240, "keeps_last_240")
	checks.check(graph.call("points").size() == 240, "full_graph_draws_240_points")
	made[0].free()
