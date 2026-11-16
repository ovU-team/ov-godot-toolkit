extends SceneTree

const REGISTRY_SCHEMA := "ov.resource-uid-registry/v1"
const REGISTRY_PATH := "res://generated/sli008/Volcano_Island/resource-uids.json"

var failures: Array[String] = []

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var extension_status: GDExtensionManager.LoadStatus = GDExtensionManager.load_extension("res://addons/ov_toolkit/ov_toolkit.gdextension")
	if extension_status != GDExtensionManager.LOAD_STATUS_OK and extension_status != GDExtensionManager.LOAD_STATUS_ALREADY_LOADED:
		_fail("could not load the native toolkit extension: " + error_string(extension_status))
		_finish()
		return
	if not ClassDB.class_exists("OVResourceUIDRegistry"):
		_fail("OVResourceUIDRegistry class is not registered")
		_finish()
		return
	_test_fail_closed_validation()
	_test_imported_source_without_file()
	_test_verified_world_package()
	_finish()

func _test_fail_closed_validation() -> void:
	var path_a := "res://tests/native_content/test_resource_registry.gd"
	var path_b := "res://project.godot"
	var allowed := PackedStringArray([path_b, path_a])
	var base := _document(allowed)
	_expect_ok(base, allowed, "empty UID map")

	var wrong_schema := base.duplicate(true)
	wrong_schema["schema"] = "ov.resource-uid-registry/v0"
	_expect_rejected(wrong_schema, allowed, "unknown schema")
	_expect_rejected(_document(PackedStringArray([path_a])), allowed, "closure mismatch")
	_expect_rejected(_document(PackedStringArray([path_a, path_b])), PackedStringArray([path_a, path_b]), "unsorted closure")
	var bad_product := base.duplicate(true)
	bad_product["products"] = [{"path": path_a, "sha256": "0".repeat(64)}]
	_expect_rejected(bad_product, allowed, "product hash mismatch")
	var outside_uid := _new_uid_mapping("res://outside/not-packaged.tres")
	var outside_doc := base.duplicate(true)
	outside_doc["uids"] = [outside_uid]
	_expect_rejected(outside_doc, allowed, "UID target outside closure")
	var noncanonical_uid := {"uid": "uid://NOT_CANONICAL", "path": path_a}
	var bad_uid_doc := base.duplicate(true)
	bad_uid_doc["uids"] = [noncanonical_uid]
	_expect_rejected(bad_uid_doc, allowed, "noncanonical UID")

	var fresh := _new_uid_mapping(path_a)
	var existing := _new_uid_mapping(path_a)
	var existing_id: int = ResourceUID.text_to_id(existing["uid"])
	var fresh_id: int = ResourceUID.text_to_id(fresh["uid"])
	if ResourceUID.has_id(existing_id):
		_fail("test UID unexpectedly exists before conflict test")
		return
	ResourceUID.add_id(existing_id, path_a)
	var conflict_mapping := existing.duplicate(true)
	conflict_mapping["path"] = path_b
	var candidates: Array[Dictionary] = [fresh, conflict_mapping]
	candidates.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return String(a["uid"]) < String(b["uid"]))
	var conflict_doc := _document(allowed)
	conflict_doc["uids"] = candidates
	_expect_rejected(conflict_doc, allowed, "preexisting UID conflict")
	_expect(not ResourceUID.has_id(fresh_id), "rejected registry partially registered an earlier UID")
	_expect(ResourceUID.get_id_path(existing_id) == path_a, "rejected registry changed the preexisting UID mapping")
	ResourceUID.remove_id(existing_id)
	print("RESOURCE_UID_NEGATIVES_OK cases=7")

## Protects: a package that ships an imported source's product and `.import` sidecar but not the source file validates,
## as an entry path and as a UID target, while a path with neither file nor sidecar is still refused.
## Truth: Godot loads an imported source through its `.import` remap without the source file (exported projects ship no
## sources); the files are created here, so presence is known by construction.
func _test_imported_source_without_file() -> void:
	var source := "res://tests/native_content/registry_imported_only.png"
	var absent := "res://tests/native_content/registry_absent.png"
	var sidecar := FileAccess.open(source + ".import", FileAccess.WRITE)
	if sidecar == null:
		_fail("could not write the test sidecar")
		return
	sidecar.store_string("[remap]\nimporter=\"texture\"\n")
	sidecar.close()
	if FileAccess.file_exists(source):
		_fail("the imported-only source must not exist as a file")
	var allowed := PackedStringArray(["res://project.godot", source])
	var doc := _document(allowed)
	doc["uids"] = [_new_uid_mapping(source)]
	_expect_ok(doc, allowed, "imported source present only as its sidecar")
	ResourceUID.remove_id(ResourceUID.text_to_id(String(doc["uids"][0]["uid"])))
	var missing := PackedStringArray(["res://project.godot", absent])
	_expect_rejected(_document(missing), missing, "path with neither file nor sidecar")
	DirAccess.remove_absolute(ProjectSettings.globalize_path(source + ".import"))

