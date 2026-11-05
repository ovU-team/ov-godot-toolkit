extends SceneTree
## Debug shell layout: every category, at every compactness level, fits window
## sizes 800x600, 1280x720 and 2560x1440 at display scales 1 and 2 with
## reserved_top 0 and 40 (see debug_layout_checks.gd for what "fits" asserts).
## Overview is fed five host rows and Performance a full frame graph. Movement is also checked in edit mode with expanded captions and with the
## formula text panel, and a resized viewport lays the shell out again.

const Checks = preload("res://tests/debug/debug_layout_checks.gd")
const Scenarios = preload("res://tests/motion_debug/motion_scenarios.gd")
const CATEGORIES: Array[String] = ["overview", "movement", "collision", "network", "performance"]
## Wide but realistic host values.
const OVERVIEW: Dictionary = {"world": "Hub2012", "torque": Vector3(-1234.56, 2345.67, -123.45),
	"godot": Vector3(-1234.56, -123.45, -2345.67), "version": "0.51.0-dev.21", "tick": 1234567, "fps": 144, "ping": 230, "rows": OVERVIEW_ROWS}
## Five host rows after the fixed ones, as the client feeds them.
const OVERVIEW_ROWS: Array[Dictionary] = [
	{"key": "state", "label": "State", "value": "running / authoritative"},
	{"key": "source", "label": "Source", "value": "local-prediction-with-reconciliation"},
	{"key": "avatar", "label": "Avatar", "value": "Player_Male_01"},
	{"key": "terrain", "label": "Terrain", "value": "Hub2012_Underground_Terrain"},
	{"key": "material", "label": "Material", "value": "terrain.grass.dry"},
]
const HOST_ROWS: Array[Dictionary] = [
	{"key": "frame", "label": "Frame avg / p95 / p99", "value": "16.67 / 18.20 / 21.04 ms"},
	{"key": "physics", "label": "Physics", "value": "0.42 ms"},
	{"key": "nodes", "label": "Nodes", "value": "4210"},
]

var checks: RefCounted
var holder: Node3D
var run_frame: Dictionary
var network_frame: Dictionary

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	checks = Checks.new(self)
	holder = Node3D.new()
	root.add_child(holder)
	run_frame = _frame_at("run", 26)
	network_frame = _frame_at("two_player", 20)
	for category_id: String in CATEGORIES:
		await checks.layout_matrix(category_id, _feed)
	await checks.layout_matrix("movement", func(shell: Node3D) -> void:
		_feed(shell)
		shell.call("set_edit_mode", true)
		for entry_id: String in ["unb014.run_speed", "unb014.run_clamp"]:
			shell.call("get_category", "movement").call("set_caption_expanded", entry_id, true))
	await checks.layout_matrix("movement", func(shell: Node3D) -> void:
		_feed(shell)
		shell.call("get_category", "movement").set("show_formulas", true))
	await checks.layout_matrix("performance", func(shell: Node3D) -> void:
		_feed(shell)
		var frames: PackedFloat32Array = PackedFloat32Array()
		for index: int in 240:
			frames.append(16.7 + index % 40)
		shell.call("set_provider", "performance", func() -> Dictionary: return {"frame_samples": frames, "Physics": "0.42 ms"}))
	await _check_resize()
	holder.free()
	checks.finish("debug_layout")

func _frame_at(scenario: String, tick: int) -> Dictionary:
	var runner: RefCounted = Scenarios.new(scenario, holder, true)
	var frame: Dictionary = {}
	for index: int in tick:
		frame = runner.step()
	return frame

func _feed(shell: Node3D) -> void:
	shell.call("set_provider", "overview", func() -> Dictionary: return OVERVIEW)
	shell.call("set_provider", "performance", func() -> Array[Dictionary]: return HOST_ROWS)
	shell.call("publish", "motion", network_frame if shell.call("active_category_id") == "network" else run_frame)

# Resizing the viewport lays the shell out again, reducing and restoring the text scale.
func _check_resize() -> void:
	var made: Array = checks.make(Vector2i(2560, 1440), 2.0, 40.0)
	var viewport: SubViewport = made[0]
	var shell: Node3D = made[1]
	shell.call("set_active_category", "movement")
	_feed(shell)
	shell.call("set_mode", 2)
	await checks.settle()
	checks.verify(shell, Vector2i(2560, 1440), 40.0, "resize_start")
	var before: float = shell.call("ui_scale")
	viewport.size = Vector2i(800, 600)
	await checks.settle()
	checks.verify(shell, Vector2i(800, 600), 40.0, "resized_to_800x600")
	checks.check(shell.call("ui_scale") < before, "resize_reduces_scale_to_fit")
	viewport.size = Vector2i(2560, 1440)
	await checks.settle()
	checks.verify(shell, Vector2i(2560, 1440), 40.0, "resized_back")
	checks.check(is_equal_approx(shell.call("ui_scale"), before), "resize_back_restores_scale")
	viewport.free()
