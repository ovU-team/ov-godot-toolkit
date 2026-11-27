extends SceneTree

## Protects: OVMotionState snapshots carry the jump counters (delay, since_contact, presses,
## contact_timer) so prediction and replay resume the jump rule, and an older snapshot without
## them restores a new actor's values (jump_since_contact 15, the others 0). A present counter
## that is not a non-negative whole number up to INT32_MAX (the core's int) is refused
## (restore: motion_snapshot_field_invalid, state unchanged; checkpoint parse:
## authoritative_jump_counter_invalid) instead of coming back as a zeroed counter that passes the
## edge-grace test and allows a mid-air jump; the checkpoint parse reads the counters from the
## player when present and keeps the template's when absent.
## Truth: native_core::JumpState fields, the counters of the 2015 jump rule
## (Player::updateMove 0x4959a5..0x495b3f); a new actor's values are the Player constructor's
## (0x48c988..0x48cb21): contact timer (jump_since_contact) 15 (store 0x48c994), the others 0. The checkpoint and snapshot
## dictionaries below are written by hand, not produced by the code under test.
const FIELDS: Array[String] = ["position", "velocity", "vertical_velocity", "grounded", "static_grounded",
	"player_grounded", "ceiling", "contact_time", "support_session_id",
	"jump_delay", "jump_since_contact", "jump_presses", "jump_contact_timer"]
const COUNTERS: Array[String] = ["jump_delay", "jump_since_contact", "jump_presses", "jump_contact_timer"]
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
	_check(from_older.get("jump_delay") == 0 and from_older.get("jump_since_contact") == 15 and from_older.get("jump_presses") == 0 and from_older.get("jump_contact_timer") == 0, "older_snapshot_restores_new_actor_counters")
	_check(ClassDB.instantiate("OVMotionState").get("jump_since_contact") == 15, "new_state_starts_at_contact_timer_15")

	_check_counter_bounds(values)
	_check_checkpoint_counters()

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

func _check_counter_bounds(values: Dictionary) -> void:
	for field: String in COUNTERS:
		for bad: Variant in [-1, 2147483648, 1.5, "7", true, null, INF]:
			var snapshot: Dictionary = values.duplicate()
			snapshot[field] = bad
			var target: Object = ClassDB.instantiate("OVMotionState")
			target.set("jump_delay", 4)
			var before: Dictionary = target.call("snapshot")
			var result: Variant = target.call("restore", snapshot)
			var label: String = "%s_%s" % [field, str(bad)]
			_check(result is Dictionary and result.get("ok", true) == false, "bad_counter_rejected_" + label)
			_check(result is Dictionary and result.get("error", "") == "motion_snapshot_field_invalid" and result.get("field", "") == field, "bad_counter_error_" + label)
			_check(target.call("snapshot") == before, "bad_counter_leaves_state_" + label)
		for edge: int in [0, 2147483647]:
			var snapshot_ok: Dictionary = values.duplicate()
			snapshot_ok[field] = edge
			var target_ok: Object = ClassDB.instantiate("OVMotionState")
			_check(target_ok.call("restore", snapshot_ok).get("ok", false) and target_ok.get(field) == edge, "edge_counter_accepted_%s_%d" % [field, edge])
	# A counter that arrived as a JSON float (7.0) is the integer 7.
	var json_values: Dictionary = values.duplicate()
	json_values["jump_delay"] = 7.0
	var from_json: Object = ClassDB.instantiate("OVMotionState")
	_check(from_json.call("restore", json_values).get("ok", false) and from_json.get("jump_delay") == 7, "whole_float_counter_accepted")

func _wire_player() -> Dictionary:
	return {"position": [1.0, 2.0, 3.0], "velocity": [0.0, 0.0, 0.0], "rotation": [0.0, 0.0, 0.0, 1.0],
		"vertical_velocity": 0.0, "grounded": false,
		"contact_state": {"static_grounded": false, "player_grounded": false, "ceiling": false, "support_session_id": ""},
		"sequence": 2, "input_cursor": {"sequence": 2, "step_index": 0, "seconds": 0.01, "complete": true}}

func _check_checkpoint_counters() -> void:
	var snapshot: Dictionary = {"motion_revision": 1, "collision_revision": "fixture", "state_tick": 4, "world_epoch": 1,
		"session_epoch": "epoch-a", "world_id": "world-a"}
	var template: Dictionary = {"jump_delay": 9, "jump_since_contact": 8, "jump_presses": 7, "jump_contact_timer": 6}
	var parser: Object = ClassDB.instantiate("OVAuthoritativeCheckpoint")
	var present: Dictionary = _wire_player()
	present["jump_delay"] = 10
	present["jump_since_contact"] = 11
	present["jump_presses"] = 12
	present["jump_contact_timer"] = 2147483647
	var parsed: Dictionary = parser.call("parse", snapshot, present, template)
	var checkpoint: Dictionary = parsed.get("checkpoint", {})
	_check(parsed.get("ok", false) and checkpoint.get("jump_delay") == 10 and checkpoint.get("jump_since_contact") == 11
		and checkpoint.get("jump_presses") == 12 and checkpoint.get("jump_contact_timer") == 2147483647, "checkpoint_reads_present_counters")
	var absent: Dictionary = parser.call("parse", snapshot, _wire_player(), template)
	var kept: Dictionary = absent.get("checkpoint", {})
	_check(absent.get("ok", false) and kept.get("jump_delay") == 9 and kept.get("jump_contact_timer") == 6, "checkpoint_absent_counters_keep_template")
	var bare: Dictionary = parser.call("parse", snapshot, _wire_player(), {})
	_check(bare.get("ok", false) and not bare["checkpoint"].has("jump_delay"), "checkpoint_absent_counters_without_template_stay_absent")
	for field: String in COUNTERS:
		for bad: Variant in [-1, 2147483648, 2.5, "3", true, null]:
			var player: Dictionary = _wire_player()
			player[field] = bad
			var result: Dictionary = parser.call("parse", snapshot, player, template)
			_check(not result.get("ok", true) and result.get("error", "") == "authoritative_jump_counter_invalid", "checkpoint_bad_counter_rejected_%s_%s" % [field, str(bad)])

func _check(ok: bool, label: String) -> void:
	checks += 1
	if not ok:
		failures += 1
		push_error(label)
