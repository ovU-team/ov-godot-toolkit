extends SceneTree

const ContentNames := preload("res://tools/content_names.gd")

# World names are validated by the Python converters against the mission list
# (converters/worlds/world_poi_data.py); this only refuses names that are not plain
# identifiers so a name can never reach a path.
const WORLD_NAME_PATTERN := "^[A-Za-z0-9_]+$"

func _valid_world_name(name: String) -> bool:
	var pattern := RegEx.create_from_string(WORLD_NAME_PATTERN)
	return pattern.search(name) != null
const LIQUID_RUNTIME_PATHS: Array[String] = ["scripts/source_liquids/dts_uv_animation.gd", "scripts/source_liquids/water_block.gdshader", "scripts/source_liquids/water_block_depth_mask.gdshader"]
const UID_REGISTRY_SCHEMA := "ov.resource-uid-registry/v1"

func _initialize() -> void:
	call_deferred("_compile")

func _compile() -> void:
	var args: PackedStringArray = OS.get_cmdline_user_args()
	if (args.size() != 3 and args.size() != 4) or not _valid_world_name(args[0]):
		push_error("expected <world> <entry-list-json> <output-pck> [<staging-root>]")
		quit(2)
		return
	# Optional absolute staging root for canonical remap sidecars synthesized
	# by converters/packages/streaming.py (host .import files are never packaged).
	var staging_root := ""
	if args.size() == 4:
		staging_root = args[3].simplify_path().trim_suffix("/")
		if not staging_root.is_absolute_path() or staging_root.contains("..") or staging_root.length() < 2:
			push_error("staging root must be an absolute path")
			quit(2)
			return
	var entry_file := FileAccess.open(ProjectSettings.globalize_path(args[1]), FileAccess.READ)
	if entry_file == null:
		push_error("unable to read package entry list")
		quit(2)
		return
	var parsed: Variant = JSON.parse_string(entry_file.get_as_text())
	if not (parsed is Array):
		push_error("package entry list must be an array")
		quit(2)
		return
	var packer := PCKPacker.new()
	var start_error := packer.pck_start(ProjectSettings.globalize_path(args[2]), 32)
	if start_error != OK:
		push_error("PCKPacker.pck_start failed: %s" % error_string(start_error))
		quit(1)
		return
	var entries: Array = parsed
	entries.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return str(a.get("path", "")) < str(b.get("path", "")))
	var registry_result: Dictionary = _build_uid_registry(entries, args[0])
	if not bool(registry_result.get("ok", false)):
		push_error("UID registry generation failed: %s" % String(registry_result.get("error", "unknown")))
		quit(1)
		return
	var source_prefixes: Array[String] = ["res://.godot/imported/"]
	source_prefixes.append_array(ContentNames.source_prefixes("terrain"))
	source_prefixes.append_array(ContentNames.source_prefixes("world"))
	var registry_path := "generated/world/%s/resource-uids.json" % args[0]
	for raw_entry: Variant in entries:
		if raw_entry is Dictionary and String(Dictionary(raw_entry).get("path", "")) == registry_path:
			push_error("reserved UID registry path is already present in the package closure")
			quit(1)
			return
	var entry_paths: Array[String] = []
	for raw_entry: Variant in entries:
		entry_paths.append("res://" + String(Dictionary(raw_entry)["path"]))
	entry_paths.append("res://" + registry_path)
	entry_paths.sort()
	var registry_doc: Dictionary = registry_result["registry"]
	registry_doc["entry_paths"] = entry_paths
	var registry_json: String = JSON.stringify(registry_doc, "", true, true)
	var registry_bytes: PackedByteArray = registry_json.to_utf8_buffer()
	var digest_entries: Array[Dictionary] = []
	var previous_path := ""
	for raw_entry: Variant in entries:
		if not (raw_entry is Dictionary):
			push_error("invalid package entry")
			quit(1)
			return
		var entry: Dictionary = raw_entry
		var source: String = str(entry.get("source", ""))
		var logical_path: String = str(entry.get("path", ""))
		if logical_path.is_absolute_path() or logical_path.is_empty() or logical_path.contains("..") or logical_path.contains("\\") or logical_path == previous_path:
			push_error("package entry path failed validation")
			quit(1)
			return
		var source_allowed: bool = source.begins_with("res://") and LIQUID_RUNTIME_PATHS.has(source.trim_prefix("res://"))
		for prefix in source_prefixes:
			if source.begins_with(prefix):
				source_allowed = true
		if not staging_root.is_empty() and source.begins_with(staging_root + "/") and not source.contains(".."):
			source_allowed = true
		if not source_allowed:
			push_error("package source path failed validation: %s" % source)
			quit(1)
			return
		previous_path = logical_path
		var bytes := FileAccess.get_file_as_bytes(ProjectSettings.globalize_path(source))
		if bytes.is_empty() and FileAccess.get_open_error() != OK:
			push_error("unable to read package resource: %s" % source)
			quit(1)
			return
		var entry_hash := _sha256(bytes)
		if entry_hash.is_empty():
			push_error("Could not hash PCK entry: %s" % logical_path)
			quit(1)
			return
		digest_entries.append({"path": logical_path, "sha256": entry_hash})
		var world_prefix7 := "generated/terrain/%s/" % args[0]
		var world_prefix8 := "generated/world/%s/" % args[0]
		if not logical_path.begins_with(world_prefix7) and not logical_path.begins_with(world_prefix8) and not logical_path.begins_with(".godot/imported/") and not LIQUID_RUNTIME_PATHS.has(logical_path):
			push_error("package destination path failed validation: %s" % logical_path)
			quit(1)
			return
		var add_error := packer.add_file_from_buffer("res://" + logical_path, bytes)
		if add_error != OK:
			push_error("PCKPacker.add_file_from_buffer failed: %s" % error_string(add_error))
			quit(1)
			return
	var registry_add_error := packer.add_file_from_buffer("res://" + registry_path, registry_bytes)
	if registry_add_error != OK:
		push_error("PCKPacker.add_file_from_buffer failed for UID registry: %s" % error_string(registry_add_error))
		quit(1)
		return
	var registry_hash := _sha256(registry_bytes)
	if registry_hash.is_empty():
		push_error("Could not hash generated UID registry")
		quit(1)
		return
	digest_entries.append({"path": registry_path, "sha256": registry_hash})
	digest_entries.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return String(a["path"]) < String(b["path"]))
	var closure_hash := HashingContext.new()
	if closure_hash.start(HashingContext.HASH_SHA256) != OK:
		push_error("Could not initialize PCK entry digest")
		quit(1)
		return
	for digest_entry: Dictionary in digest_entries:
		var digest_line: PackedByteArray = String(digest_entry["path"]).to_utf8_buffer()
		digest_line.append(0)
		digest_line.append_array(String(digest_entry["sha256"]).to_ascii_buffer())
		digest_line.append(10)
		if closure_hash.update(digest_line) != OK:
			push_error("Could not update PCK entry digest")
			quit(1)
			return
	var closure_digest := closure_hash.finish().hex_encode()
	var flush_error := packer.flush(false)
	if flush_error != OK:
		push_error("PCKPacker.flush failed: %s" % error_string(flush_error))
		quit(1)
		return
	print("STREAM_PCK_OK world=%s files=%d uid_registry=%s path=%s" % [args[0], entries.size() + 1, registry_path, args[2]])
	print(ContentNames.receipt_prefix() + JSON.stringify({"schema": UID_REGISTRY_SCHEMA, "world_id": args[0], "registry_path": "res://" + registry_path, "registry_sha256": registry_hash, "entry_count": entries.size() + 1, "entry_sha256": closure_digest}))
	quit(0)

