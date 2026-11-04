extends RefCounted
## Retained parser extracted from authority_provider.gd (source SHA-256: 532b9f6c9800d4753c0167564c9cb37cea406535785554ec01b77d180803332a).
## Only the FileAccess/cache boundary is removed; regex, filtering, ordering,
## numeric conversion and reference-count behavior remain source-identical.

static func parse(text: String) -> Dictionary:
	var parsed: Variant = _local_hulls(text)
	if parsed is String:
		var source_error: String = parsed
		var code: String = "transform_unsupported" if source_error == "interior_collision_transform_unsupported" else "count_mismatch"
		return {"ok": false, "error": code}
	var result: Dictionary = parsed
	return {"ok": true, "hulls": result["hulls"], "shape_count": result["shape_count"], "degenerate": result["degenerate"]}

static func _local_hulls(text: String) -> Variant:
	var collision_at: int = text.find('[node name="Collision" type="StaticBody3D" parent="."]')
	if collision_at >= 0:
		var tail: String = text.substr(collision_at)
		for keyword: String in ["\ntransform =", "\nposition =", "\nrotation =", "\nquaternion =", "\nscale ="]:
			if tail.contains(keyword):
				return "interior_collision_transform_unsupported"
	var regex: RegEx = RegEx.new()
	regex.compile("\\[sub_resource type=\"ConvexPolygonShape3D\" id=\"([^\"]+)\"\\]\\s*points = PackedVector3Array\\(([^)]*)\\)")
	var hulls: Array = []
	var shape_count: int = 0
	var degenerate: int = 0
	for match: RegExMatch in regex.search_all(text):
		shape_count += 1
		var values: PackedStringArray = match.get_string(2).split(",", false)
		if values.size() % 3 != 0 or values.size() < 12:
			degenerate += 1
			continue
		var points := PackedVector3Array()
		for i: int in range(0, values.size(), 3):
			points.append(Vector3(values[i].to_float(), values[i + 1].to_float(), values[i + 2].to_float()))
		hulls.append({"points": points})
	var references: int = text.count('shape = SubResource("')
	if references != shape_count:
		return "interior_collision_count_mismatch"
	return {"hulls": hulls, "shape_count": shape_count, "degenerate": degenerate}
