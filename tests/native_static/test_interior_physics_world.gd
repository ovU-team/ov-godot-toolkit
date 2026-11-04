extends SceneTree

const Retained = preload("res://tests/native_static/reference_interior_physics_world.gd")

var checks: int = 0
var failures: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var manager: Object = Engine.get_singleton("GDExtensionManager")
	var load_result: int = manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	_check(load_result == 0 or load_result == 2, "extension_loaded")
	if not ClassDB.class_exists("OVInteriorPhysicsWorld"):
		_check(false, "native_class_registered")
		_finish()
		return
	_check(true, "native_class_registered")
	var instances: Array[Dictionary] = _instances()
	var distinguishing_scale: Vector3 = Vector3(8.0e-13, 1.0000000656873453e-5, 8.0e-13)
	_check(is_equal_approx(distinguishing_scale.x, distinguishing_scale.y), "gdscript_double_scale_tolerance_boundary")
	var expected_owner: RefCounted = Retained.new()
	var actual: Object = ClassDB.instantiate("OVInteriorPhysicsWorld")
	_check(actual != null, "native_instance_created")
	if actual == null:
		expected_owner.call("reset")
		_finish()
		return
	var expected: Dictionary = expected_owner.call("configure", instances)
	var native: Dictionary = actual.call("configure", instances)
	_compare_result(expected, native)
	_check(native["stats"]["non_uniform_scale_flagged"] == 1 and native["stats"]["flagged_object_ids"] == ["interior-a"], "scale_flag_matches_double_tolerance_boundary")
	_check(actual.call("is_configured"), "native_marks_configured")
	_check(not bool(actual.call("configure", instances).get("ok", false)), "second_configuration_rejected")
	_check(_native_shape_reuse(native), "same_asset_shapes_reused")
	_check(_native_body_transforms(native, instances), "full_affine_transforms_preserved")
	_check(actual.call("reset"), "native_reset_succeeds")
	_check(not actual.call("is_configured"), "native_reset_state_cleared")
	_check(not bool(actual.call("configure", instances).get("ok", false)), "configuration_remains_consumed_after_reset")
	_check(expected_owner.call("reset"), "reference_reset_succeeds")
	actual = null
	expected_owner = null
	for cycle: int in range(3):
		var repeated: Object = ClassDB.instantiate("OVInteriorPhysicsWorld")
		var repeated_result: Dictionary = repeated.call("configure", instances)
		_check(bool(repeated_result.get("ok", false)), "repeated_configure_%d" % cycle)
		_check(bool(repeated.call("reset")), "repeated_reset_%d" % cycle)
		repeated = null
	_finish()

func _instances() -> Array[Dictionary]:
	var points: PackedVector3Array = PackedVector3Array([
		Vector3(0, 0, 0), Vector3(1, 0, 0), Vector3(0, 1, 0), Vector3(0, 0, 1)
	])
	var hulls: Array[Dictionary] = [{"points": points}]
	var angle: float = 0.25
	var rotation: Quaternion = Quaternion(Vector3.UP, angle)
	var first_transform: Transform3D = Transform3D(Basis(rotation).scaled(Vector3(1.0, 2.0, 1.0)), Vector3(10.0, 20.0, -4.0))
	var second_transform: Transform3D = Transform3D(Basis(rotation), Vector3(-3.0, 4.0, 9.0))
	var precision_scale: Vector3 = Vector3(8.0e-13, 1.0000000656873453e-5, 8.0e-13)
	var precision_transform: Transform3D = Transform3D(Basis.IDENTITY.scaled(precision_scale), Vector3(2.0, -1.0, 5.0))
	return [
		{"object_id": "interior-a", "asset_id": "asset-shared", "transform": first_transform, "rotation_angle": angle, "scale": Vector3(1.0, 2.0, 1.0), "catalog_transform": {"rotation": [0.0, 0.0, 0.0, angle], "scale": Vector3(1.0, 2.0, 1.0)}, "hulls": hulls},
		{"object_id": "interior-empty", "asset_id": "asset-empty", "hulls": []},
		{"object_id": "interior-b", "asset_id": "asset-shared", "transform": second_transform, "rotation_angle": angle, "scale": Vector3.ONE, "catalog_transform": {"rotation": [0.0, 0.0, 0.0, angle], "scale": Vector3.ONE}, "hulls": hulls},
		{"object_id": "interior-precision", "asset_id": "asset-shared", "transform": precision_transform, "rotation_angle": 0.0, "scale": precision_scale, "catalog_transform": {"rotation": [0.0, 0.0, 0.0, 0.0], "scale": precision_scale}, "hulls": hulls}
	]

func _compare_result(expected: Dictionary, actual: Dictionary) -> void:
	_check(bool(actual.get("ok", false)) == bool(expected.get("ok", false)), "configure_ok_matches")
	if not bool(expected.get("ok", false)) or not bool(actual.get("ok", false)):
		_check(actual.get("error", "") == expected.get("error", ""), "configure_error_matches")
		return
	for key: String in ["aabb", "owner", "object_ids", "axis_aligned", "stats"]:
		_check(actual[key] == expected[key], "exact_output_" + key)
	_check(actual["body_objects"].size() == expected["body_objects"].size(), "body_map_size_matches")
	for id: String in actual["object_ids"]:
		_check(actual["body_objects"].values().has(id), "native_body_map_contains_" + id)
	for key: String in ["instances", "hulls", "non_uniform_scale_flagged", "flagged_object_ids", "degenerate_hulls_skipped", "empty_collision_instances", "assets"]:
		_check(actual["stats"][key] == expected["stats"][key], "exact_stat_" + key)

func _native_shape_reuse(result: Dictionary) -> bool:
	var bodies: Array = result["body_objects"].keys()
	if bodies.size() != 3:
		return false
	var shared_shape: RID = PhysicsServer3D.body_get_shape(bodies[0], 0)
	for body_variant: Variant in bodies:
		var body: RID = body_variant
		if PhysicsServer3D.body_get_shape_count(body) != 1 or PhysicsServer3D.body_get_shape(body, 0) != shared_shape:
			return false
	return true

func _native_body_transforms(result: Dictionary, instances: Array[Dictionary]) -> bool:
	var bodies: Dictionary = result["body_objects"]
	for instance: Dictionary in instances:
		if not bodies.values().has(instance["object_id"]):
			continue
		for body_variant: Variant in bodies:
			var body: RID = body_variant
			if String(bodies[body]) == String(instance["object_id"]):
				if PhysicsServer3D.body_get_state(body, PhysicsServer3D.BODY_STATE_TRANSFORM) != instance["transform"]:
					return false
	return true

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("INTERIOR_PHYSICS_ASSERTION_FAILED " + label)

func _finish() -> void:
	var passed: bool = failures == 0
	print(JSON.stringify({"scope": "native_interior_physics_world", "checks": checks, "failures": failures, "ok": passed}))
	if passed:
		print("NATIVE_INTERIOR_PHYSICS_WORLD_OK")
	quit(0 if passed else 1)
