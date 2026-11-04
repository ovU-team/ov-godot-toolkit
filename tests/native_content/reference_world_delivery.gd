extends RefCounted
## Retained reference extracted from world_delivery.gd (source SHA-256: 2fdea8a28a04dcaeff0cb86d95f4a501f9ce586087f2eedbe11222de8cc30c84).
## Provides reference implementations for file_matches, verify_package_paths,
## remove_partial, sha256_bytes, and validate_uid_registry_bytes.

static func file_matches(path: String, package: Dictionary) -> bool:
	if not FileAccess.file_exists(path):
		return false
	var file: FileAccess = FileAccess.open(path, FileAccess.READ)
	if file == null:
		return false
	var matches: bool = file.get_length() == int(package.get("bytes", -1))
	file.close()
	return matches and FileAccess.get_sha256(path) == String(package.get("sha256", "")).to_lower()

static func verify_package_paths(packages: Array, paths: Array) -> bool:
	if paths.size() != packages.size():
		return false
	for index in paths.size():
		var package: Variant = packages[index]
		var path: Variant = paths[index]
		if not (package is Dictionary) or not (path is String):
			return false
		if not file_matches(path as String, package as Dictionary):
			return false
	return true

static func remove_partial(path: String) -> void:
	if FileAccess.file_exists(path):
		DirAccess.remove_absolute(ProjectSettings.globalize_path(path))

static func sha256_bytes(bytes: PackedByteArray) -> String:
	var context := HashingContext.new()
	if context.start(HashingContext.HASH_SHA256) != OK or (not bytes.is_empty() and context.update(bytes) != OK):
		return ""
	return context.finish().hex_encode()

static func validate_uid_registry_bytes(registry_bytes: PackedByteArray, expected_sha256: String, registry_path: String, canonical_world: String) -> Dictionary:
	if sha256_bytes(registry_bytes) != expected_sha256:
		return {"ok": false, "error": "registry bytes do not match the catalog SHA-256"}
	var parser := JSON.new()
	if parser.parse(registry_bytes.get_string_from_utf8()) != OK:
		return {"ok": false, "error": "registry JSON shape is invalid"}
	var parsed: Variant = parser.data
	if not (parsed is Dictionary) or (parsed as Dictionary).size() != 5:
		return {"ok": false, "error": "registry JSON shape is invalid"}
	var registry: Dictionary = parsed
	if (String(registry.get("schema", "")) != "ov.resource-uid-registry/v1"
			or String(registry.get("world_id", "")) != canonical_world
			or not (registry.get("entry_paths") is Array)
			or not (registry.get("products") is Array)
			or not (registry.get("uids") is Array)):
		return {"ok": false, "error": "registry schema or world identity is invalid"}
	var allowed_paths := PackedStringArray()
	for entry_path: Variant in registry.entry_paths:
		if not (entry_path is String):
			return {"ok": false, "error": "registry entry path list is invalid"}
		allowed_paths.append(entry_path as String)
	if not allowed_paths.has(registry_path):
		return {"ok": false, "error": "registry closure omits its pinned registry file"}
	if not ClassDB.class_exists("OVResourceUIDRegistry"):
		return {"ok": false, "error": "pinned native UID registry class is unavailable"}
	var validation: Variant = ClassDB.class_call_static("OVResourceUIDRegistry", "validate_and_register", registry, allowed_paths)
	if not (validation is Dictionary) or not bool(validation.get("ok", false)):
		var error_code: String = String(validation.get("error", "native validator returned an invalid response")) if validation is Dictionary else "native validator returned an invalid response"
		return {"ok": false, "error": "native registry validation rejected the package (%s)" % error_code}
	return {"ok": true, "error": ""}
