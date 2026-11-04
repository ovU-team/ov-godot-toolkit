extends SceneTree

const Reference = preload("res://tests/native_content/reference_world_delivery.gd")

var checks: int = 0
var failures: int = 0
var fixture_counter: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _check(condition: bool, description: String) -> void:
	checks += 1
	if not condition:
		failures += 1
		print("[FAIL] " + description)
	else:
		print("[PASS] " + description)

func _finish() -> void:
	print("CHECKS: " + str(checks) + ", FAILURES: " + str(failures))
	if failures > 0:
		quit(1)
	else:
		print("NATIVE_WORLD_DELIVERY_RUNTIME_OK")
		quit(0)

func _make_temp_path(prefix: String) -> String:
	fixture_counter += 1
	var base_dir := OS.get_cache_dir().path_join("ov_world_delivery_tests")
	DirAccess.make_dir_recursive_absolute(base_dir)
	return base_dir.path_join(prefix + "_" + str(Time.get_ticks_usec()) + "_" + str(fixture_counter) + ".bin")

func _cleanup_path(path: String) -> void:
	if FileAccess.file_exists(path):
		DirAccess.remove_absolute(ProjectSettings.globalize_path(path))

func _write_file(path: String, content: PackedByteArray) -> void:
	var handle := FileAccess.open(path, FileAccess.WRITE)
	if handle != null:
		handle.store_buffer(content)
		handle.close()

func _run() -> void:
	var manager: Object = Engine.get_singleton("GDExtensionManager")
	var load_result: int = manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	_check(load_result == 0 or load_result == 2, "extension_loaded")
	if not ClassDB.class_exists("OVWorldDeliveryRuntime"):
		_check(false, "native_class_registered")
		_finish()
		return
	_check(true, "native_class_registered")

	_test_sha256_bytes_differential()
	_test_file_matches_and_verify_paths_differential()
	_test_remove_partial_differential()
	_test_validate_uid_registry_bytes_differential()

	_finish()

func _test_sha256_bytes_differential() -> void:
	var vectors: Array[PackedByteArray] = [
		PackedByteArray(),
		"hello world".to_utf8_buffer(),
		"The quick brown fox jumps over the lazy dog".to_utf8_buffer(),
		PackedByteArray([0, 1, 2, 255, 254, 128])
	]
	for data in vectors:
		var ref_hash: String = Reference.sha256_bytes(data)
		var nat_hash: String = OVWorldDeliveryRuntime.sha256_bytes(data)
		_check(ref_hash == nat_hash and not ref_hash.is_empty(), "sha256_bytes_matches_reference")

