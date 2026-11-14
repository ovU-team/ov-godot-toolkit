extends RefCounted
## Test-only reference copied from the client's avatar/controls/touch_input.gd (SHA-256 0f67363de934975d733a240929c23d713d0a72511428cc4d57982a40d581c49e). Only the clock injection in handle_event_at is added; event semantics remain the extracted source.


## TODO: Touch and gesture input adapter with phone pinch zoom, dynamic movement handoff, velocity estimation, and sudden tap debounce.
## NOTE: Conforms to camera-gestures contract: single-finger drag on right half pans camera, two-finger pinch zooms, trackpad pinch/pan support.

signal movement_changed(direction: Vector2)
signal look_delta(relative: Vector2)
signal zoom_delta(amount: float)
signal jump_requested
signal console_requested

const LEFT_ZONE: String = "move"
const RIGHT_ZONE: String = "look"
const PINCH_ZONE: String = "pinch"
const JOYSTICK_RADIUS: float = 78.0
const JOYSTICK_DEADZONE: float = 0.08
const PINCH_THRESHOLD: float = 12.0 # Minimum pixel distance delta to engage pinch
const PINCH_VELOCITY_THRESHOLD: float = 35.0 # Minimum radial speed in px/sec
const DEBOUNCE_TIME: float = 0.09 # 90ms debounce window for sudden two-finger taps
const PINCH_SENSITIVITY: float = 0.006

var _touches: Dictionary = {}
var _movement: Vector2 = Vector2.ZERO
var _left_finger_moved: bool = false
var _is_pinching: bool = false
var _pinch_start_dist: float = 0.0
var _last_pinch_dist: float = 0.0
var _pinch_velocity: float = 0.0
var _two_finger_start_time: float = 0.0
var _pending_two_finger_tap: bool = false

func handle_event(event: InputEvent, viewport_width: float, console_rects: Array[Rect2] = []) -> bool:
	return handle_event_at(event, viewport_width, console_rects, Time.get_ticks_usec() / 1_000_000.0)

