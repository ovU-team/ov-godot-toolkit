extends SceneTree

const Reference = preload("res://tests/native_content/reference_scene_collision_binder.gd")

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("SCENE_COLLISION_BINDER_ASSERTION_FAILED: " + label)

func _finish() -> void:
	var passed: bool = failures == 0
	print(JSON.stringify({
		"scope": "native_scene_collision_binder_differential",
		"checks": checks,
		"failures": failures,
		"ok": passed
	}))
	if passed:
		print("NATIVE_SCENE_COLLISION_BINDER_OK")
	quit(0 if passed else 1)

func _build_catalog(scenarios: Array[Dictionary]) -> Dictionary:
	var assets: Dictionary = {}
	var objects: Dictionary = {}
	for item: Dictionary in scenarios:
		var asset_id: String = String(item.get("asset_id", "asset_default"))
		var object_id: String = String(item.get("object_id", "obj_default"))
		if not assets.has(asset_id):
			assets[asset_id] = {
				"kind": item.get("kind", "interior"),
				"resource": {
					"collision": {
						"status": item.get("collision_status", "source"),
						"shape_count": item.get("shape_count", 1)
					}
				}
			}
		objects[object_id] = {
			"object_id": object_id,
			"asset_id": asset_id,
			"collision_profile": item.get("collision_profile", "source"),
			"transform": item.get("transform", {"position": [0.0, 0.0, 0.0], "rotation": [0.0, 1.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]})
		}
	return {"assets": assets, "objects": objects}

func _create_world_node() -> Node3D:
	var world := Node3D.new()
	root.add_child(world)
	return world

func _run() -> void:
	var manager: Object = Engine.get_singleton("GDExtensionManager")
	var load_result: int = manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	_check(load_result == 0 or load_result == 2, "extension_loaded")
	if not ClassDB.class_exists("OVSceneCollisionBinder"):
		_check(false, "native_class_registered")
		_finish()
		return
	_check(true, "native_class_registered")

	_test_world_not_in_tree()
	_test_valid_scenario()
	_test_empty_catalog_and_scene()
	_test_filtered_catalog_objects()
	_test_missing_object_identity()
	_test_unexpected_instance()
	_test_duplicate_instance()
	_test_layer_conflict()
	_test_missing_instance()
	_test_custom_group_and_mask()
	_test_retired_group_name_is_still_bound()
	_test_multiple_interiors_and_non_interior_bodies()
	_test_atomic_failure_rollback()
	_test_interior_bodies_take_the_catalog_placement()
	_test_invalid_interior_transform_fails_closed()

	_finish()

# Hub2012 interior 930a40574e7dd951e130 (hub-old/wall_ruins_broken.dif) as the
# converter writes it: the world scene node carries a quaternion, the catalog
# an axis-angle rotation of the same placement.
const WALL_RUINS_POSITION: Array = [219.26253, 1105.9495, -476.81265]
const WALL_RUINS_ROTATION: Array = [-0.21135490793292275, -0.9541057806687269, -0.21215857792506276, -1.6139616353222952]
const WALL_RUINS_QUATERNION: Quaternion = Quaternion(0.15264097, 0.689057251, 0.153221382, 0.691682042)

## The transform ovU-backend authority_provider.gd _catalog_transform builds.
func _authority_placement(transform: Dictionary) -> Transform3D:
	var r: Array = transform["rotation"]
	var s: Array = transform["scale"]
	var p: Array = transform["position"]
	return Transform3D(Basis(Vector3(r[0], r[1], r[2]).normalized(), r[3]) * Basis.from_scale(Vector3(s[0], s[1], s[2])), Vector3(p[0], p[1], p[2]))