func _test_file_matches_and_verify_paths_differential() -> void:
	var path_a := _make_temp_path("pkg_a")
	var path_b := _make_temp_path("pkg_b")
	var data_a := "alpha package content".to_utf8_buffer()
	var data_b := "beta package content 123456789".to_utf8_buffer()
	_write_file(path_a, data_a)
	_write_file(path_b, data_b)

	var pkg_a := {"id": "pkg_a", "bytes": data_a.size(), "sha256": Reference.sha256_bytes(data_a)}
	var pkg_b := {"id": "pkg_b", "bytes": data_b.size(), "sha256": Reference.sha256_bytes(data_b)}

	# 1. Matching single file
	var ref_match_a: bool = Reference.file_matches(path_a, pkg_a)
	var nat_match_a: bool = OVWorldDeliveryRuntime.file_matches(path_a, pkg_a)
	_check(ref_match_a == true and nat_match_a == true, "file_matches_valid")

	# 2. Case-insensitive sha256 in package
	var pkg_a_upper := pkg_a.duplicate(true)
	pkg_a_upper["sha256"] = String(pkg_a["sha256"]).to_upper()
	_check(Reference.file_matches(path_a, pkg_a_upper) == true, "file_matches_ref_case_insensitive")
	_check(OVWorldDeliveryRuntime.file_matches(path_a, pkg_a_upper) == true, "file_matches_nat_case_insensitive")

	# 3. Size mismatch
	var pkg_a_bad_size := pkg_a.duplicate(true)
	pkg_a_bad_size["bytes"] = data_a.size() + 1
	_check(Reference.file_matches(path_a, pkg_a_bad_size) == false, "file_matches_ref_bad_size")
	_check(OVWorldDeliveryRuntime.file_matches(path_a, pkg_a_bad_size) == false, "file_matches_nat_bad_size")

	# 4. Hash mismatch
	var pkg_a_bad_hash := pkg_a.duplicate(true)
	pkg_a_bad_hash["sha256"] = "0".repeat(64)
	_check(Reference.file_matches(path_a, pkg_a_bad_hash) == false, "file_matches_ref_bad_hash")
	_check(OVWorldDeliveryRuntime.file_matches(path_a, pkg_a_bad_hash) == false, "file_matches_nat_bad_hash")

	# 5. Non-existent file
	var missing_path := _make_temp_path("missing")
	_check(Reference.file_matches(missing_path, pkg_a) == false, "file_matches_ref_missing")
	_check(OVWorldDeliveryRuntime.file_matches(missing_path, pkg_a) == false, "file_matches_nat_missing")

	# 5a. Fractional float, negative, or zero bytes
	var pkg_a_frac_bytes := pkg_a.duplicate(true)
	pkg_a_frac_bytes["bytes"] = float(data_a.size()) + 0.5
	_check(Reference.file_matches(path_a, pkg_a_frac_bytes) == OVWorldDeliveryRuntime.file_matches(path_a, pkg_a_frac_bytes), "file_matches_fractional_bytes_differential")

	var pkg_a_neg_bytes := pkg_a.duplicate(true)
	pkg_a_neg_bytes["bytes"] = -1
	_check(Reference.file_matches(path_a, pkg_a_neg_bytes) == false, "file_matches_ref_neg_bytes")
	_check(OVWorldDeliveryRuntime.file_matches(path_a, pkg_a_neg_bytes) == false, "file_matches_nat_neg_bytes")

	var pkg_a_zero_bytes := pkg_a.duplicate(true)
	pkg_a_zero_bytes["bytes"] = 0
	_check(Reference.file_matches(path_a, pkg_a_zero_bytes) == false, "file_matches_ref_zero_bytes")
	_check(OVWorldDeliveryRuntime.file_matches(path_a, pkg_a_zero_bytes) == false, "file_matches_nat_zero_bytes")

	# 5b. Mixed-case sha256
	var mixed_sha := String(pkg_a["sha256"]).substr(0, 32).to_upper() + String(pkg_a["sha256"]).substr(32).to_lower()
	var pkg_a_mixed := pkg_a.duplicate(true)
	pkg_a_mixed["sha256"] = mixed_sha
	_check(Reference.file_matches(path_a, pkg_a_mixed) == true, "file_matches_ref_mixed_sha")
	_check(OVWorldDeliveryRuntime.file_matches(path_a, pkg_a_mixed) == true, "file_matches_nat_mixed_sha")

	# 6. verify_package_paths success
	var pkgs := [pkg_a, pkg_b]
	var paths := [path_a, path_b]
	_check(Reference.verify_package_paths(pkgs, paths) == true, "verify_package_paths_ref_ok")
	_check(OVWorldDeliveryRuntime.verify_package_paths(pkgs, paths) == true, "verify_package_paths_nat_ok")

	# 7. Size mismatch between packages and paths
	_check(Reference.verify_package_paths(pkgs, [path_a]) == false, "verify_package_paths_ref_size_mismatch")
	_check(OVWorldDeliveryRuntime.verify_package_paths(pkgs, [path_a]) == false, "verify_package_paths_nat_size_mismatch")

	# 8. Type mismatch in elements
	_check(Reference.verify_package_paths(["not_a_dict"], [path_a]) == false, "verify_package_paths_ref_bad_type")
	_check(OVWorldDeliveryRuntime.verify_package_paths(["not_a_dict"], [path_a]) == false, "verify_package_paths_nat_bad_type")

	# 9. One mismatch in list
	var bad_pkgs := [pkg_a, pkg_a_bad_hash]
	_check(Reference.verify_package_paths(bad_pkgs, paths) == false, "verify_package_paths_ref_one_mismatch")
	_check(OVWorldDeliveryRuntime.verify_package_paths(bad_pkgs, paths) == false, "verify_package_paths_nat_one_mismatch")

	_cleanup_path(path_a)
	_cleanup_path(path_b)

func _test_remove_partial_differential() -> void:
	var path_ref := _make_temp_path("remove_ref")
	var path_nat := _make_temp_path("remove_nat")
	_write_file(path_ref, "tmp data".to_utf8_buffer())
	_write_file(path_nat, "tmp data".to_utf8_buffer())
	_check(FileAccess.file_exists(path_ref) and FileAccess.file_exists(path_nat), "temp_files_created_before_removal")

	Reference.remove_partial(path_ref)
	OVWorldDeliveryRuntime.remove_partial(path_nat)
	_check(not FileAccess.file_exists(path_ref), "remove_partial_ref_deleted")
	_check(not FileAccess.file_exists(path_nat), "remove_partial_nat_deleted")

	# Idempotent on missing path
	Reference.remove_partial(path_ref)
	OVWorldDeliveryRuntime.remove_partial(path_nat)
	_check(true, "remove_partial_idempotent")

