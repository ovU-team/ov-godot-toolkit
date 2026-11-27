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
## Jump counters of the 2015 jump rule (Player::updateMove), one count per
## movement call: ticks before a ground jump is allowed again (mJumpDelay),
## airborne ticks since the last jump-surface contact, the multi-jump
## press/release count, and the run-surface contact timer. A new actor starts with
## jump_since_contact 15 (the Player constructor stores 15 into the contact timer,
## 0x48c994) and the others 0, so it cannot jump in mid-air.
const JUMP_INITIAL_SINCE_CONTACT: int = 15
var jump_delay: int = 0
var jump_since_contact: int = JUMP_INITIAL_SINCE_CONTACT
var jump_presses: int = 0
var jump_contact_timer: int = 0

func snapshot() -> Dictionary:
	return {"position": position, "velocity": velocity, "vertical_velocity": vertical_velocity, "grounded": grounded, "static_grounded": static_grounded, "player_grounded": player_grounded, "ceiling": ceiling, "contact_time": contact_time, "support_session_id": support_session_id, "jump_delay": jump_delay, "jump_since_contact": jump_since_contact, "jump_presses": jump_presses, "jump_contact_timer": jump_contact_timer}

## The jump counters are optional: a snapshot without them restores a new actor's values.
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
	jump_delay = int(values.get("jump_delay", 0))
	jump_since_contact = int(values.get("jump_since_contact", JUMP_INITIAL_SINCE_CONTACT))
	jump_presses = int(values.get("jump_presses", 0))
	jump_contact_timer = int(values.get("jump_contact_timer", 0))
