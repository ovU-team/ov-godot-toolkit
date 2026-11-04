extends SceneTree

## Differential admission checks for the native-v2 roster/world/motion boundary.
const ReferencePeerState: Script = preload("res://tests/native_transport/reference/native_peer_state.gd")
const MARKER: String = "NATIVE_V2_PEER_STATE_FIXTURE_COMPLETE"

var failures: Array[String] = []
var checks: int = 0

func _initialize() -> void:
	if not ClassDB.class_exists("OVNativePeerState"):
		_fail("OVNativePeerState is not registered")
		_finish()
		return
	var native: Object = ClassDB.instantiate("OVNativePeerState")
	var reference: RefCounted = ReferencePeerState.new()
	native.clear(4)
	reference.clear(4)
	var world: Dictionary = {
		"world_id": "Hub2012", "world_generation": 4, "world_ready": true,
		"roster_revision": 9, "tick_interval": 0.078, "input_step_seconds": 0.032,
		"simulation_step_seconds": 1.0 / 60.0, "movement_speed": 5.0,
	}
	_compare_receive(native, reference, "world_state", world, 1000000, "valid world accepted")
	var roster_bodies: Array[Dictionary] = []
	for handle: int in range(1, 8):
		roster_bodies.append({
			"revision": 9, "chunk_index": handle - 1, "chunk_count": 7,
			"total_actor_count": 7, "actors": [_identity(handle)],
		})
	for body: Dictionary in roster_bodies:
		_compare_receive(native, reference, "roster", body, 1000001, "roster chunk admitted")
	_check(native.get_roster_revision() == 9 and native.get_roster().size() == 7, "complete roster is published")

	var first_chunk: Dictionary = _motion_header(21, 9, 7, 0, 2)
	first_chunk["actors"] = [_actor(1), _actor(2), _actor(3), _actor(4), _actor(5), _actor(6)]
	var second_chunk: Dictionary = _motion_header(21, 9, 7, 1, 2)
	second_chunk["actors"] = [_actor(7)]
	_compare_receive(native, reference, "snapshot_chunk", second_chunk, 1000010, "out-of-order final chunk remains pending")
	_check(native.get_latest_snapshot() == -1, "partial snapshot set does not become visible")
	_compare_receive(native, reference, "snapshot_chunk", first_chunk, 1000020, "out-of-order set completes")
	_check(native.get_latest_snapshot() == 21, "only complete snapshot is published")
	var result_native: Dictionary = native.receive("snapshot_chunk", _motion_header(20, 9, 7, 0, 2).merged({"actors": []}, true), 1000030)
	var result_reference: Dictionary = reference.receive("snapshot_chunk", _motion_header(20, 9, 7, 0, 2).merged({"actors": []}, true), 1000030)
	_compare_results(result_native, result_reference, "older snapshot is ignored after completion")

	var changed_duplicate: Dictionary = _motion_header(22, 9, 7, 0, 2)
	changed_duplicate["actors"] = [_actor(1), _actor(2), _actor(3), _actor(4), _actor(5), _actor(6)]
	_compare_receive(native, reference, "snapshot_chunk", changed_duplicate, 1000040, "new partial set starts")
	var conflicting_header: Dictionary = _motion_header(22, 9, 8, 0, 2)
	conflicting_header["actors"] = [_actor(1), _actor(2), _actor(3), _actor(4), _actor(5), _actor(6)]
	_compare_receive(native, reference, "snapshot_chunk", conflicting_header, 1000041, "conflicting set header is rejected")

	var expiring: Dictionary = _motion_header(23, 9, 7, 0, 2)
	expiring["actors"] = [_actor(1), _actor(2), _actor(3), _actor(4), _actor(5), _actor(6)]
	_compare_receive(native, reference, "snapshot_chunk", expiring, 2000000, "expiring set starts")
	native.expire(2000000 + 153848)
	reference.expire(2000000 + 153848)
	var expired_tail: Dictionary = _motion_header(23, 9, 7, 1, 2)
	expired_tail["actors"] = [_actor(7)]
	_compare_receive(native, reference, "snapshot_chunk", expired_tail, 2000000 + 153849, "expired tail cannot complete old set")
	_check(native.get_latest_snapshot() == 21, "expired partial set remains invisible")

	var duplicate_handle: Dictionary = _motion_header(24, 9, 7, 0, 2)
	duplicate_handle["actors"] = [_actor(1), _actor(2), _actor(3), _actor(4), _actor(5), _actor(6)]
	_compare_receive(native, reference, "snapshot_chunk", duplicate_handle, 3000000, "duplicate handle set starts")
	var duplicate_tail: Dictionary = _motion_header(24, 9, 7, 1, 2)
	duplicate_tail["actors"] = [_actor(6)]
	_compare_receive(native, reference, "snapshot_chunk", duplicate_tail, 3000001, "duplicate actor handle rejected")

	var malformed_world: Dictionary = world.duplicate(true)
	malformed_world["input_step_seconds"] = 0.033
	_compare_receive(native, reference, "world_state", malformed_world, 4000000, "wrong command step rejected")
	_finish()

func _compare_receive(native: Object, reference: RefCounted, kind: String, body: Dictionary, now_us: int, label: String) -> void:
	_compare_results(native.receive(kind, body, now_us), reference.receive(kind, body, now_us), label)

func _compare_results(actual: Dictionary, expected: Dictionary, label: String) -> void:
	_check(actual == expected, label + " matches source reference")

func _identity(handle: int) -> Dictionary:
	return {
		"actor_handle": handle, "session_id": "session-%d" % handle,
		"player_id": "player-%d" % handle, "display_name": "Player %d" % handle,
		"roles": [], "skin_asset_id": "", "hair_asset_id": "", "world_id": "Hub2012",
	}

func _actor(handle: int) -> Dictionary:
	return {
		"actor_handle": handle, "position": [float(handle), 2.0, 3.0],
		"yaw_radians": 0.25, "velocity": [0.5, 0.0, -0.5],
		"accepted_input_seq": 0, "state_flags": 3, "animation": 1,
	}

func _motion_header(snapshot_id: int, revision: int, total: int, index: int, count: int) -> Dictionary:
	return {
		"snapshot_id": snapshot_id, "simulation_tick": snapshot_id * 10,
		"simulation_time_us": snapshot_id * 32000, "roster_revision": revision,
		"accepted_input_seq": 0, "total_actor_count": total,
		"chunk_index": index, "chunk_count": count, "world_ready": true,
	}

func _check(ok: bool, label: String) -> void:
	checks += 1
	if not ok:
		_fail(label)

func _fail(message: String) -> void:
	failures.append(message)

func _finish() -> void:
	var ok: bool = failures.is_empty()
	print(JSON.stringify({"fixture": "native_v2_peer_state", "ok": ok, "checks": checks, "failures": failures, "marker": MARKER}))
	quit(0 if ok else 1)