## Protects: a client interior collision body sits at exactly the transform
## the authority places the same hulls at, not at the scene's quaternion form,
## so floors 1100 m up agree to the last float bit (A1: the two forms put the
## wall_ruins floor one ULP apart and client and authority disagreed on
## snapping at Torque (222.75, 532.25)).
## Truth: Hub2012 catalog and Hub2012.tscn values for object
## 930a40574e7dd951e130; the authority form follows ovU-backend
## authority_provider.gd _catalog_transform, the consumer that loads the hulls.
func _test_interior_bodies_take_the_catalog_placement() -> void:
	var transform: Dictionary = {"position": WALL_RUINS_POSITION, "rotation": WALL_RUINS_ROTATION, "scale": [1.0, 1.0, 1.0]}
	var cat: Dictionary = _build_catalog([{"object_id": "wall_ruins", "asset_id": "wall_ruins_dif", "transform": transform}])
	var authority: Transform3D = _authority_placement(transform)
	var results: Array[Dictionary] = []
	var bodies: Array[StaticBody3D] = []
	for native: bool in [false, true]:
		var world := _create_world_node()
		var parent := Node3D.new()
		parent.add_to_group("placed_interior")
		parent.set_meta("object_id", "wall_ruins")
		parent.position = Vector3(WALL_RUINS_POSITION[0], WALL_RUINS_POSITION[1], WALL_RUINS_POSITION[2])
		parent.quaternion = WALL_RUINS_QUATERNION
		world.add_child(parent)
		var body := StaticBody3D.new()
		parent.add_child(body)
		if not native:
			_check(body.global_transform != authority, "scene_form_differs_from_authority_form")
		results.append(ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world, cat) if native else Reference.prepare_world_bodies(world, cat))
		bodies.append(body)
	_check(results[1].get("ok") == true and results[0].get("ok") == true and results[0].get("interior_bodies") == results[1].get("interior_bodies"), "catalog_placement_ok_matches " + str(results))
	_check(bodies[1].global_transform == authority, "native_body_at_authority_placement %s %s" % [bodies[1].global_transform, authority])
	_check(bodies[0].global_transform == authority, "reference_body_at_authority_placement")
	for body: StaticBody3D in bodies:
		body.get_parent().get_parent().free()

## Protects: an interior whose catalog transform cannot be placed fails binding
## closed and changes no body, as the authority refuses it
## (interior_transform_invalid). Truth: ovU-backend authority_provider.gd
## _load_interiors / _catalog_transform reject a zero scale.
func _test_invalid_interior_transform_fails_closed() -> void:
	var cat: Dictionary = _build_catalog([{"object_id": "flat", "asset_id": "flat_dif",
		"transform": {"position": [1.0, 2.0, 3.0], "rotation": [0.0, 1.0, 0.0, 0.0], "scale": [1.0, 0.0, 1.0]}}])
	var world := _create_world_node()
	var parent := Node3D.new()
	parent.add_to_group("placed_interior")
	parent.set_meta("object_id", "flat")
	world.add_child(parent)
	var body := StaticBody3D.new()
	body.collision_layer = 1
	parent.add_child(body)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world, cat)
	var res_ref: Dictionary = Reference.prepare_world_bodies(world, cat)
	_check(res_nat == {"ok": false, "error": "interior_collision_transform_invalid", "object_id": "flat"}, "invalid_transform_error " + str(res_nat))
	_check(res_ref == res_nat, "invalid_transform_matches_ref")
	_check(body.collision_layer == 1 and body.global_transform == Transform3D.IDENTITY, "invalid_transform_changes_nothing")
	world.free()

func _test_world_not_in_tree() -> void:
	var world := Node3D.new()
	var catalog: Dictionary = _build_catalog([])
	var ref_res: Dictionary = Reference.prepare_world_bodies(world, catalog)
	var nat_res: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world, catalog)
	_check(ref_res == nat_res, "world_not_in_tree_matches")
	_check(nat_res.get("ok") == false and nat_res.get("error") == "collision_world_not_in_tree", "world_not_in_tree_error")

	var null_ref: Dictionary = Reference.prepare_world_bodies(null, catalog)
	var null_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", null, catalog)
	_check(null_ref == null_nat, "world_null_matches")
	world.free()

