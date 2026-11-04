extends SceneTree

var checks: int = 0
var failures: int = 0
var expected: Node3D
var actual: Node3D
var expected_actor: Node3D
var actual_actor: Node3D
var expected_body: MeshInstance3D
var actual_body: MeshInstance3D

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var extension_manager: Object = Engine.get_singleton("GDExtensionManager")
	var load_result: int = extension_manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	_check(load_result == 0 or load_result == 2, "native_toolkit_extension_loaded")
	var ref_script = load("res://tests/native_motion/reference_camera_rig.gd")
	expected = ref_script.new() as Node3D
	actual = ClassDB.instantiate("OVCameraRig") as Node3D
	_check(actual != null, "native_camera_rig_registered")
	if actual == null or expected == null:
		_finish()
		return

	expected_actor = Node3D.new()
	actual_actor = Node3D.new()
	root.add_child(expected_actor)
	root.add_child(actual_actor)
	expected_actor.add_child(expected)
	actual_actor.add_child(actual)

	expected_body = MeshInstance3D.new()
	actual_body = MeshInstance3D.new()
	root.add_child(expected_body)
	root.add_child(actual_body)

	_run_differential_tests()
	_finish()

func _run_differential_tests() -> void:
	_compare_constants()
	_compare_defaults()

	var custom_pivot := Vector3(0.018431, 1.687883, -0.087685)
	expected.call("configure", expected_body, custom_pivot)
	actual.call("configure", actual_body, custom_pivot)
	_compare_state("after_configure_custom_pivot")

	# Test zoom step in
	expected.call("zoom_step", 1)
	actual.call("zoom_step", 1)
	_compare_state("zoom_step_1")

	expected.call("zoom_step", 1)
	actual.call("zoom_step", 1)
	_compare_state("zoom_step_2")

	# Test zoom step 0 does nothing
	expected.call("zoom_step", 0)
	actual.call("zoom_step", 0)
	_compare_state("zoom_step_0")

	# Test zoom step out
	expected.call("zoom_step", -1)
	actual.call("zoom_step", -1)
	_compare_state("zoom_step_minus_1")

	# Test full zoom out
	expected.call("full_zoom_out")
	actual.call("full_zoom_out")
	_compare_state("full_zoom_out")

	# Step down into first-person
	for i in range(8):
		expected.call("zoom_step", 1)
		actual.call("zoom_step", 1)
	_compare_state("first_person_reached")

	# Zoom out from first person
	expected.call("zoom_step", -1)
	actual.call("zoom_step", -1)
	_compare_state("zoom_step_restore_from_first_person")

	# Toggle first person
	expected.call("toggle_first_person")
	actual.call("toggle_first_person")
	_compare_state("toggle_first_person_to_first")

	expected.call("toggle_first_person")
	actual.call("toggle_first_person")
	_compare_state("toggle_first_person_to_third")

	# Continuous zoom delta tests
	expected.call("zoom_delta", 0.05)
	actual.call("zoom_delta", 0.05)
	_compare_state("zoom_delta_positive")

	expected.call("zoom_delta", -0.05)
	actual.call("zoom_delta", -0.05)
	_compare_state("zoom_delta_negative")

	expected.call("zoom_delta", 0.0)
	actual.call("zoom_delta", 0.0)
	_compare_state("zoom_delta_zero")

	# Continuous zoom to zero
	expected.call("zoom_delta", 2.0)
	actual.call("zoom_delta", 2.0)
	_compare_state("zoom_delta_clamp_to_zero")

	expected.call("zoom_delta", -0.1)
	actual.call("zoom_delta", -0.1)
	_compare_state("zoom_delta_restore_from_zero")

	# Orbit tests (mouse movement)
	var mouse_moves: Array[Vector2] = [
		Vector2(20.0, 10.0),
		Vector2(-15.0, -25.0),
		Vector2(100.0, 50.0),
		Vector2(-200.0, -150.0),
		Vector2(500.0, 300.0),
		Vector2(-800.0, -600.0)
	]
	for move in mouse_moves:
		expected.call("orbit", move)
		actual.call("orbit", move)
		_compare_state("orbit_" + str(move))

	# Toggle look capture
	var exp_cap = expected.call("toggle_look_capture")
	var act_cap = actual.call("toggle_look_capture")
	_check(exp_cap == act_cap, "toggle_look_capture_return")
	_compare_state("toggle_look_capture")

	exp_cap = expected.call("toggle_look_capture")
	act_cap = actual.call("toggle_look_capture")
	_check(exp_cap == act_cap, "toggle_look_capture_return_2")
	_compare_state("toggle_look_capture_2")

	# Camera relative input
	var dir_test := Vector2(0.7071, -0.7071)
	var exp_in: Vector2 = expected.call("camera_relative_input", dir_test, expected_actor)
	var act_in: Vector2 = actual.call("camera_relative_input", dir_test, actual_actor)
	_check(exp_in.is_equal_approx(act_in), "camera_relative_input_exact")

	# Obstruction test
	var obstacle := Vector3(2.0, 3.0, 4.0)
	expected.call("apply_obstruction", obstacle)
	actual.call("apply_obstruction", obstacle)
	_compare_state("apply_obstruction")

	expected.call("clear_obstruction")
	actual.call("clear_obstruction")
	_compare_state("clear_obstruction")

	# Direct property mutation checks
	expected.set("pitch_radians", 1.39)
	actual.set("pitch_radians", 1.39)
	expected.call("orbit", Vector2(0.0, -100.0))
	actual.call("orbit", Vector2(0.0, -100.0))
	_compare_state("pitch_clamped_max")

	expected.set("pitch_radians", -1.39)
	actual.set("pitch_radians", -1.39)
	expected.call("orbit", Vector2(0.0, 100.0))
	actual.call("orbit", Vector2(0.0, 100.0))
	_compare_state("pitch_clamped_min")

	# Extreme mouse orbit deltas
	expected.call("orbit", Vector2(1e5, -1e5))
	actual.call("orbit", Vector2(1e5, -1e5))
	_compare_state("extreme_orbit_positive")
	var exp_yaw: float = float(expected.get("yaw_radians"))
	var exp_pitch: float = float(expected.get("pitch_radians"))
	_check(exp_yaw >= -PI and exp_yaw <= PI, "yaw_wrapped_in_range_pos")
	_check(is_equal_approx(exp_pitch, 1.4), "pitch_clamped_at_max")

	expected.call("orbit", Vector2(-1e5, 1e5))
	actual.call("orbit", Vector2(-1e5, 1e5))
	_compare_state("extreme_orbit_negative")
	exp_yaw = float(expected.get("yaw_radians"))
	exp_pitch = float(expected.get("pitch_radians"))
	_check(exp_yaw >= -PI and exp_yaw <= PI, "yaw_wrapped_in_range_neg")
	_check(is_equal_approx(exp_pitch, -1.4), "pitch_clamped_at_min")

	# Obstruction while in first-person (target_zoom == 0.0) vs third-person (target_zoom > 0.0)
	# 1. Put in first-person
	expected.call("zoom_delta", 2.0)
	actual.call("zoom_delta", 2.0)
	_check(is_equal_approx(float(actual.get("target_zoom")), 0.0), "in_first_person_before_obstruction")
	var obs_pos := Vector3(10.0, 10.0, 10.0)
	expected.call("apply_obstruction", obs_pos)
	actual.call("apply_obstruction", obs_pos)
	_compare_state("first_person_obstructed")
	var cam_nat: Camera3D = actual.get("camera") as Camera3D
	var cam_ref: Camera3D = expected.get("camera") as Camera3D
	var pivot_nat: Vector3 = actual.call("pivot_world_position")
	_check(cam_nat.global_position.is_equal_approx(pivot_nat), "first_person_camera_uses_pivot_even_when_obstructed_nat")
	_check(cam_ref.global_position.is_equal_approx(pivot_nat), "first_person_camera_uses_pivot_even_when_obstructed_ref")

	# 2. Zoom out to third-person and test obstruction
	expected.call("full_zoom_out")
	actual.call("full_zoom_out")
	_check(float(actual.get("target_zoom")) > 0.0, "in_third_person_before_obstruction")
	var obs_third := Vector3(0.0, 1.0, 0.0)
	expected.call("apply_obstruction", obs_third)
	actual.call("apply_obstruction", obs_third)
	_compare_state("third_person_obstructed")
	_check(not cam_nat.global_position.is_equal_approx(pivot_nat), "third_person_camera_does_not_use_pivot_nat")
	_check(cam_nat.global_position.is_equal_approx(cam_ref.global_position), "third_person_camera_matches_ref")

