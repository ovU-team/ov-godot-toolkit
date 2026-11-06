extends SceneTree
## Source blockers end to end: converter output -> world catalog -> the client
## form (scene world space, OVSceneCollisionBinder, query layer 20) and the
## authority form (OVStaticShapeCollision.collect -> OVInteriorPhysicsWorld,
## all-layer queries), both loading blockers with OVSourceBlockers, then the
## same scripted walks on both sides.
##
## Protects: a player walking into a player blocker stops at its face with the
## blocker's object id, identically on client and authority; a vehicle blocker
## does not stop a player; a world containing blockers loads through
## OVStaticShapeCollision.collect (blockers once carried the "source" profile,
## which that loader reads as a DTS mesh and fails on); tampered or missing
## blocker data fails closed.
## Truth: the fixture is real converter and catalog output
## (tests/converters/blocker_pipeline_fixture.py, run by
## tests/converters/test_blocker_pipeline.py). Face positions are hand-derived
## from the original object box (-dx,-dy,0)..(dx,dy,dz) (VehicleBlocker::onAdd
## 0x5104d0) and the player body half width BODY_RADIUS; the player-blocker type
## bit 0x04000000 comes from the PlayerBlocker constructor 0x497cf0.
##
##   OV_BLOCKER_FIXTURE=<fixture dir> godot --headless --path <project> \
##     --script res://tests/native_static/test_blocker_pipeline.gd

const MASK: int = 1 << 19
const TICK: float = 0.032
const TICKS: int = 60
const GROUND: float = 10.0
const RADIUS: float = 0.21
## Feet positions where the body box touches each fixture face.
const WALL_CONTACT_Z: float = -2.75 + RADIUS
const TURNED_CONTACT_X: float = -9.75 + RADIUS
## The vehicle blocker spans z [-2, 2] at x [6, 10].
const VEHICLE_FAR_Z: float = -2.0

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("BLOCKER_PIPELINE_ASSERTION_FAILED " + label)

func _run() -> void:
	var fixture: String = OS.get_environment("OV_BLOCKER_FIXTURE")
	var world_root: String = fixture.path_join("generated/sli008/Hub2012")
	var catalog: Variant = JSON.parse_string(FileAccess.get_file_as_string(fixture.path_join("generated/sli010/world_catalog/Hub2012.json")))
	_check(catalog is Dictionary, "fixture_catalog_reads " + fixture)
	if not (catalog is Dictionary):
		_finish()
		return
	var ids: Dictionary = _blocker_ids(catalog)
	_check(ids.size() == 3, "fixture_has_three_blockers " + str(ids))

	# Authority form.
	var statics: Dictionary = OVStaticShapeCollision.collect(catalog, world_root, true)
	_check(bool(statics.get("ok", false)), "world_with_blockers_collects_static_meshes " + str(statics.get("error", "")))
	_check(int(statics.get("stats", {}).get("other_profiles", -1)) == 3, "blockers_are_not_static_meshes " + str(statics.get("stats")))
	var world_owner: OVInteriorPhysicsWorld = OVInteriorPhysicsWorld.new()
	var configured: Dictionary = world_owner.configure(statics.get("instances", []))
	var authority_blockers: OVSourceBlockers = OVSourceBlockers.new()
	var authority_load: Dictionary = authority_blockers.attach(configured["space"], OVSourceBlockers.collect(catalog, world_root, true), MASK)
	_check(bool(authority_load.get("ok", false)) and int(authority_load["player_bodies"]) == 2, "authority_loads_player_blockers " + str(authority_load))
	var authority_owners: Dictionary = (configured["body_objects"] as Dictionary).duplicate()
	authority_owners.merge(authority_load.get("body_objects", {}))
	var authority_hulls: OVStaticHullQueries = OVStaticHullQueries.new()
	authority_hulls.configure(configured["space"], authority_owners)

	# Client form.
	var scene: Node3D = Node3D.new()
	root.add_child(scene)
	var prep: Dictionary = OVSceneCollisionBinder.prepare_world_bodies(scene, catalog, "sli008_placed_interior", MASK)
	var bound: Dictionary = OVSceneCollisionBinder.prepare_static_shape_bodies(scene, catalog, MASK)
	_check(bool(prep.get("ok", false)) and bool(bound.get("ok", false)), "client_binder_accepts_world " + str(prep) + str(bound))
	var client_blockers: OVSourceBlockers = OVSourceBlockers.new()
	var client_load: Dictionary = client_blockers.attach(scene.get_world_3d().space, OVSourceBlockers.collect(catalog, world_root, true), MASK)
	_check(bool(client_load.get("ok", false)) and int(client_load["player_bodies"]) == 2, "client_loads_player_blockers " + str(client_load))
	var vehicles: Array = client_load.get("vehicle_blockers", [])
	_check(vehicles.size() == 1 and str(vehicles[0]["object_id"]) == ids["vehicle"], "vehicle_blocker_recorded_without_body " + str(vehicles))
	var client_owners: Dictionary = (prep.get("owners", {}) as Dictionary).duplicate()
	client_owners.merge(bound.get("owners", {}))
	client_owners.merge(client_load.get("body_objects", {}))
	var client_hulls: OVStaticHullQueries = OVStaticHullQueries.new()
	client_hulls.configure(scene.get_world_3d().space, client_owners, MASK)
	await physics_frame
	await physics_frame

	var terrain: OVSourceTerrainSamples = _terrain()
	var authority: OVStaticWorldPolicy = _policy(terrain, authority_hulls, catalog)
	var client: OVStaticWorldPolicy = _policy(terrain, client_hulls, catalog)
	_check_wall(authority, client, ids["wall"])
	_check_turned(authority, client, ids["turned"])
	_check_vehicle(authority, client, authority_hulls, client_hulls)
	_check_fail_closed(catalog, world_root, ids)

	client_blockers.reset()
	authority_blockers.reset()
	world_owner.reset()
	scene.queue_free()
	_finish()

