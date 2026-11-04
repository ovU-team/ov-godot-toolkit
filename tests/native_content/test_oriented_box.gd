extends SceneTree

var failures: Array[String] = []
var reference: RefCounted
var native: Object
var assertion_count: int = 0
var catalog_box_count: Dictionary = {}

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var extension_manager: Object = Engine.get_singleton("GDExtensionManager")
	var load_result: int = extension_manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	_expect(load_result == 0 or load_result == 2, "native toolkit extension failed to load: " + str(load_result))
	reference = load("res://tests/native_content/reference_oriented_box.gd").new()
	native = ClassDB.instantiate("OVOrientedBoxQueries")
	_expect(native != null, "native oriented-box class did not register")
	if native == null:
		_finish()
		return
	_compare_synthetic_cases()
	_compare_catalog("OV_HUB_CATALOG", "Hub2012")
	_compare_catalog("OV_VOLCANO_CATALOG", "Volcano_Island")
	_finish()

func _compare_synthetic_cases() -> void:
	var identity: Dictionary = {"center": [0.0, 0.0, 0.0], "half_extents": [1.0, 2.0, 3.0], "basis": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]}
	var quarter_turn: Dictionary = identity.duplicate(true)
	quarter_turn["quaternion_xyzw"] = [0.0, 0.0, sin(PI / 4.0), cos(PI / 4.0)]
	quarter_turn["basis_columns"] = [[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
	quarter_turn.erase("basis")
	quarter_turn["containment"] = {"godot_local_intervals": [["open", -1.0, 1.0, "closed"], ["closed", -2.0, 2.0, "open"], ["closed", -3.0, 3.0, "closed"]]}
	var arbitrary: Dictionary = _canonical_box(Basis(Vector3(1.0, 2.0, 3.0).normalized(), 0.731), Vector3(9.0, -2.0, 4.0), Vector3(3.0, 2.0, 1.0))
	var axis_angle: Dictionary = identity.duplicate(true)
	axis_angle["rotation"] = [0.0, 0.0, 1.0, PI / 2.0]
	axis_angle["basis"] = [[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
	var mismatch: Dictionary = quarter_turn.duplicate(true)
	(mismatch["basis_columns"] as Array)[0] = [1.0, 0.0, 0.0]
	var bad_interval: Dictionary = quarter_turn.duplicate(true)
	bad_interval["containment"]["godot_local_intervals"][0][2] = 1.00001
	var wrong_space: Dictionary = identity.duplicate(true)
	wrong_space["space"] = "source_local"
	var missing_intervals: Dictionary = quarter_turn.duplicate(true)
	missing_intervals.erase("containment")
	var invalid_axis: Dictionary = identity.duplicate(true)
	invalid_axis["rotation"] = [0.0, 0.0, 0.0, 1.0]
	var nonfinite: Dictionary = identity.duplicate(true)
	nonfinite["basis"] = [[NAN, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
	var infinite_half: Dictionary = identity.duplicate(true)
	infinite_half["half_extents"] = [INF, 2.0, 3.0]
	var float_overflow: Dictionary = identity.duplicate(true)
	float_overflow["center"] = [1e300, 0.0, 0.0]
	var quaternion_overflow: Dictionary = identity.duplicate(true)
	quaternion_overflow["quaternion"] = [0.0, 0.0, 0.0, 1e300]
	var cases: Array[Dictionary] = [identity, quarter_turn, arbitrary, axis_angle, mismatch, bad_interval, wrong_space, missing_intervals, invalid_axis, nonfinite, infinite_half, float_overflow, quaternion_overflow]
	for index in range(cases.size()):
		_compare_box("synthetic-%d" % index, cases[index], _probe_points(cases[index]))
	var legacy: Dictionary = identity.duplicate(true)
	var legacy_reference: Dictionary = reference.parse(legacy)
	var legacy_native: Dictionary = native.call("parse", legacy)
	_expect(legacy_reference.get("ok", false) and legacy_native.get("ok", false), "legacy epsilon fixture must parse successfully")
	for point: Vector3 in [Vector3(1.0, 0.0, 0.0), Vector3(1.00009, 0.0, 0.0), Vector3(1.0001, 0.0, 0.0), Vector3(1.00011, 0.0, 0.0), Vector3(-1.00009, 0.0, 0.0), Vector3(-1.0001, 0.0, 0.0), Vector3(-1.00011, 0.0, 0.0)]:
		_compare_box("legacy-epsilon:%s" % str(point), legacy, [point])

func _canonical_box(basis: Basis, center: Vector3, half: Vector3) -> Dictionary:
	var columns: Array = [basis.x, basis.y, basis.z]
	var rows: Array = [Vector3(basis.x.x, basis.y.x, basis.z.x), Vector3(basis.x.y, basis.y.y, basis.z.y), Vector3(basis.x.z, basis.y.z, basis.z.z)]
	var q: Quaternion = basis.get_rotation_quaternion()
	return {"space": "godot_world", "center": [center.x, center.y, center.z], "half_extents": [half.x, half.y, half.z], "basis_columns": _vectors_to_arrays(columns), "basis_rows": _vectors_to_arrays(rows), "quaternion_xyzw": [q.x, q.y, q.z, q.w], "containment": {"godot_local_intervals": [["closed", -half.x, half.x, "open"], ["closed", -half.y, half.y, "open"], ["open", -half.z, half.z, "closed"]]}}

func _vectors_to_arrays(values: Array) -> Array:
	var output: Array = []
	for value: Vector3 in values:
		output.append([value.x, value.y, value.z])
	return output

func _probe_points(box: Dictionary) -> Array[Vector3]:
	var center: Vector3 = Vector3(box.center[0], box.center[1], box.center[2])
	return [center, center + Vector3(1.0, 0.0, 0.0), center + Vector3(1.0001, 0.0, 0.0), Vector3(NAN, 0.0, 0.0), Vector3(INF, 0.0, 0.0)]

func _compare_box(label: String, box: Dictionary, points: Array[Vector3]) -> void:
	var expected: Dictionary = reference.parse(box)
	var actual: Dictionary = native.call("parse", box)
	_expect(actual.get("ok") == expected.get("ok"), label + ": parse validity diverged")
	_expect(actual.get("error") == expected.get("error"), label + ": parse error diverged")
	if expected.get("ok", false):
		_expect(actual["inverse"] == expected["inverse"], label + ": inverse transform diverged")
		_expect(actual["half_extents"] == expected["half_extents"], label + ": half extents diverged")
		_expect(actual.get("intervals", null) == expected.get("intervals", null), label + ": canonical intervals diverged")
	for point in points:
		var expected_inside: bool = reference.contains(expected, point)
		var actual_inside: bool = native.call("contains", actual, point)
		_expect(actual_inside == expected_inside, label + ": containment diverged at " + str(point))
	if expected.get("ok", false) and expected.has("intervals"):
		var half: Vector3 = Vector3(box.half_extents[0], box.half_extents[1], box.half_extents[2])
		var center: Vector3 = Vector3(box.center[0], box.center[1], box.center[2])
		var basis: Basis = Basis(Vector3(box.basis_columns[0][0], box.basis_columns[0][1], box.basis_columns[0][2]), Vector3(box.basis_columns[1][0], box.basis_columns[1][1], box.basis_columns[1][2]), Vector3(box.basis_columns[2][0], box.basis_columns[2][1], box.basis_columns[2][2]))
		for local: Vector3 in [Vector3(-half.x, 0.0, 0.0), Vector3(half.x, 0.0, 0.0), Vector3(0.0, -half.y, 0.0), Vector3(0.0, half.y, 0.0), Vector3(0.0, 0.0, -half.z), Vector3(0.0, 0.0, half.z)]:
			var point: Vector3 = center + basis * local
			_expect(native.call("contains", actual, point) == reference.contains(expected, point), label + ": open/closed face diverged at " + str(local))
		for corner_bits: int in range(8):
			var corner := Vector3(half.x if corner_bits & 1 else -half.x, half.y if corner_bits & 2 else -half.y, half.z if corner_bits & 4 else -half.z)
			var corner_point: Vector3 = center + basis * corner
			_expect(native.call("contains", actual, corner_point) == reference.contains(expected, corner_point), label + ": interval corner diverged at " + str(corner))

func _compare_catalog(environment_name: String, catalog_name: String) -> void:
	var path: String = OS.get_environment(environment_name)
	if path.is_empty():
		print("SKIP: set " + environment_name + " to a prepared " + catalog_name + " catalog to compare real permission areas")
		return
	var file: FileAccess = FileAccess.open(path, FileAccess.READ)
	if file == null:
		_failures_append("could not read " + catalog_name + " catalog: " + path)
		return
	var document: Variant = JSON.parse_string(file.get_as_text())
	if not document is Dictionary or not document.get("permission_areas") is Dictionary:
		_failures_append("invalid " + catalog_name + " catalog")
		return
	var count: int = 0
	for area_id: Variant in document.permission_areas:
		var area: Dictionary = document.permission_areas[area_id]
		if not area.has("oriented_box"):
			continue
		var box: Dictionary = area.oriented_box
		_compare_box(catalog_name + ":" + str(area_id), box, _probe_points(box))
		count += 1
	catalog_box_count[catalog_name] = count
	_expect(count > 0, catalog_name + " catalog had no oriented permission areas")

func _expect(condition: bool, message: String) -> void:
	assertion_count += 1
	if not condition:
		_failures_append(message)

func _failures_append(message: String) -> void:
	failures.append(message)

func _finish() -> void:
	print("oriented-box differential assertions=%d synthetic_cases=%d Hub2012_boxes=%d Volcano_Island_boxes=%d" % [assertion_count, 13, catalog_box_count.get("Hub2012", 0), catalog_box_count.get("Volcano_Island", 0)])
	if failures.is_empty():
		print("oriented-box differential proof passed")
		quit(0)
	else:
		for failure in failures:
			push_error(failure)
		quit(1)
