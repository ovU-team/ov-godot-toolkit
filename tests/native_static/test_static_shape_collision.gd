extends SceneTree
## Static objects collide with their converter collision mesh, never with a box
## of their visual bounds: "source" objects block only where the placed (moved,
## rotated, non-uniformly scaled) mesh is, "unknown" and "blocked" objects do
## not collide, and the client's scene binding and the authority's private
## physics world answer every query identically.

const Fixture = preload("res://tests/native_static/static_shape_fixture.gd")
const MASK: int = 1 << 19

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("STATIC_SHAPE_ASSERTION_FAILED " + label)

func _run() -> void:
	for native: String in ["OVStaticShapeCollision", "OVInteriorPhysicsWorld", "OVSceneCollisionBinder", "OVStaticWorldPolicy"]:
		_check(ClassDB.class_exists(native), "native_class_" + native)
	var directory: String = OS.get_environment("OV_NATIVE_FIXTURE_ROOT")
	if directory.is_empty():
		directory = ProjectSettings.globalize_path("user://static_shape_fixture")
	var fixture: RefCounted = Fixture.new(directory)
	var terrain: Object = Fixture.flat_terrain()

	var collected: Dictionary = ClassDB.class_call_static("OVStaticShapeCollision", "collect", fixture.catalog, fixture.world_root, true)
	_check(bool(collected.get("ok", false)), "collect_ok " + str(collected.get("error", "")))
	var instances: Array = collected.get("instances", [])
	var stats: Dictionary = collected.get("stats", {})
	_check(instances.size() == 2 and stats.get("source_meshes") == 2 and stats.get("assets") == 1, "one_mesh_per_source_object")
	_check(stats.get("no_collider_unknown") == 1 and stats.get("no_collider_blocked") == 1, "unknown_and_blocked_get_no_collider")
	_check(collected.get("unclear_source") == ["blocked_coral"], "blocked_listed_as_unclear_source")
	_check(instances.size() == 2 and instances[0]["object_id"] == "source_plain" and instances[1]["object_id"] == "source_rotated", "instances_in_object_id_order")
	if instances.size() == 2:
		_check((instances[1]["transform"] as Transform3D).is_equal_approx(fixture.placement("source_rotated")), "instance_carries_catalog_placement")
		_check((instances[1]["faces"] as PackedVector3Array) == Fixture.pillar_faces(), "instance_faces_are_the_converter_mesh")

	var authority_owner: Object = ClassDB.instantiate("OVInteriorPhysicsWorld")
	var configured: Dictionary = authority_owner.call("configure", instances)
	_check(bool(configured.get("ok", false)) and configured["stats"]["mesh_instances"] == 2 and configured["stats"]["hulls"] == 0, "authority_world_loads_meshes")
	var authority_hulls: Object = ClassDB.instantiate("OVStaticHullQueries")
	authority_hulls.call("configure", configured.get("space", RID()), configured.get("body_objects", {}))

	var scene: Node3D = fixture.build_scene()
	root.add_child(scene)
	var bound: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_static_shape_bodies", scene, fixture.catalog, MASK)
	_check(bool(bound.get("ok", false)) and bound.get("static_bodies") == 2, "client_scene_bodies_bound " + str(bound))
	var interiors: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", scene, fixture.catalog, "sli008_placed_interior", MASK)
	_check(bool(interiors.get("ok", false)), "bound_static_bodies_are_not_interior_layer_conflicts " + str(interiors))
	var client_hulls: Object = ClassDB.instantiate("OVStaticHullQueries")
	client_hulls.call("configure", scene.get_world_3d().space, bound.get("owners", {}), MASK)
	await physics_frame
	await physics_frame

	var authority: Object = fixture.policy(terrain, authority_hulls)
	var client: Object = fixture.policy(terrain, client_hulls)
	var legacy: Object = fixture.policy(terrain, authority_hulls, true)
	_check_mesh_not_box(fixture, authority, legacy)
	_check_placement(fixture, authority_hulls)
	_check_parity(authority, client, authority_hulls, client_hulls)
	_check_hashes(fixture)
	_check_binder_errors(fixture)
	_check_mixed_forms(instances)

	authority_owner.call("reset")
	scene.queue_free()
	print(JSON.stringify({"scope": "static_shape_collision", "checks": checks, "failures": failures,
		"physics_engine": ProjectSettings.get_setting("physics/3d/physics_engine")}))
	if failures == 0:
		print("STATIC_SHAPE_COLLISION_OK")
	quit(0 if failures == 0 else 1)