func _finish() -> void:
	print(JSON.stringify({"scope": "blocker_pipeline", "checks": checks, "failures": failures}))
	if failures == 0:
		print("BLOCKER_PIPELINE_OK")
	quit(0 if failures == 0 else 1)

## Walking -z from the open into the wall (face z = -2.75).
func _check_wall(authority: OVStaticWorldPolicy, client: OVStaticWorldPolicy, wall: String) -> void:
	var start: Vector3 = Vector3(0, GROUND, 0)
	var a: Dictionary = trace(authority, start, 0.0)
	var c: Dictionary = trace(client, start, 0.0)
	_check(a["blocked_by"] == [wall], "wall_blocks_with_its_object_id " + str(a["blocked_by"]))
	_check(a["min"].z >= WALL_CONTACT_Z - 1e-4 and a["min"].z <= WALL_CONTACT_Z + a["max_step"], "wall_stops_at_its_face %s step %s" % [a["min"], a["max_step"]])
	_check(a["path"] == c["path"] and a["blocked_by"] == c["blocked_by"], "wall_client_matches_authority")
	var world: Dictionary = world_trace(authority, start, 0.0)
	_check((world["end"] as Vector3).is_equal_approx(a["end"]) and world["blocked_by"] == [wall], "wall_world_step_agrees " + str(world))
	var into: Dictionary = authority.validate_motion(Vector3(0, GROUND, -2.0), Vector3(0, 0, -1.0), true)
	_check(not bool(into.get("ok", true)) and into.get("object_id") == wall, "wall_validate_motion_reports_blocker " + str(into))
	_check(str(into) == str(client.validate_motion(Vector3(0, GROUND, -2.0), Vector3(0, 0, -1.0), true)), "wall_validate_motion_matches")

## Walking -x into the rotated wall (face x = -9.75).
func _check_turned(authority: OVStaticWorldPolicy, client: OVStaticWorldPolicy, turned: String) -> void:
	var start: Vector3 = Vector3(-7, GROUND, 0)
	var a: Dictionary = trace(authority, start, PI / 2.0)
	var c: Dictionary = trace(client, start, PI / 2.0)
	_check(a["blocked_by"] == [turned], "turned_blocks_with_its_object_id " + str(a["blocked_by"]))
	_check(a["min"].x >= TURNED_CONTACT_X - 1e-4 and a["min"].x <= TURNED_CONTACT_X + a["max_step"], "turned_stops_at_its_face %s step %s" % [a["min"], a["max_step"]])
	_check(a["path"] == c["path"] and a["blocked_by"] == c["blocked_by"], "turned_client_matches_authority")

## Walking -z straight through the vehicle blocker.
func _check_vehicle(authority: OVStaticWorldPolicy, client: OVStaticWorldPolicy, authority_hulls: OVStaticHullQueries, client_hulls: OVStaticHullQueries) -> void:
	var start: Vector3 = Vector3(8, GROUND, 4)
	var a: Dictionary = trace(authority, start, 0.0)
	var c: Dictionary = trace(client, start, 0.0)
	_check(a["rejected"] == 0 and a["blocked_by"].is_empty() and a["min"].z < VEHICLE_FAR_Z - 1.0, "vehicle_blocker_does_not_stop_players %s %s" % [a["min"], a["blocked_by"]])
	_check(a["path"] == c["path"], "vehicle_walk_client_matches_authority")
	var through: Array = [Vector3(8, GROUND, 4), Vector3(8, GROUND, -4)]
	_check(authority_hulls.sweep(through[0], through[1]) == "" and client_hulls.sweep(through[0], through[1]) == "", "vehicle_blocker_not_in_player_sweep")

