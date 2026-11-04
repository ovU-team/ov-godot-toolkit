extends SceneTree

const MARKER: String = "NATIVE_V2_CHECKPOINT_FIXTURE_COMPLETE"

var checks: int = 0
var failures: Array[String] = []

func _initialize() -> void:
	_run()

func _run() -> void:
	if not ClassDB.class_exists("OVNativePeerState") or not ClassDB.class_exists("OVNativeV2Transport"):
		_fail("native checkpoint classes are registered")
		_finish()
		return
	var peer: Object = ClassDB.instantiate("OVNativePeerState")
	peer.call("clear", 4)
	peer.call("enable_motion_checkpoints", true)
	peer.call("set_motion_session_epoch", "0000000000001234")
	var world: Dictionary = _world()
	_check(peer.call("receive", "world_state", world, 1000)["ok"], "checkpoint_world_ready")
	var roster: Dictionary = _identity(1)
	var roster_chunk: Dictionary = {"revision": 9, "chunk_index": 0, "chunk_count": 1, "total_actor_count": 1, "actors": [roster]}
	_check(peer.call("receive", "roster", roster_chunk, 1001)["ok"], "checkpoint_roster_ready")

	var binary: Dictionary = _chunk(21, 210, 0)
	var sidecar: Dictionary = _checkpoint(21, 210, 0)
	var sidecar_first: Dictionary = peer.call("receive_motion_checkpoint", sidecar, 1010)
	_check(sidecar_first["ok"] and sidecar_first["packets"].is_empty(), "sidecar_first_remains_pending")
	var chunk_last: Dictionary = peer.call("receive", "snapshot_chunk", binary, 1020)
	_check(chunk_last["ok"] and chunk_last["packets"].size() == 1, "chunks_after_sidecar_publish_complete_snapshot")
	var assembled: Dictionary = chunk_last["packets"][0]["body"]["body"]
	_check(assembled["players"][0]["position"] == [1.125, 2.25, 3.5] and assembled["players"][0]["rotation"] == [0.0, 0.0, 0.0, 1.0], "published_pose_uses_full_precision_checkpoint")
	_check(assembled["state_tick"] == 210 and assembled["motion_revision"] == 1 and assembled["world_epoch"] == 4 and assembled["session_epoch"] == "0000000000001234", "published_checkpoint_identity_normalized")

	var chunk_first: Dictionary = _chunk(22, 220, 0)
	var chunk_pending: Dictionary = peer.call("receive", "snapshot_chunk", chunk_first, 1030)
	_check(chunk_pending["ok"] and chunk_pending["packets"].is_empty(), "chunks_first_remain_pending_when_profile_enabled")
	var sidecar_last: Dictionary = peer.call("receive_motion_checkpoint", _checkpoint(22, 220, 0), 1040)
	_check(sidecar_last["ok"] and sidecar_last["packets"].size() == 1, "sidecar_after_chunks_publish_complete_snapshot")

	var missing_chunks: Dictionary = peer.call("receive_motion_checkpoint", _checkpoint(23, 230, 0), 1100)
	_check(missing_chunks["ok"] and missing_chunks["packets"].is_empty(), "missing_chunks_never_publish")
	var wrong_generation: Dictionary = _checkpoint(24, 240, 0)
	wrong_generation["world_generation"] = 5
	_check(not peer.call("receive_motion_checkpoint", wrong_generation, 1200)["ok"], "wrong_sidecar_generation_rejected")
	var malformed: Dictionary = _checkpoint(25, 250, 0)
	malformed["players"][0]["rotation"] = [0.0, 0.0, 0.0, 0.0]
	_check(not peer.call("receive_motion_checkpoint", malformed, 1201)["ok"], "invalid_rotation_rejected_before_publication")
	var wrong_cursor: Dictionary = _checkpoint(26, 260, 0)
	wrong_cursor["players"][0]["input_cursor"]["seconds"] = 0.051
	_check(not peer.call("receive_motion_checkpoint", wrong_cursor, 1202)["ok"], "cursor_bound_matches_authoritative_parser")
	var tick_mismatch: Dictionary = _checkpoint(27, 270, 0)
	_check(peer.call("receive_motion_checkpoint", tick_mismatch, 1203)["ok"], "tick_mismatch_sidecar_pending_until_pair")
	var mismatched_chunk: Dictionary = _chunk(27, 271, 0)
	_check(not peer.call("receive", "snapshot_chunk", mismatched_chunk, 1204)["ok"], "tick_mismatched_pair_rejected_without_publication")
	_check(peer.call("get_latest_snapshot") == 22, "malformed_or_unpaired-snapshots-do-not-advance-publication")
	var stale: Dictionary = peer.call("receive_motion_checkpoint", _checkpoint(22, 220, 0), 1210)
	_check(stale["ok"] and stale["packets"].is_empty() and peer.call("get_latest_snapshot") == 22, "stale_sidecar_does_not_republish")
	var expiring: Dictionary = _checkpoint(29, 290, 0)
	_check(peer.call("receive_motion_checkpoint", expiring, 1300)["ok"], "expiring_sidecar_pending")
	peer.call("expire", 1300 + 153848)
	var after_expiry: Dictionary = peer.call("receive", "snapshot_chunk", _chunk(29, 290, 0), 155148)
	_check(after_expiry["ok"] and after_expiry["packets"].is_empty(), "expired_sidecar_cannot_publish_late_binary_chunks")
	var multipart_peer: Object = ClassDB.instantiate("OVNativePeerState")
	multipart_peer.call("clear", 4)
	multipart_peer.call("enable_motion_checkpoints", true)
	multipart_peer.call("set_motion_session_epoch", "0000000000001234")
	multipart_peer.call("receive", "world_state", _world(), 1300)
	var roster_two: Dictionary = {"revision": 9, "chunk_index": 0, "chunk_count": 2, "total_actor_count": 2, "actors": [_identity(1)]}
	var roster_three: Dictionary = {"revision": 9, "chunk_index": 1, "chunk_count": 2, "total_actor_count": 2, "actors": [_identity(2)]}
	_check(multipart_peer.call("receive", "roster", roster_two, 1301)["ok"], "multipart_roster_first_actor")
	_check(multipart_peer.call("receive", "roster", roster_three, 1302)["ok"], "multipart_roster_second_actor")
	var duplicate_first: Dictionary = _checkpoint_for(1, 420, 0, 0, 2, 2)
	duplicate_first["snapshot_id"] = 42
	_check(multipart_peer.call("receive_motion_checkpoint", duplicate_first, 1320)["ok"], "first_duplicate_fixture_part_pending")
	_check(multipart_peer.call("receive_motion_checkpoint", duplicate_first, 1320)["ok"], "identical_duplicate_sidecar_part_is_idempotent")
	var duplicate_conflict: Dictionary = duplicate_first.duplicate(true)
	duplicate_conflict["players"][0]["position"] = [9.0, 9.0, 9.0]
	_check(not multipart_peer.call("receive_motion_checkpoint", duplicate_conflict, 1321)["ok"], "conflicting_duplicate_sidecar_part_rejected")
	var part_one: Dictionary = _checkpoint_for(2, 40, 0, 1, 2, 2)
	var part_zero: Dictionary = _checkpoint_for(1, 40, 0, 0, 2, 2)
	_check(multipart_peer.call("receive_motion_checkpoint", part_one, 1310)["packets"].is_empty(), "multipart_sidecar_part_one_pending")
	var motion_chunk_one: Dictionary = _chunk_for(2, 40, 0, 1, 2)
	var motion_chunk_zero: Dictionary = _chunk_for(1, 40, 0, 0, 2)
	_check(multipart_peer.call("receive", "snapshot_chunk", motion_chunk_one, 1311)["packets"].is_empty(), "multipart_binary_chunk_one_pending")
	_check(multipart_peer.call("receive", "snapshot_chunk", motion_chunk_zero, 1312)["packets"].is_empty(), "multipart_binary_chunk_zero_waits_for_sidecar")
	var multipart_result: Dictionary = multipart_peer.call("receive_motion_checkpoint", part_zero, 1313)
	_check(multipart_result["packets"].size() == 1, "multipart_sidecars_publish_only_when_complete")
	if multipart_result["packets"].size() == 1:
		var multipart_snapshot: Dictionary = multipart_result["packets"][0]["body"]["body"]
		_check(multipart_snapshot["players"].size() == 2 and multipart_snapshot["players"][0]["actor_handle"] == 1 and multipart_snapshot["players"][1]["actor_handle"] == 2, "multipart_players_follow_part_index_order")
	var empty_peer: Object = ClassDB.instantiate("OVNativePeerState")
	empty_peer.call("clear", 4)
	empty_peer.call("enable_motion_checkpoints", true)
	empty_peer.call("set_motion_session_epoch", "0000000000001234")
	empty_peer.call("receive", "world_state", _world(), 1350)
	var empty_roster: Dictionary = {"revision": 9, "chunk_index": 0, "chunk_count": 1, "total_actor_count": 0, "actors": []}
	_check(empty_peer.call("receive", "roster", empty_roster, 1350)["ok"], "zero_actor_roster_ready")
	var empty_chunk: Dictionary = {"snapshot_id": 41, "simulation_tick": 410, "simulation_time_us": 13120000, "roster_revision": 9, "accepted_input_seq": 0, "total_actor_count": 0, "chunk_index": 0, "chunk_count": 1, "world_ready": true, "actors": []}
	var empty_sidecar: Dictionary = {"checkpoint_profile": 1, "snapshot_id": 41, "simulation_tick": 410, "simulation_time_us": 13120000, "roster_revision": 9, "world_generation": 4, "world_id": "Hub2012", "collision_revision": "collision-9", "chunk_index": 0, "chunk_count": 1, "total_actor_count": 0, "players": []}
	_check(empty_peer.call("receive_motion_checkpoint", empty_sidecar, 1351)["ok"], "zero_actor_checkpoint_part_accepted")
	var empty_result: Dictionary = empty_peer.call("receive", "snapshot_chunk", empty_chunk, 1352)
	_check(empty_result["packets"].size() == 1 and empty_result["packets"][0]["body"]["body"]["players"].is_empty(), "zero_actor_sidecar_pairs_with_empty_binary_chunk")
	var reset_peer: Object = ClassDB.instantiate("OVNativePeerState")
	reset_peer.call("clear", 4)
	reset_peer.call("enable_motion_checkpoints", true)
	reset_peer.call("set_motion_session_epoch", "0000000000001234")
	reset_peer.call("receive", "world_state", _world(), 1400)
	reset_peer.call("receive", "roster", roster_chunk, 1401)
	reset_peer.call("receive_motion_checkpoint", _checkpoint(31, 310, 0), 1402)
	reset_peer.call("clear", 5)
	reset_peer.call("enable_motion_checkpoints", true)
	_check(reset_peer.call("receive", "world_state", _world_generation(5), 1403)["ok"], "world_transition_resets_checkpoint_assembly")
	reset_peer.call("set_motion_session_epoch", "0000000000001234")
	_check(not reset_peer.call("receive_motion_checkpoint", _checkpoint(31, 310, 0), 1404)["ok"], "old_world_sidecar_rejected_after_reset")

	var transport: Object = ClassDB.instantiate("OVNativeV2Transport")
	transport.call("enable_motion_checkpoints", true)
	var auth_body: Dictionary = {"kind": "auth_response", "body": {"ok": true, "connection_binding": "0000000000001234", "session_id": "session-1", "session_token": "token", "expires_at": int(Time.get_unix_time_from_system()) + 600, "last_input_sequence": 0}}
	var auth_bytes: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "response", auth_body, 0x1234, 0)
	var auth_result: Array = transport.call("receive_native_packet", auth_bytes, 0, 1, 2000)
	_check(transport.call("is_authenticated") and auth_result.size() == 1, "transport_authentication_establishes_checkpoint_binding")
	var world_bytes: PackedByteArray = ClassDB.class_call_static("OVNativeCodec", "encode_packet", "world_state", _world(), 0x1234, 4)
	transport.call("receive_native_packet", world_bytes, 0, 1, 2001)
	_check(transport.call("world_generation") == 4 and transport.call("get_last_packet_error") == "", "transport_accepts_32ms_world_transition")
	var envelope: Dictionary = _checkpoint(30, 300, 0)
	envelope["server_tick"] = 300
	_check(transport.call("accepts_motion_snapshot", envelope), "transport_accepts_current_binding_generation_profile")
	var json_envelope: Dictionary = JSON.parse_string(JSON.stringify(envelope))
	_check(transport.call("accepts_motion_snapshot", json_envelope), "transport_accepts_exact_json_integer_fields")
	json_envelope["players"][0]["input_cursor"]["step_index"] = 0.5
	_check(not transport.call("accepts_motion_snapshot", json_envelope), "transport_rejects_fractional_json_cursor")
	envelope["session_epoch"] = "0000000000009999"
	_check(not transport.call("accepts_motion_snapshot", envelope), "transport_rejects_stale_binding")
	envelope["session_epoch"] = "0000000000001234"
	envelope["world_epoch"] = 5
	_check(not transport.call("accepts_motion_snapshot", envelope), "transport_rejects_stale_world_generation")
	transport.call("close")
	_finish()

