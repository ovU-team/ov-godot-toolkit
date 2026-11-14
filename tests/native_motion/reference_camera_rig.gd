extends Node3D
## Test-only reference copied from the client's avatar/controls/camera_rig.gd (SHA-256 b2ec3946a740f95ea2304876d81ab285e60bea7e2b01ee07b4910d6230392ffa).

## Torque-style camera following avatar yaw, plus discrete zoom.
## Provenance: AvatarMale PlayerData sets cameraMaxDist=15, cameraMinDist=0,
## cameraDefaultFov=90, and min/max look angles -1.4/+1.4. Source camera
## smoothing/interpolation is not recovered, so zoom applies directly here.

const CAMERA_MAX_DISTANCE: float = 15.0
const CAMERA_DEFAULT_FOV: float = 90.0
const FIRST_PERSON_THRESHOLD: float = 0.03124
const FIRST_PERSON_RESTORE_ZOOM: float = 0.25
const THIRD_PERSON_RESTORE_ZOOM: float = 0.03125
const MIN_PITCH: float = -1.4
const MAX_PITCH: float = 1.4
## gameMode.bind.cs: getMouseAdjustAmount scales by FOV/90 * 0.01 * default sensitivity 0.75.
const LOOK_RADIANS_PER_PIXEL: float = 0.0075

var camera: Camera3D
var body_visual: Node3D
var target_zoom: float = 1.0
var yaw_radians: float = 0.0
var pitch_radians: float = -0.21
## Tab/Equip Mode equivalent: allow continuous mouse look without a held button.
var look_capture_enabled: bool = false
var pivot_offset: Vector3 = Vector3(0.0, 1.687883, -0.087685)
var _obstructed_position: Vector3 = Vector3.ZERO
var _has_obstruction: bool = false

func _init() -> void:
	name = "PilotCameraRig"
	position = Vector3.ZERO
	camera = Camera3D.new()
	camera.name = "ThirdPersonCamera"
	camera.current = true
	camera.fov = CAMERA_DEFAULT_FOV
	add_child(camera)

func configure(visual: Node3D, recovered_pivot: Vector3 = Vector3(0.018431, 1.687883, -0.087685)) -> void:
	body_visual = visual
	pivot_offset = recovered_pivot
	_update_camera_transform()

func orbit(relative: Vector2) -> void:
	# Torque mouse yaw rotates the player body; the camera follows behind it.
	# gameMode.bind.cs scales mouse movement by sensitivity and the current FOV.
	# GameSettings persists the value; isolated consumers retain the source default.
	var sensitivity: float = float(ProjectSettings.get_setting("application/config/mouse_sensitivity", 0.75))
	var look_scale: float = 0.01 * clampf(sensitivity, 0.0, 10.0) * camera.fov / CAMERA_DEFAULT_FOV
	var yaw_delta: float = relative.x * look_scale
	yaw_radians = wrapf(yaw_radians - yaw_delta, -PI, PI)
	if get_parent() is Node3D:
		(get_parent() as Node3D).rotate_y(-yaw_delta)
	# Mouse-up has negative relative Y and raises the view, matching Torque pitch.
	pitch_radians = clampf(pitch_radians - relative.y * look_scale, MIN_PITCH, MAX_PITCH)
	_update_camera_transform()

func zoom_step(direction: int) -> void:
	if direction == 0:
		return
	if direction > 0:
		if target_zoom > 0.0:
			target_zoom *= 0.5
			if target_zoom < FIRST_PERSON_THRESHOLD:
				target_zoom = 0.0
	else:
		if target_zoom == 0.0:
			target_zoom = THIRD_PERSON_RESTORE_ZOOM
		else:
			target_zoom = minf(target_zoom * 2.0, 1.0)
	_update_camera_transform()

## TODO: Continuous gesture zoom with velocity scaling and threshold clamping
func zoom_delta(amount: float) -> void:
	if is_zero_approx(amount):
		return
	if target_zoom == 0.0 and amount < 0.0:
		target_zoom = THIRD_PERSON_RESTORE_ZOOM
	else:
		target_zoom = clampf(target_zoom - amount, 0.0, 1.0)
	if target_zoom < FIRST_PERSON_THRESHOLD and amount > 0.0:
		target_zoom = 0.0
	if body_visual != null:
		body_visual.visible = target_zoom != 0.0
	_update_camera_transform()

func toggle_first_person() -> void:
	if target_zoom == 0.0:
		target_zoom = FIRST_PERSON_RESTORE_ZOOM
	else:
		target_zoom = 0.0
	_update_camera_transform()

func full_zoom_out() -> void:
	if target_zoom != 0.0:
		zoom_step(-1)
	target_zoom = 1.0
	_update_camera_transform()

func toggle_look_capture() -> bool:
	look_capture_enabled = not look_capture_enabled
	return look_capture_enabled

func camera_relative_input(direction: Vector2, _actor: Node3D) -> Vector2:
	# Torque W/S and strafe binds use avatar-local axes; camera follows avatar yaw.
	return direction

func desired_world_position() -> Vector3:
	var distance: float = CAMERA_MAX_DISTANCE * target_zoom
	var pitch_basis: Basis = Basis(Vector3.RIGHT, pitch_radians)
	return to_global(pivot_offset + pitch_basis * Vector3(0.0, 0.0, distance))

func pivot_world_position() -> Vector3:
	return to_global(pivot_offset)

func apply_obstruction(world_position: Vector3) -> void:
	_obstructed_position = world_position
	_has_obstruction = true
	_update_camera_transform()

func clear_obstruction() -> void:
	_has_obstruction = false
	_update_camera_transform()

func _update_camera_transform() -> void:
	if camera == null:
		return
	if _has_obstruction and target_zoom > 0.0:
		camera.global_position = _obstructed_position
	else:
		camera.position = to_local(desired_world_position())
	var target: Vector3 = pivot_world_position()
	if target_zoom == 0.0:
		camera.position = to_local(target)
		camera.rotation = Vector3(pitch_radians, 0.0, 0.0)
	else:
		camera.look_at(target, Vector3.UP)
	if body_visual != null:
		body_visual.visible = target_zoom != 0.0