func _test_valid_scenario() -> void:
	var cat: Dictionary = _build_catalog([
		{"object_id": "interior_1", "asset_id": "asset_1", "kind": "interior", "collision_status": "source", "shape_count": 2, "collision_profile": "source"},
		{"object_id": "interior_2", "asset_id": "asset_2", "kind": "interior", "collision_status": "source", "shape_count": 1, "collision_profile": "source"}
	])

	# Run with reference
	var world_ref := _create_world_node()
	var p1_ref := Node3D.new()
	p1_ref.add_to_group("placed_interior")
	p1_ref.set_meta("object_id", "interior_1")
	world_ref.add_child(p1_ref)
	var b1_ref := StaticBody3D.new()
	b1_ref.collision_layer = 1
	p1_ref.add_child(b1_ref)

	var p2_ref := Node3D.new()
	p2_ref.add_to_group("placed_interior")
	p2_ref.set_meta("object_id", "interior_2")
	world_ref.add_child(p2_ref)
	var b2_ref := StaticBody3D.new()
	b2_ref.collision_layer = 2
	p2_ref.add_child(b2_ref)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat)

	# Run with native
	var world_nat := _create_world_node()
	var p1_nat := Node3D.new()
	p1_nat.add_to_group("placed_interior")
	p1_nat.set_meta("object_id", "interior_1")
	world_nat.add_child(p1_nat)
	var b1_nat := StaticBody3D.new()
	b1_nat.collision_layer = 1
	p1_nat.add_child(b1_nat)

	var p2_nat := Node3D.new()
	p2_nat.add_to_group("placed_interior")
	p2_nat.set_meta("object_id", "interior_2")
	world_nat.add_child(p2_nat)
	var b2_nat := StaticBody3D.new()
	b2_nat.collision_layer = 2
	p2_nat.add_child(b2_nat)

	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat)

	_check(res_nat.get("ok") == true, "valid_scenario_ok")
	_check(res_ref.get("ok") == res_nat.get("ok"), "valid_scenario_ok_matches")
	_check(res_ref.get("interior_bodies") == res_nat.get("interior_bodies"), "valid_scenario_count_matches")
	_check(res_nat.get("interior_bodies") == 2, "valid_scenario_count_is_2")
	_check(b1_nat.collision_layer == (1 | (1 << 19)), "b1_layer_applied")
	_check(b2_nat.collision_layer == (2 | (1 << 19)), "b2_layer_applied")
	_check(b1_ref.collision_layer == b1_nat.collision_layer, "layer_ref_nat_match_b1")
	_check(b2_ref.collision_layer == b2_nat.collision_layer, "layer_ref_nat_match_b2")
	_check(String((res_nat.get("owners", {}) as Dictionary).get(b1_nat.get_rid())) == "interior_1", "owner_b1_matches")
	_check(String((res_nat.get("owners", {}) as Dictionary).get(b2_nat.get_rid())) == "interior_2", "owner_b2_matches")

	world_ref.free()
	world_nat.free()