func _world() -> Dictionary:
	return {"world_id": "Hub2012", "world_generation": 4, "world_ready": true, "roster_revision": 9, "tick_interval": 0.078, "input_step_seconds": 0.032, "simulation_step_seconds": 0.032, "movement_speed": 5.0, "collision_revision": "collision-9", "motion_revision": 1}

func _identity(handle: int) -> Dictionary:
	return {"actor_handle": handle, "session_id": "session-%d" % handle, "player_id": "player-%d" % handle, "display_name": "Player %d" % handle, "roles": [], "skin_asset_id": "", "hair_asset_id": "", "world_id": "Hub2012"}

func _actor() -> Dictionary:
	return {"actor_handle": 1, "position": [1.0, 2.0, 3.0], "yaw_radians": 0.25, "velocity": [0.5, 0.0, -0.5], "accepted_input_seq": 0, "state_flags": 3, "animation": 1}

func _chunk(snapshot_id: int, tick: int, accepted: int) -> Dictionary:
	return {"snapshot_id": snapshot_id, "simulation_tick": tick, "simulation_time_us": tick * 32000, "roster_revision": 9, "accepted_input_seq": accepted, "total_actor_count": 1, "chunk_index": 0, "chunk_count": 1, "world_ready": true, "actors": [_actor()]}

