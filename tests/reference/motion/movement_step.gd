extends RefCounted
## Single-mover entry into the shared world solver. Position-only peers are
## frozen contact geometry; authoritative peer trajectories belong to replay
## context. No tentative peer or local state is published on query failure.
const State = preload("movement_state.gd")
const WorldMovement = preload("world_movement_step.gd")
const PlayerContacts = preload("player_contacts.gd")
var gravity: float = WorldMovement.GRAVITY
var jump_velocity: float = WorldMovement.JUMP_SPEED
var max_fall_speed: float = WorldMovement.FALL_CAP

func advance(state: State, intent: Vector3, jump: bool, seconds: float, others: Array[Vector3], query: Callable, context: Array[State] = [], peer_seconds: float = INF) -> Dictionary:
	var states: Dictionary = {"local": state}
	var commands: Dictionary = {"local": {"interval_start": true, "interval_seconds": seconds, "intent": intent, "jump": jump, "gravity": gravity, "jump_velocity": jump_velocity, "max_fall_speed": max_fall_speed}}
	var queries: Dictionary = {"local": query}
	var prepared: Dictionary = {}
	for index: int in others.size():
		var id: String = "peer:%d" % index
		var peer: State = context[index] if index < context.size() else State.new()
		if index >= context.size():
			peer.position = others[index]
		states[id] = peer
		if index < context.size():
			commands[id] = {"interval_start": true, "interval_seconds": seconds, "jump": false, "intent": Vector3(peer.velocity.x, 0, peer.velocity.z)}
			queries[id] = query
		else:
			commands[id] = {"interval_start": false}
			queries[id] = func(origin: Vector3, _motion: Vector3, _grounded: bool) -> Dictionary:
				return {"ok": true, "position": origin, "grounded": true}
			prepared[id] = Vector3.ZERO
	# A cap inside this control is a trajectory cut, not a slower peer over the
	# whole control. Preserve the local integrator's prepared velocity across it.
	var predicted: float = minf(seconds, maxf(0.0, peer_seconds))
	for index: int in context.size():
		if index < others.size():
			commands["peer:%d" % index]["interval_seconds"] = predicted
	if predicted == 0.0:
		_freeze_peers(others.size(), commands, queries, prepared)
	var first_seconds: float = predicted if predicted > 0.0 else seconds
	var result: Dictionary = WorldMovement.advance(states, commands, queries, first_seconds, prepared)
	if not result.get("ok", false):
		return result
	var launched: bool = result["launched"]["local"]
	var impact: float = (result["impact_velocities"]["local"] as Vector3).y
	if predicted > 0.0 and predicted < seconds:
		prepared = result["prepared"]
		commands["local"]["interval_start"] = false
		_freeze_peers(others.size(), commands, queries, prepared)
		result = WorldMovement.advance(result["states"], commands, queries, seconds - predicted, prepared)
		if not result.get("ok", false):
			return result
		var local: State = result["states"]["local"]
		local.velocity = (local.position - state.position) / seconds
	var peer_positions: Array[Vector3] = []
	var peer_states: Array[State] = []
	for index: int in others.size():
		var peer: State = result["states"]["peer:%d" % index]
		peer_positions.append(peer.position)
		peer_states.append(peer)
	return {"ok": true, "state": result["states"]["local"], "jumped": launched, "impact_velocity": impact, "peer_positions": peer_positions, "peer_states": peer_states, "seconds": seconds, "intent_velocity": Vector3(intent.x, 0, intent.z), "was_grounded": state.grounded}

func _freeze_peers(count: int, commands: Dictionary, queries: Dictionary, prepared: Dictionary) -> void:
	for index: int in count:
		var id: String = "peer:%d" % index
		commands[id] = {"interval_start": false}
		prepared[id] = Vector3.ZERO
		queries[id] = func(origin: Vector3, _motion: Vector3, _grounded: bool) -> Dictionary:
			return {"ok": true, "position": origin, "grounded": true}
