extends RefCounted
## Owns the physical peer prediction horizon and its complete checkpoint.
## Authoritative replacement resets the horizon; accepted local prediction
## advances it. Render interpolation never writes these states.
const State = preload("movement_state.gd")
const MAX_EXTRAPOLATION: float = 0.2
var positions: Array[Vector3] = []
var ids: Array[String] = []
var states: Array[State] = []
var seconds: float = 0.0
var state_tick: int = -1

func remaining() -> float:
	return maxf(0.0, MAX_EXTRAPOLATION - seconds)

func replace(new_positions: Array[Vector3], new_ids: Array[String], new_states: Array[State], tick: int) -> void:
	if tick <= state_tick:
		return
	positions = new_positions.duplicate()
	ids = new_ids.duplicate()
	states = new_states.duplicate()
	seconds = 0.0
	state_tick = tick

func commit(new_positions: Array[Vector3], new_states: Array[State], duration: float) -> void:
	positions = new_positions
	if not states.is_empty():
		states = new_states
		seconds = minf(MAX_EXTRAPOLATION, seconds + duration)

func clear() -> void:
	positions.clear()
	ids.clear()
	states.clear()
	seconds = 0.0
	state_tick = -1

func snapshot() -> Dictionary:
	var values: Array[Dictionary] = []
	for state: State in states:
		values.append(state.snapshot())
	return {"positions": positions.duplicate(), "ids": ids.duplicate(), "states": values, "seconds": seconds, "state_tick": state_tick}

func restore(checkpoint: Dictionary) -> void:
	var restored: Array[State] = []
	for values: Dictionary in checkpoint["states"]:
		var state: State = State.new()
		state.restore(values)
		restored.append(state)
	positions = checkpoint["positions"].duplicate()
	ids = checkpoint["ids"].duplicate()
	states = restored
	seconds = checkpoint["seconds"]
	state_tick = checkpoint["state_tick"]
