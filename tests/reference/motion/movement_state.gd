extends RefCounted
## Explicit feet-pose checkpoint shared by authority, prediction and replay.
var position: Vector3 = Vector3.ZERO
var velocity: Vector3 = Vector3.ZERO
var vertical_velocity: float = 0.0
var grounded: bool = false
var static_grounded: bool = false
var player_grounded: bool = false
var ceiling: bool = false
var contact_time: float = 0.0
var support_session_id: String = ""

func snapshot() -> Dictionary:
	return {"position": position, "velocity": velocity, "vertical_velocity": vertical_velocity, "grounded": grounded, "static_grounded": static_grounded, "player_grounded": player_grounded, "ceiling": ceiling, "contact_time": contact_time, "support_session_id": support_session_id}

func restore(values: Dictionary) -> void:
	position = values["position"]
	velocity = values["velocity"]
	vertical_velocity = values["vertical_velocity"]
	grounded = values["grounded"]
	static_grounded = values["static_grounded"]
	player_grounded = values["player_grounded"]
	ceiling = values["ceiling"]
	contact_time = values["contact_time"]
	support_session_id = values["support_session_id"]