func _test_validate_uid_registry_bytes_differential() -> void:
	var path_a := "res://tests/native_content/test_resource_registry.gd"
	var path_b := "res://project.godot"
	var reg_path := "res://tests/native_content/reference_world_delivery.gd"
	var allowed := PackedStringArray([path_b, path_a, reg_path])
	allowed.sort()

	var valid_doc := {
		"schema": "ov.resource-uid-registry/v1",
		"world_id": "Hub2012",
		"entry_paths": Array(allowed),
		"products": [],
		"uids": []
	}
	var valid_bytes: PackedByteArray = JSON.stringify(valid_doc).to_utf8_buffer()
	var valid_sha := Reference.sha256_bytes(valid_bytes)

	# 1. Valid registry bytes
	var res_ref_valid := Reference.validate_uid_registry_bytes(valid_bytes, valid_sha, reg_path, "Hub2012")
	var res_nat_valid := OVWorldDeliveryRuntime.validate_uid_registry_bytes(valid_bytes, valid_sha, reg_path, "Hub2012")
	_check(res_ref_valid == res_nat_valid and res_nat_valid["ok"] == true, "validate_uid_registry_bytes_valid_match")

	# 2. SHA-256 mismatch
	var res_ref_bad_sha := Reference.validate_uid_registry_bytes(valid_bytes, "0".repeat(64), reg_path, "Hub2012")
	var res_nat_bad_sha := OVWorldDeliveryRuntime.validate_uid_registry_bytes(valid_bytes, "0".repeat(64), reg_path, "Hub2012")
	_check(res_ref_bad_sha == res_nat_bad_sha and res_nat_bad_sha["ok"] == false, "validate_uid_registry_bytes_bad_sha_match")
	_check(res_nat_bad_sha["error"] == "registry bytes do not match the catalog SHA-256", "bad_sha_error_message")

	# 3. Invalid JSON shape (syntax error or non-dict)
	var bad_json_bytes := "not json".to_utf8_buffer()
	var bad_json_sha := Reference.sha256_bytes(bad_json_bytes)
	var res_ref_bad_json := Reference.validate_uid_registry_bytes(bad_json_bytes, bad_json_sha, reg_path, "Hub2012")
	var res_nat_bad_json := OVWorldDeliveryRuntime.validate_uid_registry_bytes(bad_json_bytes, bad_json_sha, reg_path, "Hub2012")
	_check(res_ref_bad_json == res_nat_bad_json and res_nat_bad_json["ok"] == false, "validate_uid_registry_bytes_bad_json_match")
	_check(res_nat_bad_json["error"] == "registry JSON shape is invalid", "bad_json_error_message")

	# 4. Dictionary with wrong size (!= 5)
	var small_doc := {"schema": "ov.resource-uid-registry/v1", "world_id": "Hub2012"}
	var small_bytes := JSON.stringify(small_doc).to_utf8_buffer()
	var small_sha := Reference.sha256_bytes(small_bytes)
	var res_ref_small := Reference.validate_uid_registry_bytes(small_bytes, small_sha, reg_path, "Hub2012")
	var res_nat_small := OVWorldDeliveryRuntime.validate_uid_registry_bytes(small_bytes, small_sha, reg_path, "Hub2012")
	_check(res_ref_small == res_nat_small and res_nat_small["ok"] == false, "validate_uid_registry_bytes_small_dict_match")
	_check(res_nat_small["error"] == "registry JSON shape is invalid", "small_dict_error_message")

	# 5. Schema or world_id mismatch
	var wrong_world_doc := valid_doc.duplicate(true)
	wrong_world_doc["world_id"] = "Volcano_Island"
	var wrong_world_bytes := JSON.stringify(wrong_world_doc).to_utf8_buffer()
	var wrong_world_sha := Reference.sha256_bytes(wrong_world_bytes)
	var res_ref_ww := Reference.validate_uid_registry_bytes(wrong_world_bytes, wrong_world_sha, reg_path, "Hub2012")
	var res_nat_ww := OVWorldDeliveryRuntime.validate_uid_registry_bytes(wrong_world_bytes, wrong_world_sha, reg_path, "Hub2012")
	_check(res_ref_ww == res_nat_ww and res_nat_ww["ok"] == false, "validate_uid_registry_bytes_wrong_world_match")
	_check(res_nat_ww["error"] == "registry schema or world identity is invalid", "wrong_world_error_message")

	# 6. Non-string entry_path
	var bad_entry_doc := valid_doc.duplicate(true)
	bad_entry_doc["entry_paths"] = [12345]
	var bad_entry_bytes := JSON.stringify(bad_entry_doc).to_utf8_buffer()
	var bad_entry_sha := Reference.sha256_bytes(bad_entry_bytes)
	var res_ref_be := Reference.validate_uid_registry_bytes(bad_entry_bytes, bad_entry_sha, reg_path, "Hub2012")
	var res_nat_be := OVWorldDeliveryRuntime.validate_uid_registry_bytes(bad_entry_bytes, bad_entry_sha, reg_path, "Hub2012")
	_check(res_ref_be == res_nat_be and res_nat_be["ok"] == false, "validate_uid_registry_bytes_bad_entry_type_match")
	_check(res_nat_be["error"] == "registry entry path list is invalid", "bad_entry_error_message")

	# 7. Closure omits pinned registry file
	var omit_reg_doc := valid_doc.duplicate(true)
	omit_reg_doc["entry_paths"] = [path_a, path_b]
	var omit_reg_bytes := JSON.stringify(omit_reg_doc).to_utf8_buffer()
	var omit_reg_sha := Reference.sha256_bytes(omit_reg_bytes)
	var res_ref_omit := Reference.validate_uid_registry_bytes(omit_reg_bytes, omit_reg_sha, reg_path, "Hub2012")
	var res_nat_omit := OVWorldDeliveryRuntime.validate_uid_registry_bytes(omit_reg_bytes, omit_reg_sha, reg_path, "Hub2012")
	_check(res_ref_omit == res_nat_omit and res_nat_omit["ok"] == false, "validate_uid_registry_bytes_omit_pinned_reg_match")
	_check(res_nat_omit["error"] == "registry closure omits its pinned registry file", "omit_pinned_reg_error_message")

	# 8. OVResourceUIDRegistry rejection (e.g. unsorted paths)
	var unsorted_doc := valid_doc.duplicate(true)
	unsorted_doc["entry_paths"] = [path_a, path_b, reg_path] # path_a > path_b if unsorted
	if path_a < path_b:
		unsorted_doc["entry_paths"] = [path_b, path_a, reg_path]
	var unsorted_bytes := JSON.stringify(unsorted_doc).to_utf8_buffer()
	var unsorted_sha := Reference.sha256_bytes(unsorted_bytes)
	var res_ref_unsorted := Reference.validate_uid_registry_bytes(unsorted_bytes, unsorted_sha, reg_path, "Hub2012")
	var res_nat_unsorted := OVWorldDeliveryRuntime.validate_uid_registry_bytes(unsorted_bytes, unsorted_sha, reg_path, "Hub2012")
	_check(res_ref_unsorted == res_nat_unsorted and res_nat_unsorted["ok"] == false, "validate_uid_registry_bytes_native_rejection_match")
	_check(res_nat_unsorted["error"].begins_with("native registry validation rejected the package ("), "native_rejection_error_message")

	# 9. Path traversal in entry_paths
	var traversal_path := "res://tests/../project.godot"
	var traversal_allowed := PackedStringArray([traversal_path, path_a, reg_path])
	traversal_allowed.sort()
	var traversal_doc := valid_doc.duplicate(true)
	traversal_doc["entry_paths"] = Array(traversal_allowed)
	var traversal_bytes := JSON.stringify(traversal_doc).to_utf8_buffer()
	var traversal_sha := Reference.sha256_bytes(traversal_bytes)
	var res_ref_trav := Reference.validate_uid_registry_bytes(traversal_bytes, traversal_sha, reg_path, "Hub2012")
	var res_nat_trav := OVWorldDeliveryRuntime.validate_uid_registry_bytes(traversal_bytes, traversal_sha, reg_path, "Hub2012")
	_check(res_ref_trav == res_nat_trav and res_nat_trav["ok"] == false, "validate_uid_registry_bytes_traversal_match")
	_check(res_nat_trav["error"].begins_with("native registry validation rejected the package ("), "traversal_error_message")

	# 10. Duplicate UIDs
	var dup_uid_id := ResourceUID.create_id()
	var dup_uid_text := ResourceUID.id_to_text(dup_uid_id)
	var dup_doc := valid_doc.duplicate(true)
	dup_doc["uids"] = [
		{"uid": dup_uid_text, "path": path_a},
		{"uid": dup_uid_text, "path": path_a}
	]
	var dup_bytes := JSON.stringify(dup_doc).to_utf8_buffer()
	var dup_sha := Reference.sha256_bytes(dup_bytes)
	var res_ref_dup := Reference.validate_uid_registry_bytes(dup_bytes, dup_sha, reg_path, "Hub2012")
	var res_nat_dup := OVWorldDeliveryRuntime.validate_uid_registry_bytes(dup_bytes, dup_sha, reg_path, "Hub2012")
	_check(res_ref_dup == res_nat_dup and res_nat_dup["ok"] == false, "validate_uid_registry_bytes_dup_uid_match")
	_check(res_nat_dup["error"].begins_with("native registry validation rejected the package ("), "dup_uid_error_message")
