extends RefCounted
## Explicit feet-pose checkpoint shared by authority, prediction and replay.
var position: Vector3 = Vector3.ZERO
var velocity: Vector3 = Vector3.ZERO
var vertical_velocity: float = 0.0
var grounded: bool = false
var static_grounded: bool = false
var player_grounded: bool = false
var ceiling: bool = false

func snapshot() -> Dictionary:
	return {"position": position, "velocity": velocity, "vertical_velocity": vertical_velocity, "grounded": grounded, "static_grounded": static_grounded, "player_grounded": player_grounded, "ceiling": ceiling}

func restore(values: Dictionary) -> void:
	position = values["position"]
	velocity = values["velocity"]
	vertical_velocity = values["vertical_velocity"]
	grounded = values["grounded"]
	static_grounded = values["static_grounded"]
	player_grounded = values["player_grounded"]
	ceiling = values["ceiling"]
