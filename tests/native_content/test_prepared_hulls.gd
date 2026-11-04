extends SceneTree

var checks: int = 0
var failures: int = 0
var real_roots: int = 0
var real_files: int = 0
const Reference = preload("res://tests/native_content/reference_prepared_hulls.gd")

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	var manager: Object = Engine.get_singleton("GDExtensionManager")
	var load_result: int = manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	_check(load_result == 0 or load_result == 2, "extension_loaded")
	if not ClassDB.class_exists("OVPreparedHulls"):
		_check(false, "native_class_registered")
		_finish()
		return
	_check(true, "native_class_registered")
	_run_synthetic()
	var roots: PackedStringArray = OS.get_cmdline_user_args()
	if not roots.is_empty():
		_check(roots.size() == 2, "two_prepared_roots_supplied")
		for root: String in roots:
			_compare_prepared_root(root)
	_finish()

func _run_synthetic() -> void:
	var valid_tetra: String = "[sub_resource type=\"ConvexPolygonShape3D\" id=\"HullA\"]\npoints = PackedVector3Array(0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1)\n[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\nshape = SubResource(\"HullA\")\n"
	var synthetic: Array[Dictionary] = [
		{"name": "empty", "text": ""},
		{"name": "no_subresources", "text": "[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\n"},
		{"name": "valid_tetra", "text": valid_tetra},
		{"name": "degenerate_under_four_points", "text": "[sub_resource type=\"ConvexPolygonShape3D\" id=\"Small\"]\npoints = PackedVector3Array(0, 0, 0, 1, 0, 0, 0, 1, 0)\nshape = SubResource(\"Small\")\n"},
		{"name": "degenerate_non_triplet", "text": "[sub_resource type=\"ConvexPolygonShape3D\" id=\"Odd\"]\npoints = PackedVector3Array(0, 0, 0, 1)\nshape = SubResource(\"Odd\")\n"},
		{"name": "two_hulls_source_order", "text": valid_tetra + valid_tetra.replace("HullA", "HullB")},
		{"name": "transform_unsupported", "text": "[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\ntransform = Transform3D.IDENTITY\n"},
		{"name": "position_unsupported", "text": "[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\nposition = Vector3.ZERO\n"},
		{"name": "rotation_unsupported", "text": "[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\nrotation = Vector3.ZERO\n"},
		{"name": "quaternion_unsupported", "text": "[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\nquaternion = Quaternion.IDENTITY\n"},
		{"name": "scale_unsupported", "text": "[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\nscale = Vector3.ONE\n"},
		{"name": "transform_keyword_before_collision_ignored", "text": "transform = Transform3D.IDENTITY\n" + "[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\n"},
		{"name": "subresource_reference_mismatch", "text": valid_tetra.replace("shape = SubResource(\"HullA\")\n", "")},
		{"name": "orphan_reference_mismatch", "text": "[node name=\"Collision\" type=\"StaticBody3D\" parent=\".\"]\nshape = SubResource(\"Missing\")\n"},
		{"name": "malformed_number_permissive", "text": valid_tetra.replace("0, 0, 0, 1,", "not-a-number, 0, 0, 1,")}
	]
	for case: Dictionary in synthetic:
		_compare_text(String(case["text"]), "synthetic_" + String(case["name"]))

func _compare_prepared_root(root: String) -> void:
	real_roots += 1
	var seen_assets: Dictionary = {}
	for world: String in ["Hub2012", "Volcano_Island"]:
		var directory: String = root.path_join("generated/sli008").path_join(world).path_join("interior_renderables")
		var asset_ids: PackedStringArray = DirAccess.get_directories_at(directory)
		asset_ids.sort()
		for asset_id: String in asset_ids:
			if seen_assets.has(asset_id):
				continue
			seen_assets[asset_id] = true
			var scene_path: String = directory.path_join(asset_id).path_join("interior.tscn")
			_check(FileAccess.file_exists(scene_path), "prepared_scene_exists_" + asset_id)
			if not FileAccess.file_exists(scene_path):
				continue
			var text: String = FileAccess.get_file_as_string(scene_path)
			_compare_text(text, "prepared_" + root.get_file() + "_" + world + "_" + asset_id)
			real_files += 1

func _compare_text(text: String, label: String) -> void:
	var expected: Dictionary = Reference.parse(text)
	var actual: Variant = ClassDB.class_call_static("OVPreparedHulls", "parse", text)
	_check(actual is Dictionary and actual == expected, "exact_parse_" + label)

func _check(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		push_error("PREPARED_HULL_ASSERTION_FAILED " + label)

func _finish() -> void:
	var passed: bool = failures == 0
	print(JSON.stringify({"scope": "native_prepared_hulls_differential", "checks": checks, "failures": failures, "real_roots": real_roots, "real_unique_assets": real_files, "ok": passed}))
	if passed:
		print("NATIVE_PREPARED_HULLS_OK")
	quit(0 if passed else 1)