func _test_verified_world_package() -> void:
	var pck_path := OS.get_environment("OV_UID_REGISTRY_PCK").strip_edges()
	var expected_pck_sha := OS.get_environment("OV_UID_REGISTRY_PCK_SHA256").strip_edges()
	if pck_path.is_empty() and expected_pck_sha.is_empty():
		print("SKIP: set OV_UID_REGISTRY_PCK and OV_UID_REGISTRY_PCK_SHA256 to verify a converted world package")
		return
	if pck_path.is_empty() or expected_pck_sha.length() != 64:
		_fail("verified package PCK path and SHA-256 are required")
		return
	var pck_bytes: PackedByteArray = FileAccess.get_file_as_bytes(pck_path)
	if pck_bytes.is_empty() or _sha256(pck_bytes) != expected_pck_sha:
		_fail("world PCK bytes do not match the supplied immutable SHA-256")
		return
	if not ProjectSettings.load_resource_pack(pck_path, true):
		_fail("verified world PCK did not mount")
		return
	var raw_doc: Variant = JSON.parse_string(FileAccess.get_file_as_string(REGISTRY_PATH))
	if not raw_doc is Dictionary:
		_fail("mounted package UID registry is missing or malformed")
		return
	var registry: Dictionary = raw_doc
	if registry.get("schema") != REGISTRY_SCHEMA or registry.get("world_id") != "Volcano_Island":
		_fail("mounted UID registry does not identify the expected schema and world")
		return
	var raw_paths: Variant = registry.get("entry_paths")
	if not raw_paths is Array:
		_fail("mounted UID registry entry closure is malformed")
		return
	var allowed_paths := PackedStringArray()
	for value: Variant in raw_paths:
		if not value is String:
			_fail("mounted UID registry contains a non-string entry path")
			return
		allowed_paths.append(String(value))
	var result: Dictionary = _registry_call(registry, allowed_paths)
	_expect(bool(result.get("ok", false)), "native helper rejected authenticated mounted UID registry: " + str(result))
	if not bool(result.get("ok", false)):
		return
	var uid_rows: Array = registry["uids"]
	_expect(int(result.get("count", -1)) == uid_rows.size(), "native helper reported the wrong registered UID count")
	for row: Dictionary in uid_rows:
		var id: int = ResourceUID.text_to_id(String(row["uid"]))
		_expect(ResourceUID.has_id(id) and ResourceUID.get_id_path(id) == String(row["path"]), "native helper failed to register a packaged UID target")
	var loaded_uid_meshes := 0
	for product: Dictionary in registry["products"]:
		var product_path: String = String(product["path"])
		if not product_path.ends_with(".mesh"):
			continue
		var dependencies: PackedStringArray = ResourceLoader.get_dependencies(product_path)
		var has_uid_dependency := false
		for dependency: String in dependencies:
			if dependency.begins_with("uid://"):
				has_uid_dependency = true
				break
		if not has_uid_dependency:
			continue
		var mesh: Resource = ResourceLoader.load(product_path)
		_expect(mesh != null, "UID-dependent packaged mesh failed to load through the helper: " + product_path)
		loaded_uid_meshes += 1
		break
	_expect(loaded_uid_meshes > 0, "fixture package had no UID-dependent mesh to verify")
	print("RESOURCE_UID_PACKAGE_OK world=Volcano_Island registry=%d uids=%d uid_meshes=%d" % [registry["entry_paths"].size(), uid_rows.size(), loaded_uid_meshes])

func _document(paths: PackedStringArray) -> Dictionary:
	return {"schema": REGISTRY_SCHEMA, "world_id": "fixture", "entry_paths": Array(paths), "products": [], "uids": []}

func _new_uid_mapping(path: String) -> Dictionary:
	var uid_id: int = ResourceUID.create_id()
	return {"uid": ResourceUID.id_to_text(uid_id), "path": path}

func _expect_ok(document: Dictionary, allowed: PackedStringArray, label: String) -> void:
	var result: Dictionary = _registry_call(document, allowed)
	_expect(bool(result.get("ok", false)), label + " was rejected: " + str(result))

func _expect_rejected(document: Dictionary, allowed: PackedStringArray, label: String) -> void:
	var result: Dictionary = _registry_call(document, allowed)
	_expect(not bool(result.get("ok", false)), label + " was accepted")

func _registry_call(document: Dictionary, allowed: PackedStringArray) -> Dictionary:
	var raw_result: Variant = ClassDB.class_call_static("OVResourceUIDRegistry", "validate_and_register", document, allowed)
	return raw_result if raw_result is Dictionary else {}

func _sha256(bytes: PackedByteArray) -> String:
	var context := HashingContext.new()
	if context.start(HashingContext.HASH_SHA256) != OK or context.update(bytes) != OK:
		return ""
	return context.finish().hex_encode()

func _expect(condition: bool, message: String) -> void:
	if not condition:
		_fail(message)

func _fail(message: String) -> void:
	failures.append(message)

func _finish() -> void:
	if failures.is_empty():
		print("RESOURCE_UID_REGISTRY_OK")
		quit(0)
		return
	for failure: String in failures:
		push_error(failure)
	quit(1)