func _test_atomic_failure_rollback() -> void:
	# 2 valid interior StaticBody3D nodes followed by 1 invalid interior node
	# Case A: 3rd node has missing object_id
	var cat: Dictionary = _build_catalog([
		{"object_id": "valid_1", "asset_id": "asset_1"},
		{"object_id": "valid_2", "asset_id": "asset_2"}
	])

	var world_ref := _create_world_node()
	var p1_ref := Node3D.new()
	p1_ref.add_to_group("placed_interior")
	p1_ref.set_meta("object_id", "valid_1")
	world_ref.add_child(p1_ref)
	var b1_ref := StaticBody3D.new()
	b1_ref.collision_layer = 1
	p1_ref.add_child(b1_ref)

	var p2_ref := Node3D.new()
	p2_ref.add_to_group("placed_interior")
	p2_ref.set_meta("object_id", "valid_2")
	world_ref.add_child(p2_ref)
	var b2_ref := StaticBody3D.new()
	b2_ref.collision_layer = 2
	p2_ref.add_child(b2_ref)

	var p3_ref := Node3D.new()
	p3_ref.add_to_group("placed_interior")
	# missing object_id meta on p3_ref
	world_ref.add_child(p3_ref)
	var b3_ref := StaticBody3D.new()
	b3_ref.collision_layer = 4
	p3_ref.add_child(b3_ref)

	var world_nat := _create_world_node()
	var p1_nat := Node3D.new()
	p1_nat.add_to_group("placed_interior")
	p1_nat.set_meta("object_id", "valid_1")
	world_nat.add_child(p1_nat)
	var b1_nat := StaticBody3D.new()
	b1_nat.collision_layer = 1
	p1_nat.add_child(b1_nat)

	var p2_nat := Node3D.new()
	p2_nat.add_to_group("placed_interior")
	p2_nat.set_meta("object_id", "valid_2")
	world_nat.add_child(p2_nat)
	var b2_nat := StaticBody3D.new()
	b2_nat.collision_layer = 2
	p2_nat.add_child(b2_nat)

	var p3_nat := Node3D.new()
	p3_nat.add_to_group("placed_interior")
	# missing object_id meta on p3_nat
	world_nat.add_child(p3_nat)
	var b3_nat := StaticBody3D.new()
	b3_nat.collision_layer = 4
	p3_nat.add_child(b3_nat)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat)

	_check(res_ref == res_nat and res_nat.get("ok") == false, "atomic_missing_meta_rejected")
	_check(b1_nat.collision_layer == 1 and b2_nat.collision_layer == 2 and b3_nat.collision_layer == 4, "atomic_missing_meta_layers_unmutated_nat")
	_check(b1_ref.collision_layer == 1 and b2_ref.collision_layer == 2 and b3_ref.collision_layer == 4, "atomic_missing_meta_layers_unmutated_ref")

	world_ref.free()
	world_nat.free()

	# Case B: 3rd node is duplicate object_id ("valid_1")
	var world_ref_dup := _create_world_node()
	var p1_rd := Node3D.new()
	p1_rd.add_to_group("placed_interior")
	p1_rd.set_meta("object_id", "valid_1")
	world_ref_dup.add_child(p1_rd)
	var b1_rd := StaticBody3D.new()
	b1_rd.collision_layer = 1
	p1_rd.add_child(b1_rd)

	var p2_rd := Node3D.new()
	p2_rd.add_to_group("placed_interior")
	p2_rd.set_meta("object_id", "valid_2")
	world_ref_dup.add_child(p2_rd)
	var b2_rd := StaticBody3D.new()
	b2_rd.collision_layer = 2
	p2_rd.add_child(b2_rd)

	var p3_rd := Node3D.new()
	p3_rd.add_to_group("placed_interior")
	p3_rd.set_meta("object_id", "valid_1")
	world_ref_dup.add_child(p3_rd)
	var b3_rd := StaticBody3D.new()
	b3_rd.collision_layer = 4
	p3_rd.add_child(b3_rd)

	var world_nat_dup := _create_world_node()
	var p1_nd := Node3D.new()
	p1_nd.add_to_group("placed_interior")
	p1_nd.set_meta("object_id", "valid_1")
	world_nat_dup.add_child(p1_nd)
	var b1_nd := StaticBody3D.new()
	b1_nd.collision_layer = 1
	p1_nd.add_child(b1_nd)

	var p2_nd := Node3D.new()
	p2_nd.add_to_group("placed_interior")
	p2_nd.set_meta("object_id", "valid_2")
	world_nat_dup.add_child(p2_nd)
	var b2_nd := StaticBody3D.new()
	b2_nd.collision_layer = 2
	p2_nd.add_child(b2_nd)

	var p3_nd := Node3D.new()
	p3_nd.add_to_group("placed_interior")
	p3_nd.set_meta("object_id", "valid_1")
	world_nat_dup.add_child(p3_nd)
	var b3_nd := StaticBody3D.new()
	b3_nd.collision_layer = 4
	p3_nd.add_child(b3_nd)

	var res_ref_dup: Dictionary = Reference.prepare_world_bodies(world_ref_dup, cat)
	var res_nat_dup: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat_dup, cat)

	_check(res_ref_dup == res_nat_dup and res_nat_dup.get("ok") == false, "atomic_duplicate_rejected")
	_check(b1_nd.collision_layer == 1 and b2_nd.collision_layer == 2 and b3_nd.collision_layer == 4, "atomic_duplicate_layers_unmutated_nat")
	_check(b1_rd.collision_layer == 1 and b2_rd.collision_layer == 2 and b3_rd.collision_layer == 4, "atomic_duplicate_layers_unmutated_ref")

	world_ref_dup.free()
	world_nat_dup.free()

	# Case C: 3rd node has layer conflict (collision_layer & INTERIOR_MASK != 0)
	var world_ref_lc := _create_world_node()
	var p1_rl := Node3D.new()
	p1_rl.add_to_group("placed_interior")
	p1_rl.set_meta("object_id", "valid_1")
	world_ref_lc.add_child(p1_rl)
	var b1_rl := StaticBody3D.new()
	b1_rl.collision_layer = 1
	p1_rl.add_child(b1_rl)

	var p2_rl := Node3D.new()
	p2_rl.add_to_group("placed_interior")
	p2_rl.set_meta("object_id", "valid_2")
	world_ref_lc.add_child(p2_rl)
	var b2_rl := StaticBody3D.new()
	b2_rl.collision_layer = 2
	p2_rl.add_child(b2_rl)

	var b3_rl := StaticBody3D.new()
	b3_rl.collision_layer = (1 << 19)
	world_ref_lc.add_child(b3_rl)

	var world_nat_lc := _create_world_node()
	var p1_nl := Node3D.new()
	p1_nl.add_to_group("placed_interior")
	p1_nl.set_meta("object_id", "valid_1")
	world_nat_lc.add_child(p1_nl)
	var b1_nl := StaticBody3D.new()
	b1_nl.collision_layer = 1
	p1_nl.add_child(b1_nl)

	var p2_nl := Node3D.new()
	p2_nl.add_to_group("placed_interior")
	p2_nl.set_meta("object_id", "valid_2")
	world_nat_lc.add_child(p2_nl)
	var b2_nl := StaticBody3D.new()
	b2_nl.collision_layer = 2
	p2_nl.add_child(b2_nl)

	var b3_nl := StaticBody3D.new()
	b3_nl.collision_layer = (1 << 19)
	world_nat_lc.add_child(b3_nl)

	var res_ref_lc: Dictionary = Reference.prepare_world_bodies(world_ref_lc, cat)
	var res_nat_lc: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat_lc, cat)

	_check(res_ref_lc == res_nat_lc and res_nat_lc.get("ok") == false, "atomic_layer_conflict_rejected")
	_check(b1_nl.collision_layer == 1 and b2_nl.collision_layer == 2, "atomic_layer_conflict_layers_unmutated_nat")
	_check(b1_rl.collision_layer == 1 and b2_rl.collision_layer == 2, "atomic_layer_conflict_layers_unmutated_ref")

	world_ref_lc.free()
	world_nat_lc.free()