func _compare_constants() -> void:
	for prop: String in [
		"CAMERA_MAX_DISTANCE",
		"CAMERA_DEFAULT_FOV",
		"FIRST_PERSON_THRESHOLD",
		"FIRST_PERSON_RESTORE_ZOOM",
		"THIRD_PERSON_RESTORE_ZOOM",
		"MIN_PITCH",
		"MAX_PITCH",
		"LOOK_RADIANS_PER_PIXEL"
	]:
		var exp_val = expected.get(prop)
		var act_val = actual.get(prop)
		_check(exp_val != null and act_val != null and is_equal_approx(float(exp_val), float(act_val)), "constant_%s_exact" % prop)

func _compare_defaults() -> void:
	_check(is_equal_approx(float(expected.get("target_zoom")), float(actual.get("target_zoom"))), "default_target_zoom")
	_check(is_equal_approx(float(expected.get("yaw_radians")), float(actual.get("yaw_radians"))), "default_yaw_radians")
	_check(is_equal_approx(float(expected.get("pitch_radians")), float(actual.get("pitch_radians"))), "default_pitch_radians")
	_check(bool(expected.get("look_capture_enabled")) == bool(actual.get("look_capture_enabled")), "default_look_capture_enabled")
	var exp_pivot: Vector3 = expected.get("pivot_offset")
	var act_pivot: Vector3 = actual.get("pivot_offset")
	_check(exp_pivot.is_equal_approx(act_pivot), "default_pivot_offset")

