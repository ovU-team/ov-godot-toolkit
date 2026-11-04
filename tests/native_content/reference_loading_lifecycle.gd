extends Node
## Readiness owner, independent of product navigation and package acquisition.
## Every completion carries the token returned by begin_*; terminal operations
## reject further reports, including callbacks from a cancelled same-world load.
## Pilot contract: bind_loading_operation(owner, token, destination) installs
## set_loading_blocked(bool) before travel. Report terrain/collision/spawn/settings
## only after preparation; online/overlay mean authority readiness and baseline
## overlay application, not a sent acknowledgement. activate_loading_operation(token)
## exposes the prepared world without input, then reports frame after post-draw.

signal changed(snapshot: Dictionary)
signal preparation_requested(token: int, world: Dictionary, destination: Dictionary)
signal activation_requested(token: int)
signal completed(token: int, destination: Dictionary)
signal startup_completed(token: int)
signal recovery_requested(token: int, reason: String)
signal movement_gate_changed(blocked: bool)

enum Phase { IDLE, STARTUP, ACQUIRE, VERIFY, MOUNT, PREPARE, ACTIVATE, READY, FAILED, CANCELLED }

var generation: int = 0
var phase: Phase = Phase.IDLE
var destination: Dictionary = {}
var gates: Dictionary = {}
var restart_required: bool = false
var movement_blocked: bool = true
var detail: Dictionary = {}
var _online: bool = false

func begin_startup() -> int:
	_begin({}, Phase.STARTUP)
	gates = {"resources": false, "settings": false, "menu": false}
	_publish()
	return generation

func begin_destination(target: Dictionary, online: bool = false) -> int:
	_online = online
	_begin(target, Phase.ACQUIRE)
	gates = {"resources": false, "terrain": false, "collision": false,
		"spawn": false, "settings": false, "online": not online, "overlay": not online}
	if restart_required:
		fail(generation, "restart_required_after_mount_failure")
	elif String(target.get("world_id", "")).strip_edges().is_empty():
		fail(generation, "destination_missing_world_id")
	else:
		_publish()
	return generation

func _begin(target: Dictionary, next_phase: Phase) -> void:
	generation += 1
	destination = target.duplicate(true)
	phase = next_phase
	detail = {}
	movement_blocked = true
	movement_gate_changed.emit(true)

func is_current(token: int) -> bool:
	return token == generation and phase in [
		Phase.STARTUP, Phase.ACQUIRE, Phase.VERIFY, Phase.MOUNT, Phase.PREPARE, Phase.ACTIVATE]

## Delivery alone owns these stages; progress is measured bytes, never time.
func delivery_progress(token: int, progress: Dictionary) -> bool:
	if not is_current(token) or phase not in [Phase.ACQUIRE, Phase.VERIFY, Phase.MOUNT]:
		return false
	var next: Phase
	match String(progress.get("stage", "")):
		"acquire": next = Phase.ACQUIRE
		"verify": next = Phase.VERIFY
		"mount": next = Phase.MOUNT
		_: return false
	phase = next
	detail = progress.duplicate(true)
	_publish()
	return true

## Call only from the existing delivery service's verified-and-mounted outcome.
func resources_mounted(token: int, world: Dictionary) -> bool:
	if not is_current(token) or phase not in [Phase.ACQUIRE, Phase.VERIFY, Phase.MOUNT]:
		return false
	gates["resources"] = true
	phase = Phase.PREPARE
	detail = {}
	_publish()
	if not is_current(token) or phase != Phase.PREPARE:
		return false
	preparation_requested.emit(token, world.duplicate(true), destination.duplicate(true))
	return true

## Bounded transition: after dropping old collision/resource references, the
## pilot releases WorldRoot here before instantiating any candidate resources.
## No unmount is attempted; PCK mount identity belongs to product delivery.
func release_world(token: int, world_root: Node) -> bool:
	if not is_current(token) or phase != Phase.PREPARE:
		return false
	for child: Node in world_root.get_children():
		world_root.remove_child(child)
		child.free()
	return true

func report(token: int, gate: String, ready: bool) -> bool:
	if not is_current(token):
		return false
	if gate == "frame":
		if phase != Phase.ACTIVATE:
			return false
		if not ready:
			fail(token, "first_usable_frame_failed")
		else:
			phase = Phase.READY
			movement_blocked = false
			movement_gate_changed.emit(false)
			_publish()
			if generation == token and phase == Phase.READY:
				completed.emit(token, destination.duplicate(true))
		return true
	if phase not in [Phase.STARTUP, Phase.PREPARE] or not gates.has(gate):
		return false
	# World resources cannot be self-certified by the pilot.
	if phase == Phase.PREPARE and gate == "resources":
		return false
	if not ready:
		fail(token, gate + "_not_ready")
		return true
	gates[gate] = true
	_publish()
	if not is_current(token) or phase not in [Phase.STARTUP, Phase.PREPARE]:
		return false
	if gates.values().has(false):
		return true
	if phase == Phase.STARTUP:
		phase = Phase.READY
		_publish()
		if generation == token and phase == Phase.READY:
			startup_completed.emit(token)
	else:
		phase = Phase.ACTIVATE
		_publish()
		if is_current(token) and phase == Phase.ACTIVATE:
			activation_requested.emit(token)
	return true

func fail(token: int, reason: String, requires_restart: bool = false) -> bool:
	if token != generation or phase in [Phase.IDLE, Phase.FAILED, Phase.CANCELLED]:
		return false
	restart_required = restart_required or requires_restart
	phase = Phase.FAILED
	detail = {"reason": reason}
	movement_blocked = true
	movement_gate_changed.emit(true)
	_publish()
	if generation == token and phase == Phase.FAILED:
		recovery_requested.emit(token, reason)
	return true

func cancel() -> void:
	if phase in [Phase.IDLE, Phase.CANCELLED]:
		return
	phase = Phase.CANCELLED
	detail = {"reason": "cancelled"}
	movement_blocked = true
	movement_gate_changed.emit(true)
	var token: int = generation
	_publish()
	if generation == token and phase == Phase.CANCELLED:
		recovery_requested.emit(token, "cancelled")

func retry() -> int:
	if phase not in [Phase.FAILED, Phase.CANCELLED] or restart_required:
		return -1
	return begin_destination(destination, _online)

func snapshot() -> Dictionary:
	return {"token": generation, "stage": Phase.keys()[phase].to_lower(),
		"destination": destination.duplicate(true), "gates": gates.duplicate(),
		"movement_blocked": movement_blocked, "restart_required": restart_required,
		"detail": detail.duplicate(true)}

func _publish() -> void:
	changed.emit(snapshot())