func _chunk_for(handle: int, tick: int, accepted: int, index: int, count: int) -> Dictionary:
	var actor: Dictionary = _actor()
	actor["actor_handle"] = handle
	return {"snapshot_id": 40, "simulation_tick": tick, "simulation_time_us": tick * 32000, "roster_revision": 9, "accepted_input_seq": accepted, "total_actor_count": count, "chunk_index": index, "chunk_count": count, "world_ready": true, "actors": [actor]}

func _checkpoint(snapshot_id: int, tick: int, accepted: int) -> Dictionary:
	var checkpoint: Dictionary = _checkpoint_for(1, tick, accepted, 0, 1, 1)
	checkpoint["snapshot_id"] = snapshot_id
	checkpoint["motion_revision"] = 1
	checkpoint["session_epoch"] = "0000000000001234"
	checkpoint["world_epoch"] = 4
	checkpoint["state_tick"] = tick
	return checkpoint

func _checkpoint_for(handle: int, tick: int, accepted: int, index: int, count: int, total: int) -> Dictionary:
	var player: Dictionary = _player(handle, accepted)
	var players: Array = [player] if total > 0 else []
	return {"checkpoint_profile": 1, "snapshot_id": 40, "simulation_tick": tick, "simulation_time_us": tick * 32000, "roster_revision": 9, "world_generation": 4, "world_id": "Hub2012", "collision_revision": "collision-9", "chunk_index": index, "chunk_count": count, "total_actor_count": total, "players": players}