func _compare_state(context: String) -> void:
	var exp_zoom: float = float(expected.get("target_zoom"))
	var act_zoom: float = float(actual.get("target_zoom"))
	_check(is_equal_approx(exp_zoom, act_zoom), "%s: target_zoom" % context)

	var exp_yaw: float = float(expected.get("yaw_radians"))
	var act_yaw: float = float(actual.get("yaw_radians"))
	_check(is_equal_approx(exp_yaw, act_yaw), "%s: yaw_radians" % context)

	var exp_pitch: float = float(expected.get("pitch_radians"))
	var act_pitch: float = float(actual.get("pitch_radians"))
	_check(is_equal_approx(exp_pitch, act_pitch), "%s: pitch_radians" % context)

	_check(bool(expected.get("look_capture_enabled")) == bool(actual.get("look_capture_enabled")), "%s: look_capture_enabled" % context)

	var exp_p_pos: Vector3 = expected.call("pivot_world_position")
	var act_p_pos: Vector3 = actual.call("pivot_world_position")
	_check(exp_p_pos.is_equal_approx(act_p_pos), "%s: pivot_world_position" % context)

	var exp_d_pos: Vector3 = expected.call("desired_world_position")
	var act_d_pos: Vector3 = actual.call("desired_world_position")
	_check(exp_d_pos.is_equal_approx(act_d_pos), "%s: desired_world_position" % context)

	var exp_cam: Camera3D = expected.get("camera") as Camera3D
	var act_cam: Camera3D = actual.get("camera") as Camera3D
	_check(exp_cam != null and act_cam != null, "%s: camera_not_null" % context)
	if exp_cam != null and act_cam != null:
		_check(exp_cam.position.is_equal_approx(act_cam.position), "%s: camera.position" % context)
		_check(exp_cam.rotation.is_equal_approx(act_cam.rotation), "%s: camera.rotation" % context)
		_check(exp_cam.fov == act_cam.fov, "%s: camera.fov" % context)
		_check(act_cam.current == true, "%s: camera.current" % context)

	if expected_actor != null and actual_actor != null:
		_check(expected_actor.rotation.is_equal_approx(actual_actor.rotation), "%s: actor.rotation" % context)

	if expected_body != null and actual_body != null:
		_check(expected_body.visible == actual_body.visible, "%s: body_visual.visible" % context)

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("CAMERA_RIG_ASSERTION_FAILED: " + label)

func _finish() -> void:
	if expected_actor != null:
		expected_actor.queue_free()
	if actual_actor != null:
		actual_actor.queue_free()
	if expected_body != null:
		expected_body.queue_free()
	if actual_body != null:
		actual_body.queue_free()

	var passed: bool = (failures == 0)
	print(JSON.stringify({"scope": "native_camera_rig_differential", "checks": checks, "failures": failures, "ok": passed}))
	if passed:
		print("NATIVE_CAMERA_RIG_OK")
	quit(0 if passed else 1)