func _build_uid_registry(entries: Array, world: String) -> Dictionary:
	var entry_paths: Array[String] = []
	var entry_set: Dictionary = {}
	for raw_entry: Variant in entries:
		if not raw_entry is Dictionary:
			return {"ok": false, "error": "package_entry_invalid"}
		var logical_path := String(Dictionary(raw_entry).get("path", ""))
		if logical_path.is_empty() or logical_path.is_absolute_path() or logical_path.contains("..") or logical_path.contains("\\"):
			return {"ok": false, "error": "package_path_invalid"}
		var canonical_path := "res://" + logical_path
		entry_paths.append(canonical_path)
		entry_set[canonical_path] = true
	entry_paths.sort()
	var products: Array[Dictionary] = []
	var product_seen: Dictionary = {}
	var uids_by_id: Dictionary = {}
	for canonical_path: String in entry_paths:
		var is_imported_product := canonical_path.begins_with("res://.godot/imported/")
		var is_text_resource := canonical_path.ends_with(".tscn") or canonical_path.ends_with(".tres")
		if not is_imported_product and not is_text_resource:
			continue
		var dependencies: PackedStringArray = ResourceLoader.get_dependencies(canonical_path)
		var has_uid_dependency := false
		for raw_dependency: String in dependencies:
			if raw_dependency.begins_with("res://"):
				continue
			var fields: PackedStringArray = raw_dependency.split("::", true, 2)
			if fields.size() != 3:
				return {"ok": false, "error": "dependency_record_invalid:%s:%s" % [canonical_path, raw_dependency]}
			var uid_text := fields[0]
			var target_path := fields[2]
			if not uid_text.begins_with("uid://") or uid_text.length() <= 6:
				return {"ok": false, "error": "dependency_uid_invalid:%s" % uid_text}
			if not target_path.begins_with("res://") or not entry_set.has(target_path) or not FileAccess.file_exists(target_path):
				return {"ok": false, "error": "dependency_target_outside_package:%s" % target_path}
			var uid_id := ResourceUID.text_to_id(uid_text)
			if uid_id == ResourceUID.INVALID_ID or ResourceUID.id_to_text(uid_id) != uid_text:
				return {"ok": false, "error": "dependency_uid_noncanonical:%s" % uid_text}
			var existing: String = String(uids_by_id.get(uid_text, ""))
			if not existing.is_empty() and existing != target_path:
				return {"ok": false, "error": "dependency_uid_conflict:%s" % uid_text}
			uids_by_id[uid_text] = target_path
			has_uid_dependency = true
		if is_imported_product or has_uid_dependency:
			var product_bytes: PackedByteArray = FileAccess.get_file_as_bytes(canonical_path)
			if product_bytes.is_empty() and FileAccess.get_open_error() != OK:
				return {"ok": false, "error": "dependency_product_missing:%s" % canonical_path}
			var product_digest := _sha256(product_bytes)
			if product_digest.is_empty():
				return {"ok": false, "error": "dependency_product_hash_failed:%s" % canonical_path}
			product_seen[canonical_path] = product_digest
	for path: String in product_seen:
		products.append({"path": path, "sha256": String(product_seen[path])})
	products.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return String(a["path"]) < String(b["path"]))
	var uid_ids: Array = uids_by_id.keys()
	uid_ids.sort()
	var uid_records: Array[Dictionary] = []
	for uid_text: String in uid_ids:
		uid_records.append({"uid": uid_text, "path": String(uids_by_id[uid_text])})
	var registry: Dictionary = {
		"schema": UID_REGISTRY_SCHEMA,
		"world_id": world,
		"entry_paths": entry_paths,
		"products": products,
		"uids": uid_records,
	}
	return {"ok": true, "registry": registry}

func _sha256(bytes: PackedByteArray) -> String:
	var context := HashingContext.new()
	if context.start(HashingContext.HASH_SHA256) != OK:
		return ""
	# HashingContext.update rejects an empty buffer, but an empty file (a terrain's zero-byte
	# opaque suffix) is a valid entry whose digest is the SHA-256 of no bytes.
	if not bytes.is_empty() and context.update(bytes) != OK:
		return ""
	return context.finish().hex_encode()