func _player(handle: int, accepted: int) -> Dictionary:
	return {"actor_handle": handle, "session_id": "session-%d" % handle, "player_id": "player-%d" % handle, "display_name": "Player %d" % handle, "roles": [], "skin_asset_id": "", "hair_asset_id": "", "world_id": "Hub2012", "position": [1.125, 2.25, 3.5], "velocity": [0.5, 0.0, -0.5], "rotation": [0.0, 0.0, 0.0, 1.0], "vertical_velocity": -0.25, "grounded": true, "contact_state": {"static_grounded": true, "player_grounded": false, "ceiling": false, "support_session_id": ""}, "sequence": accepted, "input_cursor": {"sequence": accepted, "step_index": 0, "seconds": 0.0, "complete": true}}

func _world_generation(generation: int) -> Dictionary:
	var world: Dictionary = _world()
	world["world_generation"] = generation
	return world

func _check(ok: bool, label: String) -> void:
	checks += 1
	if not ok:
		_fail(label)

func _fail(message: String) -> void:
	failures.append(message)

func _finish() -> void:
	var ok: bool = failures.is_empty()
	print(JSON.stringify({"fixture": "native_v2_checkpoint", "ok": ok, "checks": checks, "failures": failures, "marker": MARKER}))
	quit(0 if ok else 1)