func _test_empty_catalog_and_scene() -> void:
	var cat: Dictionary = {"assets": {}, "objects": {}}
	var world := _create_world_node()
	var res_ref: Dictionary = Reference.prepare_world_bodies(world, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world, cat)
	_check(res_ref == res_nat, "empty_catalog_and_scene_matches")
	_check(res_nat.get("ok") == true and res_nat.get("interior_bodies") == 0, "empty_ok")
	world.free()

func _test_filtered_catalog_objects() -> void:
	# Test various non-eligible catalog entries:
	# 1. kind != "interior" (e.g. "dts")
	# 2. collision_profile == "none"
	# 3. collision status != "source"
	# 4. shape_count == 0
	var cat: Dictionary = {
		"assets": {
			"a_dts": {"kind": "dts", "resource": {"collision": {"status": "source", "shape_count": 1}}},
			"a_none": {"kind": "interior", "resource": {"collision": {"status": "source", "shape_count": 1}}},
			"a_status": {"kind": "interior", "resource": {"collision": {"status": "synthetic", "shape_count": 1}}},
			"a_zero": {"kind": "interior", "resource": {"collision": {"status": "source", "shape_count": 0}}}
		},
		"objects": {
			"o_dts": {"object_id": "o_dts", "asset_id": "a_dts", "collision_profile": "source"},
			"o_none": {"object_id": "o_none", "asset_id": "a_none", "collision_profile": "none"},
			"o_status": {"object_id": "o_status", "asset_id": "a_status", "collision_profile": "source"},
			"o_zero": {"object_id": "o_zero", "asset_id": "a_zero", "collision_profile": "source"}
		}
	}
	var world := _create_world_node()
	var res_ref: Dictionary = Reference.prepare_world_bodies(world, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world, cat)
	_check(res_ref == res_nat, "filtered_catalog_matches")
	_check(res_nat.get("ok") == true and res_nat.get("interior_bodies") == 0, "filtered_catalog_empty_eligible")
	world.free()