func _check_mesh_not_box(fixture: RefCounted, mesh_policy: Object, legacy: Object) -> void:
	# Inside the rotated object's 12 x 4.5 x 1.5 m visual box, clear of its pillar.
	var beside: Dictionary = Fixture.walk(mesh_policy, Vector3(7.5, 0, -2), Vector3(0, 0, 1), 20)
	_check(beside["steps"] == 20, "source_object_clear_of_mesh_is_walkable " + str(beside))
	var boxed: Dictionary = Fixture.walk(legacy, Vector3(7.5, 0, -2), Vector3(0, 0, 1), 20)
	_check(boxed["error"] == "static_object_collision" and boxed["object_id"] == "source_rotated", "legacy_box_blocked_the_same_walk " + str(boxed))
	var into: Dictionary = Fixture.walk(mesh_policy, Vector3(5, 0, -3), Vector3(0, 0, 1), 30)
	_check(into["error"] == "static_object_collision" and into["object_id"] == "source_rotated", "source_mesh_blocks " + str(into))
	_check((into["position"] as Vector3).z > -1.0 and (into["position"] as Vector3).z < 0.0, "mesh_blocks_at_the_pillar_not_the_box_edge " + str(into))
	for object_id: String in ["unknown_rock", "blocked_coral"]:
		var centre: Vector3 = fixture.placement(object_id).origin
		var through: Dictionary = Fixture.walk(mesh_policy, centre + Vector3(0, 0, -4), Vector3(0, 0, 1), 40)
		_check(through["steps"] == 40, object_id + "_does_not_collide " + str(through))
		var old: Dictionary = Fixture.walk(legacy, centre + Vector3(0, 0, -4), Vector3(0, 0, 1), 40)
		_check(old["object_id"] == object_id, object_id + "_was_a_legacy_box " + str(old))
	var spawn: Dictionary = mesh_policy.call("settle_spawn", Vector3(7.5, 0.5, 0))
	_check(bool(spawn.get("ok", false)), "spawn_inside_old_box_settles " + str(spawn))

func _check_placement(fixture: RefCounted, hulls: Object) -> void:
	var placed: Transform3D = fixture.placement("source_rotated")
	var top: float = Fixture.PILLAR_HEIGHT * Fixture.SCALE.y
	# Local (0.22, 0) lies inside the pillar; scaled by 2 it is 0.44 m out along
	# the rotated x axis, outside both an unscaled and an unrotated footprint.
	var inside: Vector3 = placed * Vector3(0.22, 0, 0)
	var hit: Dictionary = hulls.call("top_below", inside.x, inside.z, 10.0)
	_check(not hit.is_empty() and absf(float(hit["y"]) - top) < 1e-3 and hit["object_id"] == "source_rotated", "scaled_rotated_top_found " + str(hit))
	for local: Vector3 in [Vector3(0, 0, 0.3), Vector3(0.26, 0, 0.0) * Vector3(2.0, 1, 1)]:
		var outside: Vector3 = placed * local
		_check(hulls.call("top_below", outside.x, outside.z, 10.0).is_empty(), "outside_scaled_footprint_misses %s" % local)
	var unrotated: Vector3 = placed.origin + Vector3(0.45, 0, 0.1)
	_check(hulls.call("top_below", unrotated.x, unrotated.z, 10.0).is_empty(), "unrotated_footprint_point_misses")

func _check_parity(authority: Object, client: Object, authority_hulls: Object, client_hulls: Object) -> void:
	var mismatches: int = 0
	var probes: int = 0
	for ix: int in range(-24, 25):
		for iz: int in range(-24, 25):
			var x: float = ix * 0.37 + 0.011
			var z: float = iz * 0.37 - 0.007
			probes += 1
			var top_a: Dictionary = authority_hulls.call("top_below", x, z, 10.0)
			var top_b: Dictionary = client_hulls.call("top_below", x, z, 10.0)
			if str(top_a) != str(top_b):
				mismatches += 1
				print("TOP_MISMATCH ", Vector2(x, z), " ", top_a, " ", top_b)
			if authority_hulls.call("penetration", Vector3(x, 0, z)) != client_hulls.call("penetration", Vector3(x, 0, z)):
				mismatches += 1
				print("PENETRATION_MISMATCH ", Vector2(x, z))
	_check(mismatches == 0, "scene_and_physics_world_point_queries_match %d/%d" % [mismatches, probes])
	var walks: int = 0
	var walk_mismatches: int = 0
	var blocked: int = 0
	for start: Vector3 in [Vector3(5, 0, -3), Vector3(2, 0, 0), Vector3(0, 0, -9), Vector3(-2, 0, -6), Vector3(8, 0, 2)]:
		for k: int in 16:
			var direction: Vector3 = Vector3(cos(TAU * k / 16.0), 0, sin(TAU * k / 16.0))
			var a: Dictionary = Fixture.walk(authority, start, direction, 40)
			var b: Dictionary = Fixture.walk(client, start, direction, 40)
			walks += 1
			if a["steps"] != b["steps"] or a["object_id"] != b["object_id"] or a["error"] != b["error"]:
				walk_mismatches += 1
			if a["error"] != "":
				blocked += 1
			var path: Vector3 = start + direction * 3.0
			if authority_hulls.call("sweep", start, path) != client_hulls.call("sweep", start, path):
				walk_mismatches += 1
	_check(walk_mismatches == 0 and blocked > 0, "scene_and_physics_world_walks_match %d/%d (blocked %d)" % [walk_mismatches, walks, blocked])