func _check_fail_closed(catalog: Dictionary, world_root: String, ids: Dictionary) -> void:
	var tampered: Dictionary = catalog.duplicate(true)
	tampered["blockers"]["records_sha256"] = "0".repeat(64)
	_check(OVSourceBlockers.collect(tampered, world_root, true).get("error") == "blocker_hash_mismatch", "tampered_hash_fails")
	var dropped: Dictionary = catalog.duplicate(true)
	dropped.erase("blockers")
	_check(OVSourceBlockers.collect(dropped, world_root, true).get("error") == "blocker_catalog_missing", "missing_catalog_entry_fails")
	_check(OVSourceBlockers.collect(catalog, world_root.path_join("absent"), true).get("error") == "blocker_records_missing", "missing_records_fail")
	var flipped: Dictionary = catalog.duplicate(true)
	flipped["objects"][ids["vehicle"]]["blocker_collider"]["source_type_mask"] = 0x04010000
	_check(OVSourceBlockers.collect(flipped, world_root, true).get("error") == "blocker_type_invalid", "mask_disagreement_fails")
	var extra: Dictionary = catalog.duplicate(true)
	extra["objects"][ids["wall"]]["collision_profile"] = "source"
	_check(OVSourceBlockers.collect(extra, world_root, true).get("error") == "blocker_object_unexpected", "record_without_blocker_object_fails")

## {"wall", "turned", "vehicle"} -> object id, told apart by class and x.
static func _blocker_ids(catalog: Dictionary) -> Dictionary:
	var ids: Dictionary = {}
	for object_id: String in catalog.get("objects", {}):
		var entry: Dictionary = catalog["objects"][object_id]
		if str(entry.get("collision_profile", "")) != "blocker":
			continue
		if entry["class"] == "ClientEditVehicleBlocker":
			ids["vehicle"] = object_id
		else:
			ids["wall" if float(entry["transform"]["position"][0]) > -5.0 else "turned"] = object_id
	return ids

## Flat terrain at y = GROUND over x, z in [-16, 16].
static func _terrain() -> OVSourceTerrainSamples:
	var heights: PackedFloat32Array = PackedFloat32Array()
	heights.resize(17 * 17)
	heights.fill(GROUND)
	var terrain: OVSourceTerrainSamples = OVSourceTerrainSamples.new()
	terrain.bind(heights, Vector2i(17, 17), Vector2(-16, -16), 2.0)
	return terrain

static func _policy(terrain: OVSourceTerrainSamples, hulls: OVStaticHullQueries, catalog: Dictionary) -> OVStaticWorldPolicy:
	var boxes: OVStaticObjectBoxes = OVStaticObjectBoxes.new()
	boxes.configure(catalog, false)
	var made: OVStaticWorldPolicy = OVStaticWorldPolicy.new()
	made.configure(terrain)
	made.bind_hulls(hulls)
	made.bind_boxes(boxes)
	return made

## The policy's movement query, appending each distinct object id it rejects a
## move with to `blocked_by` (the movement step resolves those rejections
## itself, so they do not surface as failed ticks).
static func _observed(policy: OVStaticWorldPolicy, blocked_by: Array) -> Callable:
	return func(origin: Vector3, displacement: Vector3, grounded: bool = true) -> Dictionary:
		var result: Dictionary = policy.validate_motion(origin, displacement, grounded)
		var object_id: String = str(result.get("object_id", ""))
		if not bool(result.get("ok", false)) and not object_id.is_empty() and not blocked_by.has(object_id):
			blocked_by.append(object_id)
		return result

static func _state(position: Vector3) -> OVMotionState:
	var state: OVMotionState = OVMotionState.new()
	state.set_position(position)
	return state

## Client-style ticks (OVMovementStep.advance_move) holding forward at `yaw`.
static func trace(policy: OVStaticWorldPolicy, start: Vector3, yaw: float) -> Dictionary:
	var step: OVMovementStep = OVMovementStep.new()
	var state: OVMotionState = _state(start)
	var blocked_by: Array = []
	var query: Callable = _observed(policy, blocked_by)
	var path: PackedVector3Array = PackedVector3Array()
	var rejected: int = 0
	var lowest: Vector3 = start
	var max_step: float = 0.0
	for tick: int in TICKS:
		var out: Dictionary = step.advance_move(state, Vector2(0, 1), yaw, false, TICK, [], query)
		if not bool(out.get("ok", false)):
			rejected += 1
		else:
			var before: Vector3 = state.get_position()
			state = out["state"]
			max_step = maxf(max_step, Vector2(state.get_position().x - before.x, state.get_position().z - before.z).length())
		var at: Vector3 = state.get_position()
		lowest = Vector3(minf(lowest.x, at.x), minf(lowest.y, at.y), minf(lowest.z, at.z))
		path.append(at)
	return {"end": state.get_position(), "path": path, "rejected": rejected, "blocked_by": blocked_by, "min": lowest, "max_step": max_step}

## Authority-style ticks (OVWorldMovementStep.advance with the actor alone).
static func world_trace(policy: OVStaticWorldPolicy, start: Vector3, yaw: float) -> Dictionary:
	var states: Dictionary = {"a": _state(start)}
	var commands: Dictionary = {"a": {"interval_start": true, "interval_seconds": TICK, "move": Vector2(0, 1), "yaw": yaw, "jump": false}}
	var blocked_by: Array = []
	var queries: Dictionary = {"a": _observed(policy, blocked_by)}
	for tick: int in TICKS:
		var out: Dictionary = OVWorldMovementStep.advance(states, commands, queries, TICK, {})
		if bool(out.get("ok", false)):
			states = out["states"]
	return {"end": states["a"].get_position(), "blocked_by": blocked_by}