func _test_missing_object_identity() -> void:
	var cat: Dictionary = _build_catalog([{"object_id": "interior_1", "asset_id": "asset_1"}])
	var world_ref := _create_world_node()
	var p_ref := Node3D.new()
	p_ref.add_to_group("placed_interior")
	world_ref.add_child(p_ref)
	var b_ref := StaticBody3D.new()
	p_ref.add_child(b_ref)

	var world_nat := _create_world_node()
	var p_nat := Node3D.new()
	p_nat.add_to_group("placed_interior")
	world_nat.add_child(p_nat)
	var b_nat := StaticBody3D.new()
	p_nat.add_child(b_nat)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat)
	_check(res_ref == res_nat, "missing_object_identity_matches")
	_check(res_nat.get("error") == "interior_object_identity_missing", "missing_object_identity_code")
	_check(b_nat.collision_layer == 1, "body_collision_layer_unchanged_on_error")

	world_ref.free()
	world_nat.free()

func _test_unexpected_instance() -> void:
	var cat: Dictionary = _build_catalog([{"object_id": "interior_1", "asset_id": "asset_1"}])
	var world_ref := _create_world_node()
	var p_ref := Node3D.new()
	p_ref.add_to_group("placed_interior")
	p_ref.set_meta("object_id", "interior_unlisted")
	world_ref.add_child(p_ref)
	var b_ref := StaticBody3D.new()
	p_ref.add_child(b_ref)

	var world_nat := _create_world_node()
	var p_nat := Node3D.new()
	p_nat.add_to_group("placed_interior")
	p_nat.set_meta("object_id", "interior_unlisted")
	world_nat.add_child(p_nat)
	var b_nat := StaticBody3D.new()
	p_nat.add_child(b_nat)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat)
	_check(res_ref == res_nat, "unexpected_instance_matches")
	_check(res_nat.get("error") == "interior_collision_instance_unexpected", "unexpected_instance_code")
	_check(res_nat.get("object_id") == "interior_unlisted", "unexpected_instance_object_id")

	world_ref.free()
	world_nat.free()

func _test_duplicate_instance() -> void:
	var cat: Dictionary = _build_catalog([{"object_id": "interior_1", "asset_id": "asset_1"}])
	var world_ref := _create_world_node()
	var p1_ref := Node3D.new()
	p1_ref.add_to_group("placed_interior")
	p1_ref.set_meta("object_id", "interior_1")
	world_ref.add_child(p1_ref)
	var b1_ref := StaticBody3D.new()
	p1_ref.add_child(b1_ref)

	var p2_ref := Node3D.new()
	p2_ref.add_to_group("placed_interior")
	p2_ref.set_meta("object_id", "interior_1")
	world_ref.add_child(p2_ref)
	var b2_ref := StaticBody3D.new()
	p2_ref.add_child(b2_ref)

	var world_nat := _create_world_node()
	var p1_nat := Node3D.new()
	p1_nat.add_to_group("placed_interior")
	p1_nat.set_meta("object_id", "interior_1")
	world_nat.add_child(p1_nat)
	var b1_nat := StaticBody3D.new()
	p1_nat.add_child(b1_nat)

	var p2_nat := Node3D.new()
	p2_nat.add_to_group("placed_interior")
	p2_nat.set_meta("object_id", "interior_1")
	world_nat.add_child(p2_nat)
	var b2_nat := StaticBody3D.new()
	p2_nat.add_child(b2_nat)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat)
	_check(res_ref == res_nat, "duplicate_instance_matches")
	_check(res_nat.get("error") == "interior_collision_instance_duplicate", "duplicate_instance_code")
	_check(res_nat.get("object_id") == "interior_1", "duplicate_instance_object_id")

	world_ref.free()
	world_nat.free()

