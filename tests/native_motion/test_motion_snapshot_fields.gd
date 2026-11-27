extends SceneTree

## Protects: OVMotionState snapshots carry the jump counters (delay, since_contact, presses,
## contact_timer) so prediction and replay resume the jump rule, and an older snapshot without
## them restores them as 0.
## Truth: native_core::JumpState fields, the counters of the 2015 jump rule
## (Player::updateMove 0x4959a5..0x495b3f); 0 is a new actor's value.
const FIELDS: Array[String] = ["position", "velocity", "vertical_velocity", "grounded", "static_grounded",
	"player_grounded", "ceiling", "contact_time", "support_session_id",
	"jump_delay", "jump_since_contact", "jump_presses", "jump_contact_timer"]
var failures: int = 0
var checks: int = 0

func _initialize() -> void:
	var source: Object = ClassDB.instantiate("OVMotionState")
	source.set("position", Vector3(1.5, -2.5, 3.5))
	source.set("velocity", Vector3(4.0, 5.0, -6.0))
	source.set("vertical_velocity", -7.25)
	source.set("grounded", true)
	source.set("static_grounded", true)
	source.set("player_grounded", true)
	source.set("ceiling", true)
	source.set("contact_time", 0.375)
	source.set("support_session_id", "support-session-a")
	source.set("jump_delay", 7)
	source.set("jump_since_contact", 3)
	source.set("jump_presses", 2)
	source.set("jump_contact_timer", 5)
	var values: Dictionary = source.call("snapshot")
	for field: String in FIELDS:
		_check(values.has(field), "snapshot_has_" + field)

	var restored: Object = ClassDB.instantiate("OVMotionState")
	var result: Variant = restored.call("restore", values)
	_check(result is Dictionary and result.get("ok", false), "restore_reports_ok")
	for field: String in FIELDS:
		_check(restored.get(field) == source.get(field), "round_trip_" + field)
	_check(restored.call("snapshot") == values, "round_trip_snapshot_equal")

	for field: String in ["contact_time", "support_session_id"]:
		var incomplete: Dictionary = values.duplicate()
		incomplete.erase(field)
		var target: Object = ClassDB.instantiate("OVMotionState")
		target.set("position", Vector3(9, 9, 9))
		var before: Dictionary = target.call("snapshot")
		var rejected: Variant = target.call("restore", incomplete)
		_check(rejected is Dictionary and rejected.get("ok", true) == false, "missing_%s_rejected" % field)
		_check(rejected is Dictionary and rejected.get("error", "") == "motion_snapshot_field_missing" and rejected.get("field", "") == field, "missing_%s_error" % field)
		_check(target.call("snapshot") == before, "missing_%s_leaves_state" % field)

	var older: Dictionary = values.duplicate()
	for field: String in ["jump_delay", "jump_since_contact", "jump_presses", "jump_contact_timer"]:
		older.erase(field)
	var from_older: Object = ClassDB.instantiate("OVMotionState")
	from_older.set("jump_delay", 9)
	var older_result: Variant = from_older.call("restore", older)
	_check(older_result is Dictionary and older_result.get("ok", false), "older_snapshot_restores")
	_check(from_older.get("jump_delay") == 0 and from_older.get("jump_presses") == 0, "older_snapshot_zero_jump_counters")

	var peer: Object = ClassDB.instantiate("OVPeerMotionContext")
	peer.call("replace", [Vector3.ZERO], ["peer-a"], [source], 3)
	var checkpoint: Dictionary = peer.call("snapshot")
	var peer_copy: Object = ClassDB.instantiate("OVPeerMotionContext")
	var peer_result: Variant = peer_copy.call("restore", checkpoint)
	_check(peer_result is Dictionary and peer_result.get("ok", false), "peer_restore_ok")
	_check(peer_copy.call("snapshot") == checkpoint, "peer_round_trip_keeps_fields")
	var stale: Dictionary = checkpoint.duplicate(true)
	stale["states"][0].erase("contact_time")
	var empty_peer: Object = ClassDB.instantiate("OVPeerMotionContext")
	var stale_result: Variant = empty_peer.call("restore", stale)
	_check(stale_result is Dictionary and stale_result.get("ok", true) == false and stale_result.get("field", "") == "contact_time", "peer_restore_rejects_incomplete_state")
	_check(empty_peer.call("get_state_tick") == -1, "peer_rejection_leaves_context")

	print(JSON.stringify({"checks": checks, "failures": failures, "ok": failures == 0}))
	if failures == 0:
		print("NATIVE_MOTION_SNAPSHOT_FIELDS_OK")
	quit(0 if failures == 0 else 1)

func _check(ok: bool, label: String) -> void:
	checks += 1
	if not ok:
		failures += 1
		push_error(label)