func _check_hashes(fixture: RefCounted) -> void:
	fixture.write_metadata("0".repeat(64))
	var tampered: Dictionary = ClassDB.class_call_static("OVStaticShapeCollision", "collect", fixture.catalog, fixture.world_root, true)
	_check(tampered.get("error") == "static_collision_hash_mismatch" and tampered.get("object_id") == "source_plain", "shape_hash_mismatch_fails_closed " + str(tampered))
	var trusted: Dictionary = ClassDB.class_call_static("OVStaticShapeCollision", "collect", fixture.catalog, fixture.world_root, false)
	_check(bool(trusted.get("ok", false)), "unverified_collect_for_imported_packages")
	fixture.write_metadata(FileAccess.get_sha256(fixture.shape_path))
	var missing: Dictionary = fixture.catalog.duplicate(true)
	missing["assets"][Fixture.PILLAR_ASSET]["resource"]["metadata"] = "assets/absent.json"
	var absent: Dictionary = ClassDB.class_call_static("OVStaticShapeCollision", "collect", missing, fixture.world_root, true)
	_check(absent.get("error") == "static_collision_missing", "missing_metadata_fails_closed " + str(absent))

func _check_binder_errors(fixture: RefCounted) -> void:
	var partial: Node3D = fixture.build_scene()
	root.add_child(partial)
	partial.get_node("Collision_source_plain").free()
	var missing: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_static_shape_bodies", partial, fixture.catalog, MASK)
	_check(missing.get("error") == "static_collision_instance_missing" and missing.get("object_id") == "source_plain", "missing_scene_body_fails " + str(missing))
	var catalog: Dictionary = fixture.catalog.duplicate(true)
	catalog["objects"]["source_rotated"]["collision_profile"] = "unknown"
	var unexpected: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_static_shape_bodies", partial, catalog, MASK)
	_check(unexpected.get("error") == "static_collision_instance_unexpected", "body_without_source_profile_fails " + str(unexpected))
	var body: StaticBody3D = partial.get_node("Collision_source_rotated")
	_check(body.collision_layer == 1, "failed_binding_changes_no_layer")
	partial.queue_free()

func _check_mixed_forms(instances: Array) -> void:
	var hull: Dictionary = {"object_id": "interior", "asset_id": "interior.dif", "transform": Transform3D(Basis(), Vector3(0, 0, 20)),
		"rotation_angle": 0.0, "scale": Vector3.ONE, "hulls": [{"points": PackedVector3Array([Vector3(0, 0, 0), Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1)])}]}
	var mixed: Array = [hull]
	mixed.append_array(instances)
	var owner: Object = ClassDB.instantiate("OVInteriorPhysicsWorld")
	var result: Dictionary = owner.call("configure", mixed)
	_check(bool(result.get("ok", false)) and result["stats"]["instances"] == 3 and result["stats"]["hulls"] == 1 and result["stats"]["mesh_instances"] == 2, "hulls_and_meshes_share_one_space " + str(result.get("stats", result)))
	owner.call("reset")
	var conflicting: Dictionary = (instances[0] as Dictionary).duplicate()
	conflicting.erase("faces")
	conflicting["hulls"] = hull["hulls"]
	var bad: Object = ClassDB.instantiate("OVInteriorPhysicsWorld")
	_check(not bool(bad.call("configure", [instances[0], conflicting]).get("ok", true)), "one_asset_cannot_mix_hulls_and_faces")