func _test_layer_conflict() -> void:
	var cat: Dictionary = _build_catalog([])
	var world_ref := _create_world_node()
	var b_ref := StaticBody3D.new()
	b_ref.collision_layer = (1 << 19)
	world_ref.add_child(b_ref)

	var world_nat := _create_world_node()
	var b_nat := StaticBody3D.new()
	b_nat.collision_layer = (1 << 19)
	world_nat.add_child(b_nat)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat)
	_check(res_ref == res_nat, "layer_conflict_matches")
	_check(res_nat.get("error") == "interior_query_layer_conflict", "layer_conflict_code")

	world_ref.free()
	world_nat.free()

func _test_missing_instance() -> void:
	var cat: Dictionary = _build_catalog([
		{"object_id": "interior_1", "asset_id": "asset_1"},
		{"object_id": "interior_2", "asset_id": "asset_2"}
	])
	# Only interior_1 is present in the world; interior_2 is missing
	var world_ref := _create_world_node()
	var p_ref := Node3D.new()
	p_ref.add_to_group("placed_interior")
	p_ref.set_meta("object_id", "interior_1")
	world_ref.add_child(p_ref)
	var b_ref := StaticBody3D.new()
	p_ref.add_child(b_ref)

	var world_nat := _create_world_node()
	var p_nat := Node3D.new()
	p_nat.add_to_group("placed_interior")
	p_nat.set_meta("object_id", "interior_1")
	world_nat.add_child(p_nat)
	var b_nat := StaticBody3D.new()
	p_nat.add_child(b_nat)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat)
	_check(res_ref == res_nat, "missing_instance_matches")
	_check(res_nat.get("error") == "interior_collision_instance_missing", "missing_instance_code")
	_check(res_nat.get("object_id") == "interior_2", "missing_instance_object_id")
	_check(b_nat.collision_layer == 1, "body_collision_layer_not_updated_when_missing_instance")

	world_ref.free()
	world_nat.free()

func _test_custom_group_and_mask() -> void:
	var cat: Dictionary = _build_catalog([{"object_id": "interior_custom", "asset_id": "asset_custom"}])
	var custom_group: String = "my_custom_group"
	var custom_mask: int = 1 << 12

	var world_ref := _create_world_node()
	var p_ref := Node3D.new()
	p_ref.add_to_group(custom_group)
	p_ref.set_meta("object_id", "interior_custom")
	world_ref.add_child(p_ref)
	var b_ref := StaticBody3D.new()
	b_ref.collision_layer = 4
	p_ref.add_child(b_ref)

	var world_nat := _create_world_node()
	var p_nat := Node3D.new()
	p_nat.add_to_group(custom_group)
	p_nat.set_meta("object_id", "interior_custom")
	world_nat.add_child(p_nat)
	var b_nat := StaticBody3D.new()
	b_nat.collision_layer = 4
	p_nat.add_child(b_nat)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat, custom_group, custom_mask)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat, custom_group, custom_mask)
	_check(res_ref.get("ok") == res_nat.get("ok"), "custom_group_mask_ok_matches")
	_check(res_nat.get("interior_bodies") == 1, "custom_group_mask_count")
	_check(b_nat.collision_layer == (4 | (1 << 12)), "custom_mask_applied_nat")
	_check(b_ref.collision_layer == b_nat.collision_layer, "custom_mask_matches_ref")

	world_ref.free()
	world_nat.free()

