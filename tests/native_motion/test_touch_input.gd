extends SceneTree

var checks: int = 0
var failures: int = 0
var expected_signals: Array[Dictionary] = []
var actual_signals: Array[Dictionary] = []
var expected: RefCounted
var actual: Object

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var extension_manager: Object = Engine.get_singleton("GDExtensionManager")
	var load_result: int = extension_manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	_check(load_result == 0 or load_result == 2, "native_toolkit_extension_loaded")
	expected = load("res://tests/native_motion/reference_touch_input.gd").new()
	actual = ClassDB.instantiate("OVTouchInput")
	_check(actual != null, "native_touch_input_registered")
	if actual == null:
		_finish()
		return
	for signal_name: String in ["movement_changed", "look_delta", "zoom_delta", "jump_requested", "console_requested"]:
		if signal_name in ["jump_requested", "console_requested"]:
			expected.connect(signal_name, _capture_no_args.bind(expected_signals, signal_name))
			actual.connect(signal_name, _capture_no_args.bind(actual_signals, signal_name))
		else:
			expected.connect(signal_name, _capture.bind(expected_signals, signal_name))
			actual.connect(signal_name, _capture.bind(actual_signals, signal_name))
	_run_traces()
	_finish()

func _capture(value: Variant, target: Array, signal_name: String) -> void:
	target.append({"signal": signal_name, "value": value})

func _capture_no_args(target: Array, signal_name: String) -> void:
	target.append({"signal": signal_name})

func _touch(index: int, position: Vector2, pressed: bool = true, canceled: bool = false) -> InputEventScreenTouch:
	var event := InputEventScreenTouch.new()
	event.index = index
	event.position = position
	event.pressed = pressed
	event.canceled = canceled
	return event

func _drag(index: int, position: Vector2, relative: Vector2) -> InputEventScreenDrag:
	var event := InputEventScreenDrag.new()
	event.index = index
	event.position = position
	event.relative = relative
	return event

func _run_traces() -> void:
	var console_rects: Array[Rect2] = [Rect2(900.0, 0.0, 100.0, 100.0)]
	var trace: Array[Dictionary] = [
		{"e": _touch(1, Vector2(100, 100)), "w": 1000.0, "r": console_rects, "t": 0.0},
		{"e": _drag(1, Vector2(130, 100), Vector2(30, 0)), "w": 1000.0, "r": console_rects, "t": 0.016},
		{"e": _drag(1, Vector2(160, 110), Vector2(30, 10)), "w": 1000.0, "r": console_rects, "t": 0.032},
		{"e": _touch(2, Vector2(700, 150)), "w": 1000.0, "r": console_rects, "t": 0.040},
		{"e": _drag(2, Vector2(720, 155), Vector2(20, 5)), "w": 1000.0, "r": console_rects, "t": 0.056},
		{"e": _touch(2, Vector2(720, 155), false), "w": 1000.0, "r": console_rects, "t": 0.060},
		{"e": _touch(1, Vector2(160, 110), false), "w": 1000.0, "r": console_rects, "t": 0.064},
		{"e": _touch(3, Vector2(100, 100)), "w": 1000.0, "r": console_rects, "t": 1.0},
		{"e": _touch(4, Vector2(200, 100)), "w": 1000.0, "r": console_rects, "t": 1.01},
		{"e": _drag(4, Vector2(240, 100), Vector2(40, 0)), "w": 1000.0, "r": console_rects, "t": 1.026},
		{"e": _drag(3, Vector2(80, 100), Vector2(-20, 0)), "w": 1000.0, "r": console_rects, "t": 1.042},
		{"e": _touch(4, Vector2(240, 100), false), "w": 1000.0, "r": console_rects, "t": 1.05},
		{"e": _touch(3, Vector2(80, 100), false), "w": 1000.0, "r": console_rects, "t": 1.06},
		{"e": _touch(5, Vector2(930, 20)), "w": 1000.0, "r": console_rects, "t": 2.0},
		{"e": _drag(5, Vector2(950, 25), Vector2(20, 5)), "w": 1000.0, "r": console_rects, "t": 2.016},
		{"e": _touch(5, Vector2(950, 25), false), "w": 1000.0, "r": console_rects, "t": 2.02},
		{"e": _touch(6, Vector2(50, 50)), "w": 1000.0, "r": console_rects, "t": 3.0},
		{"e": _touch(6, Vector2(50, 50), false, true), "w": 1000.0, "r": console_rects, "t": 3.01},
		{"e": _touch(7, Vector2(50, 50)), "w": 0.0, "r": console_rects, "t": 3.02},
		{"e": _drag(99, Vector2(1, 1), Vector2(1, 1)), "w": 1000.0, "r": console_rects, "t": 3.03},
		{"e": _touch(8, Vector2(100, 100)), "w": 1000.0, "r": console_rects, "t": 4.0},
		{"e": _touch(9, Vector2(200, 100)), "w": 1000.0, "r": console_rects, "t": 4.01},
		{"e": _touch(9, Vector2(200, 100), false), "w": 1000.0, "r": console_rects, "t": 4.02},
		{"e": _touch(8, Vector2(100, 100), false), "w": 1000.0, "r": console_rects, "t": 4.03}
	]
	for step: Dictionary in trace:
		_compare_step(step)
	_compare_production_clock()
	_compare_reset()