func handle_event_at(event: InputEvent, viewport_width: float, console_rects: Array[Rect2], now: float) -> bool:
	if viewport_width <= 0.0:
		return false

	if event is InputEventScreenTouch:
		var touch: InputEventScreenTouch = event as InputEventScreenTouch
		if touch.pressed and not touch.canceled:
			if _contains_point(console_rects, touch.position):
				_touches[touch.index] = {
					"zone": "console", "start": touch.position, "current": touch.position,
					"last_pos": touch.position, "time": now, "last_time": now, "velocity": Vector2.ZERO
				}
				console_requested.emit()
				return true

			var is_right: bool = touch.position.x >= viewport_width * 0.5
			var zone: String = RIGHT_ZONE if is_right else LEFT_ZONE
			_touches[touch.index] = {
				"zone": zone, "start": touch.position, "current": touch.position,
				"last_pos": touch.position, "time": now, "last_time": now, "velocity": Vector2.ZERO
			}

			if _touches.size() == 1:
				_is_pinching = false
				_left_finger_moved = false
				_pending_two_finger_tap = false
				jump_requested.emit()
				if zone == LEFT_ZONE:
					_update_movement()
				return true

			elif _touches.size() == 2:
				# TODO: When two fingers tap, dynamically determine if left finger was used for movement before
				if _left_finger_moved:
					# Left thumb was actively driving movement; allow dual-stick control (move + look)
					_is_pinching = false
					_pending_two_finger_tap = false
					jump_requested.emit()
				else:
					# Sudden two-finger tap or pinch before movement was established: apply debounce
					_pending_two_finger_tap = true
					_two_finger_start_time = now
					var indices: Array = _touches.keys()
					var p1: Vector2 = _touches[indices[0]]["current"]
					var p2: Vector2 = _touches[indices[1]]["current"]
					_pinch_start_dist = (p1 - p2).length()
					_last_pinch_dist = _pinch_start_dist
					_pinch_velocity = 0.0
					jump_requested.emit()
				return true

			return true

		if _touches.has(touch.index):
			var existing: Dictionary = _touches[touch.index]
			if str(existing.get("zone", "")) == "console":
				_touches.erase(touch.index)
				return true
			_release_touch(touch.index)
			return true
		return false

	if event is InputEventScreenDrag:
		var drag: InputEventScreenDrag = event as InputEventScreenDrag
		if not _touches.has(drag.index):
			return false
		var touch_state: Dictionary = _touches[drag.index]
		if str(touch_state.get("zone", "")) == "console":
			return true

		# Update position and estimated touch velocity
		var dt: float = maxf(0.001, now - float(touch_state.get("last_time", now)))
		var instant_vel: Vector2 = (drag.position - (touch_state.get("last_pos", drag.position) as Vector2)) / dt
		touch_state["velocity"] = ((touch_state.get("velocity", Vector2.ZERO) as Vector2) * 0.6) + (instant_vel * 0.4)
		touch_state["current"] = drag.position
		touch_state["last_pos"] = drag.position
		touch_state["last_time"] = now
		_touches[drag.index] = touch_state

		# Handle two-finger pinch zoom
		# TODO: When left finger was used for movement before, dual-stick is preserved (move + look).
		# Otherwise, two touches evaluate pinch zoom with radial velocity and debounce.
		if _touches.size() >= 2 and not _left_finger_moved:
			var keys: Array = _touches.keys()
			var t1: Dictionary = _touches[keys[0]]
			var t2: Dictionary = _touches[keys[1]]
			var p1: Vector2 = t1["current"]
			var p2: Vector2 = t2["current"]
			var current_dist: float = (p1 - p2).length()

			if current_dist > 1.0:
				var u: Vector2 = (p1 - p2).normalized()
				var v_rel: Vector2 = (t1["velocity"] as Vector2) - (t2["velocity"] as Vector2)
				var v_radial: float = v_rel.dot(u)
				_pinch_velocity = lerpf(_pinch_velocity, v_radial, 0.4)

			if not _is_pinching:
				var dist_delta: float = absf(current_dist - _pinch_start_dist)
				var radial_active: bool = absf(_pinch_velocity) > PINCH_VELOCITY_THRESHOLD
				if dist_delta > PINCH_THRESHOLD and radial_active:
					_is_pinching = true
					_pending_two_finger_tap = false
					_movement = Vector2.ZERO
					movement_changed.emit(_movement)
					_last_pinch_dist = current_dist

			if _is_pinching:
				var dist_change: float = current_dist - _last_pinch_dist
				var zoom_amount: float = (dist_change * PINCH_SENSITIVITY) + (_pinch_velocity * dt * PINCH_SENSITIVITY * 0.5)
				zoom_delta.emit(zoom_amount)
				_last_pinch_dist = current_dist
				return true

			# If dual-stick active (left moved before, not pinching)
			if str(touch_state.get("zone", "")) == LEFT_ZONE:
				_update_movement()
			else:
				look_delta.emit(drag.relative)
			return true

		# Single touch drag
		if str(touch_state.get("zone", "")) == LEFT_ZONE:
			_update_movement()
			if _movement.length() > JOYSTICK_DEADZONE:
				_left_finger_moved = true
		else:
			# Single finger drag on right half pans the camera
			look_delta.emit(drag.relative)
		return true

	return false

func reset() -> void:
	_touches.clear()
	_movement = Vector2.ZERO
	_left_finger_moved = false
	_is_pinching = false
	_pinch_velocity = 0.0
	_pending_two_finger_tap = false
	movement_changed.emit(_movement)

func active_touch_count() -> int:
	return _touches.size()

func is_pinching() -> bool:
	return _is_pinching

func was_left_finger_moved() -> bool:
	return _left_finger_moved

func get_pinch_velocity() -> float:
	return _pinch_velocity

func is_console_touch(index: int) -> bool:
	if not _touches.has(index):
		return false
	return str((_touches[index] as Dictionary).get("zone", "")) == "console"

func _update_movement() -> void:
	for value: Variant in _touches.values():
		var state: Dictionary = value
		if str(state.get("zone", "")) != LEFT_ZONE:
			continue
		var origin: Vector2 = state.get("start", Vector2.ZERO)
		var current: Vector2 = state.get("current", origin)
		var offset: Vector2 = (current - origin) / JOYSTICK_RADIUS
		_movement = offset.limit_length(1.0)
		if _movement.length() < JOYSTICK_DEADZONE:
			_movement = Vector2.ZERO
		movement_changed.emit(_movement)
		return
	_movement = Vector2.ZERO
	movement_changed.emit(_movement)

func _release_touch(index: int) -> void:
	var state: Dictionary = _touches.get(index, {})
	_touches.erase(index)
	if _touches.size() < 2:
		_is_pinching = false
		_pinch_velocity = 0.0
		_pending_two_finger_tap = false
	if str(state.get("zone", "")) == LEFT_ZONE:
		_update_movement()

func _contains_point(rects: Array[Rect2], point: Vector2) -> bool:
	for rect: Rect2 in rects:
		if rect.has_point(point):
			return true
	return false