## Protects: a world scene converted before the rename (its interior parents are in the retired group
## "sli008_placed_interior") is still bound by the default call, and a caller that still passes the retired name binds a
## scene made with the current group, so published worlds and an unchanged client keep their interior collision.
## Truth: the two spellings are the retired and current group names of the approved UNB-209 map, and the expected
## result is the single bound interior with the mask bit set, as in _test_valid_scenario; the GDScript reference does
## not know the retired spelling, so the native result is checked directly.
func _test_retired_group_name_is_still_bound() -> void:
	var cat: Dictionary = _build_catalog([{"object_id": "interior_old", "asset_id": "asset_old"}])
	for case: Array in [["sli008_placed_interior", ""], ["placed_interior", "sli008_placed_interior"]]:
		var world := _create_world_node()
		var parent := Node3D.new()
		parent.add_to_group(String(case[0]))
		parent.set_meta("object_id", "interior_old")
		world.add_child(parent)
		var body := StaticBody3D.new()
		body.collision_layer = 1
		parent.add_child(body)
		var result: Dictionary
		if String(case[1]).is_empty():
			result = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world, cat)
		else:
			result = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world, cat, String(case[1]))
		_check(result.get("ok") == true and result.get("interior_bodies") == 1, "retired_group_bound " + str(case) + " " + str(result))
		_check(body.collision_layer == (1 | (1 << 19)), "retired_group_mask_applied " + str(case))
		world.free()

func _test_multiple_interiors_and_non_interior_bodies() -> void:
	var cat: Dictionary = _build_catalog([
		{"object_id": "int_a", "asset_id": "asset_a"},
		{"object_id": "int_b", "asset_id": "asset_b"}
	])

	var world_ref := _create_world_node()
	# Non-interior body (e.g. terrain or prop) with layer 1
	var other_ref := StaticBody3D.new()
	other_ref.collision_layer = 1
	world_ref.add_child(other_ref)

	var pa_ref := Node3D.new()
	pa_ref.add_to_group("placed_interior")
	pa_ref.set_meta("object_id", "int_a")
	world_ref.add_child(pa_ref)
	var ba_ref := StaticBody3D.new()
	ba_ref.collision_layer = 2
	pa_ref.add_child(ba_ref)

	var pb_ref := Node3D.new()
	pb_ref.add_to_group("placed_interior")
	pb_ref.set_meta("object_id", "int_b")
	world_ref.add_child(pb_ref)
	var bb_ref := StaticBody3D.new()
	bb_ref.collision_layer = 4
	pb_ref.add_child(bb_ref)

	var world_nat := _create_world_node()
	var other_nat := StaticBody3D.new()
	other_nat.collision_layer = 1
	world_nat.add_child(other_nat)

	var pa_nat := Node3D.new()
	pa_nat.add_to_group("placed_interior")
	pa_nat.set_meta("object_id", "int_a")
	world_nat.add_child(pa_nat)
	var ba_nat := StaticBody3D.new()
	ba_nat.collision_layer = 2
	pa_nat.add_child(ba_nat)

	var pb_nat := Node3D.new()
	pb_nat.add_to_group("placed_interior")
	pb_nat.set_meta("object_id", "int_b")
	world_nat.add_child(pb_nat)
	var bb_nat := StaticBody3D.new()
	bb_nat.collision_layer = 4
	pb_nat.add_child(bb_nat)

	var res_ref: Dictionary = Reference.prepare_world_bodies(world_ref, cat)
	var res_nat: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", world_nat, cat)

	_check(res_ref.get("ok") == res_nat.get("ok"), "multi_ok_matches")
	_check(res_nat.get("interior_bodies") == 2, "multi_bodies_count")
	_check(other_nat.collision_layer == 1, "non_interior_body_layer_unchanged")
	_check(ba_nat.collision_layer == (2 | (1 << 19)), "ba_nat_layer")
	_check(bb_nat.collision_layer == (4 | (1 << 19)), "bb_nat_layer")

	world_ref.free()
	world_nat.free()