func _compare_step(step: Dictionary) -> void:
	var before_expected: int = expected_signals.size()
	var before_actual: int = actual_signals.size()
	var expected_result: bool = expected.call("handle_event_at", step.e, step.w, step.r, step.t)
	var actual_result: bool = actual.call("handle_event_at", step.e, step.w, step.r, step.t)
	_check(actual_result == expected_result, "handled_result_exact_%s" % str(step.e))
	_check(expected_signals.slice(before_expected) == actual_signals.slice(before_actual), "ordered_signals_exact_%s" % str(step.e))
	_check(actual.call("active_touch_count") == expected.call("active_touch_count"), "active_touch_count_exact")
	_check(actual.call("is_pinching") == expected.call("is_pinching"), "pinching_state_exact")
	_check(actual.call("was_left_finger_moved") == expected.call("was_left_finger_moved"), "left_movement_state_exact")
	_check(actual.call("get_pinch_velocity") == expected.call("get_pinch_velocity"), "pinch_velocity_exact")
	_check(actual.call("get_movement") == expected.get("_movement"), "movement_state_exact")
	for index: int in [1, 2, 3, 4, 5, 6, 7, 99]:
		_check(actual.call("is_console_touch", index) == expected.call("is_console_touch", index), "console_touch_%d_exact" % index)

func _compare_production_clock() -> void:
	var before_expected: int = expected_signals.size()
	var before_actual: int = actual_signals.size()
	var event: InputEventScreenTouch = _touch(10, Vector2(10, 10))
	var no_console_rects: Array[Rect2] = []
	var expected_result: bool = expected.call("handle_event", event, 1000.0, no_console_rects)
	var actual_result: bool = actual.call("handle_event", event, 1000.0, no_console_rects)
	_check(actual_result == expected_result, "production_clock_handled_exact")
	_check(expected_signals.slice(before_expected) == actual_signals.slice(before_actual), "production_clock_signals_exact")
	_check(actual.call("active_touch_count") == expected.call("active_touch_count"), "production_clock_state_exact")

func _compare_reset() -> void:
	expected.call("reset")
	actual.call("reset")
	_check(expected_signals == actual_signals, "reset_signal_and_trace_exact")
	_check(actual.call("active_touch_count") == 0 and expected.call("active_touch_count") == 0, "reset_clears_touches")
	_check(actual.call("get_movement") == Vector2.ZERO and expected.get("_movement") == Vector2.ZERO, "reset_clears_movement")
	_check(not actual.call("is_pinching") and not actual.call("was_left_finger_moved"), "reset_clears_gesture_flags")

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("NATIVE_TOUCH_ASSERTION_FAILED " + label)

func _finish() -> void:
	var passed: bool = failures == 0
	print(JSON.stringify({"scope": "native_touch_input_differential", "checks": checks, "failures": failures, "ok": passed}))
	if passed:
		print("NATIVE_TOUCH_INPUT_OK")
	expected = null
	actual = null
	quit(0 if passed else 1)
