extends RefCounted
## Test-only extraction of authority_provider.gd oriented-box parsing and
## containment rules. Source authority_provider.gd SHA-256:
## bf320330f80b364c1a3eefbd547ef55d9c076a2d41e6b39af0d20cb66b8f882a

const COLLISION_EPSILON: float = 0.0001

func parse(box: Dictionary) -> Dictionary:
	var value: Variant = _area_oriented_box({"oriented_box": box})
	if value is String:
		return {"ok": false, "error": "invalid_oriented_box"}
	var result: Dictionary = value
	result["ok"] = true
	result["error"] = ""
	return result

func contains(parsed: Dictionary, point: Vector3, epsilon: float = COLLISION_EPSILON) -> bool:
	if not parsed.get("ok", false) or not _permission_finite_vec(point):
		return false
	var local: Vector3 = parsed["inverse"] * point
	if parsed.has("intervals"):
		var intervals: Array = parsed["intervals"]
		for axis in range(3):
			var interval: Array = intervals[axis]
			var coordinate: float = local[axis]
			var lower: float = float(interval[1])
			var upper: float = float(interval[2])
			if coordinate < lower or coordinate > upper or (coordinate == lower and interval[0] == "open") or (coordinate == upper and interval[3] == "open"):
				return false
		return true
	var half: Vector3 = parsed["half_extents"]
	if absf(local.x) > half.x + epsilon or absf(local.y) > half.y + epsilon or absf(local.z) > half.z + epsilon:
		return false
	return true

func _area_oriented_box(area: Dictionary) -> Variant:
	var present: bool = area.has("oriented_box")
	var raw: Variant = area.get("oriented_box")
	if not present and area.get("bounds") is Dictionary:
		present = (area["bounds"] as Dictionary).has("oriented_box")
		raw = (area["bounds"] as Dictionary).get("oriented_box")
	if not present:
		return null
	if not (raw is Dictionary):
		return "permission_bounds_unverified"
	var box: Dictionary = raw
	if str(box.get("space", "godot_world")) != "godot_world" or not _finite_array3(box.get("center")) or not _finite_array3(box.get("half_extents")):
		return "permission_bounds_unverified"
	var half: Vector3 = _array_to_vec3(box["half_extents"])
	if not _permission_finite_vec(half) or not _permission_finite_vec(_array_to_vec3(box["center"])):
		return "permission_bounds_unverified"
	if half.x <= 0.0 or half.y <= 0.0 or half.z <= 0.0:
		return "permission_bounds_unverified"
	var frames: Array[Basis] = []
	for field: String in ["basis_columns", "basis_rows", "basis"]:
		if not box.has(field):
			continue
		var vectors: Variant = box[field]
		if not (vectors is Array) or vectors.size() != 3 or not _finite_array3(vectors[0]) or not _finite_array3(vectors[1]) or not _finite_array3(vectors[2]):
			return "permission_bounds_unverified"
		var candidate: Basis = Basis(_array_to_vec3(vectors[0]), _array_to_vec3(vectors[1]), _array_to_vec3(vectors[2]))
		if field == "basis_rows":
			candidate = candidate.transposed()
		if not _permission_rotation_valid(candidate):
			return "permission_bounds_unverified"
		frames.append(candidate)
	for field: String in ["quaternion_xyzw", "quaternion"]:
		if not box.has(field):
			continue
		var values: Variant = box[field]
		if not _permission_array4(values):
			return "permission_bounds_unverified"
		var quat: Quaternion = Quaternion(float(values[0]), float(values[1]), float(values[2]), float(values[3]))
		if not is_finite(quat.length_squared()) or absf(quat.length_squared() - 1.0) > 0.0001:
			return "permission_bounds_unverified"
		frames.append(Basis(quat.normalized()))
	if box.has("rotation"):
		var values: Variant = box["rotation"]
		if not _permission_array4(values):
			return "permission_bounds_unverified"
		var axis: Vector3 = Vector3(float(values[0]), float(values[1]), float(values[2]))
		if axis.length() > 1e-6:
			frames.append(Basis(axis.normalized(), float(values[3])))
		elif absf(float(values[3])) <= 1e-6:
			frames.append(Basis.IDENTITY)
		else:
			return "permission_bounds_unverified"
	if frames.is_empty():
		return "permission_bounds_unverified"
	var basis: Basis = frames[0]
	for frame: Basis in frames:
		if not _permission_rotation_valid(frame) or frame.x.distance_to(basis.x) > 0.0001 or frame.y.distance_to(basis.y) > 0.0001 or frame.z.distance_to(basis.z) > 0.0001:
			return "permission_bounds_unverified"
	var result: Dictionary = {"inverse": Transform3D(basis, _array_to_vec3(box["center"])).affine_inverse(), "half_extents": half}
	var canonical: bool = box.has("quaternion_xyzw") or box.has("basis_columns") or box.has("basis_rows")
	if canonical or box.has("containment"):
		var containment: Variant = box.get("containment")
		if not (containment is Dictionary):
			return "permission_bounds_unverified"
		var intervals: Variant = containment.get("godot_local_intervals")
		if not (intervals is Array) or intervals.size() != 3:
			return "permission_bounds_unverified"
		for axis in range(3):
			var row: Variant = intervals[axis]
			if not (row is Array) or row.size() != 4 or row[0] not in ["open", "closed"] or row[3] not in ["open", "closed"] or not _finite_number(row[1]) or not _finite_number(row[2]):
				return "permission_bounds_unverified"
			if float(row[1]) >= float(row[2]) or float(row[1]) != -float(box["half_extents"][axis]) or float(row[2]) != float(box["half_extents"][axis]):
				return "permission_bounds_unverified"
		result["intervals"] = intervals
	return result

func _permission_array4(value: Variant) -> bool:
	return value is Array and value.size() == 4 and _finite_number(value[0]) and _finite_number(value[1]) and _finite_number(value[2]) and _finite_number(value[3])

func _permission_rotation_valid(value: Basis) -> bool:
	return is_finite(value.determinant()) and absf(value.determinant() - 1.0) <= 0.0001 and absf(value.x.length_squared() - 1.0) <= 0.0001 and absf(value.y.length_squared() - 1.0) <= 0.0001 and absf(value.z.length_squared() - 1.0) <= 0.0001 and absf(value.x.dot(value.y)) <= 0.0001 and absf(value.x.dot(value.z)) <= 0.0001 and absf(value.y.dot(value.z)) <= 0.0001

func _permission_finite_vec(value: Vector3) -> bool:
	return is_finite(value.x) and is_finite(value.y) and is_finite(value.z)

func _finite_number(value: Variant) -> bool:
	return (value is int or value is float) and is_finite(float(value))

func _finite_array3(raw: Variant) -> bool:
	if not (raw is Array) or (raw as Array).size() != 3:
		return false
	for item in raw:
		if not _finite_number(item):
			return false
	return true

func _array_to_vec3(raw: Array) -> Vector3:
	return Vector3(float(raw[0]), float(raw[1]), float(raw[2]))
