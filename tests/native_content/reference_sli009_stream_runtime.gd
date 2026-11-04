extends RefCounted
"""Godot-only verified PCK, chunk cache, and local overlay authority."""

const TRANSPORT_MAGIC := "OVZ1"
const CHUNK_MAGIC := "OVCH"
const RECORD_MAGIC := "OVR1"
const CHUNK_VERSION := 1
const MAX_TRANSPORT_BYTES := 64 * 1024 * 1024
const MAX_RECORDS := 100000
const MAX_RECORD_BYTES := 8 * 1024 * 1024
const GRID_SIZE := 256.0

var world_id := ""
var base_hash := ""
var package_root := ""
var manifest: Dictionary = {}
var assets: Dictionary = {}
var areas: Dictionary = {}
var base_objects: Array[Dictionary] = []
var local_grants: Dictionary = {}
var chunk_cache: Dictionary = {}
var overlay_root := ""

func configure(world: String, pck_path: String, expected_base_hash: String, package_manifest: Dictionary, asset_catalog: Dictionary, permission_areas: Dictionary, immutable_objects: Array[Dictionary]) -> bool:
	world_id = world
	base_hash = expected_base_hash
	manifest = package_manifest
	assets = asset_catalog
	areas = permission_areas
	base_objects = immutable_objects.duplicate(true)
	package_root = pck_path.get_base_dir()
	if manifest.get("world_id") != world_id or manifest.get("base_hash") != base_hash or manifest.get("base_package_sha256") != base_hash:
		return false
	var bytes := FileAccess.get_file_as_bytes(pck_path)
	if bytes.is_empty() or _sha256(bytes) != base_hash:
		return false
	if not ProjectSettings.load_resource_pack(pck_path, true):
		return false
	return true

func grant_area(player_id: String, area_id: String) -> bool:
	if player_id.is_empty() or not areas.has(area_id):
		return false
	local_grants[_grant_key(player_id, area_id)] = true
	return true

func set_overlay_root(root: String) -> bool:
	if root.is_empty() or root.contains(".."):
		return false
	overlay_root = root.simplify_path()
	return true

func load_chunk(chunk_key: String, cache_root: String = "") -> Dictionary:
	if chunk_cache.has(chunk_key):
		return {"ok": true, "chunk_key": chunk_key, "records": chunk_cache[chunk_key].duplicate(true), "cached": true}
	var entry := _chunk_manifest(chunk_key)
	var file_info: Dictionary = manifest.get("chunk_files", {}).get(chunk_key, {})
	if entry.is_empty() or file_info.is_empty() or not _valid_chunk_entry(entry, chunk_key):
		return {"ok": false, "error": "unknown_chunk"}
	var rel := str(file_info.get("transport", ""))
	if not _safe_relative(rel):
		return {"ok": false, "error": "unsafe_chunk_path"}
	var source_path := package_root.path_join(rel)
	var cache_path := ""
	var transport := PackedByteArray()
	var from_disk_cache := false
	if cache_root != "":
		cache_path = cache_root.path_join(world_id).path_join(str(chunk_key).replace(":", "_") + ".ovz")
		transport = _read_no_symlinks(cache_path)
		if not transport.is_empty():
			var cached_result := _decode_chunk_transport(transport, entry, chunk_key)
			if cached_result.get("ok", false):
				from_disk_cache = true
			else:
				transport = PackedByteArray()
	if transport.is_empty():
		transport = _read_no_symlinks(source_path)
	if transport.is_empty():
		return {"ok": false, "error": "transport_missing_or_symlinked"}
	var result := _decode_chunk_transport(transport, entry, chunk_key)
	if not result.get("ok", false):
		return result
	if int(file_info.get("record_count", -1)) != result["records"].size():
		return {"ok": false, "error": "manifest_record_count_mismatch"}
	if cache_root != "":
		if not from_disk_cache and not _publish_verified_cache(cache_path, transport, entry):
			return {"ok": false, "error": "verified_cache_publish_failed"}
	var effective := _effective_chunk(chunk_key, result["records"])
	chunk_cache[chunk_key] = effective
	return {"ok": true, "chunk_key": chunk_key, "records": effective.duplicate(true), "cached": from_disk_cache, "header": result["header"]}

func unload_chunk(chunk_key: String) -> void:
	chunk_cache.erase(chunk_key)

func append_overlay(mutation: Dictionary, journal_root: String) -> bool:
	var existing := _read_overlay_journal(journal_root)
	if not existing.get("ok", false):
		return false
	var mutations: Array = existing["mutations"]
	for item in mutations:
		if item.get("mutation_id") == mutation.get("mutation_id"):
			return false
	mutations.append(mutation.duplicate(true))
	mutations.sort_custom(_mutation_order)
	if not _validate_sequence(mutations, str(mutation.get("mutation_id", ""))):
		return false
	var key := str(mutation.get("chunk_key", ""))
	var path := _journal_path(journal_root, key)
	if path.is_empty():
		return false
	var directory := path.get_base_dir()
	if DirAccess.make_dir_recursive_absolute(directory) != OK and not DirAccess.dir_exists_absolute(directory):
		return false
	var handle := FileAccess.open(path, FileAccess.READ_WRITE)
	if handle == null:
		handle = FileAccess.open(path, FileAccess.WRITE)
	if handle == null:
		return false
	handle.seek_end()
	handle.store_line(JSON.stringify(mutation, "", false, true))
	handle.flush()
	chunk_cache.erase(key)
	return true

func replay_overlay(journal_root: String) -> Dictionary:
	var result := _read_overlay_journal(journal_root)
	if not result.get("ok", false):
		return result
	if not _validate_sequence(result["mutations"], ""):
		return {"ok": false, "error": "overlay_authority_replay_rejected"}
	return result

func export_overlay(journal_root: String, destination: String) -> bool:
	var replay := replay_overlay(journal_root)
	if not replay.get("ok", false):
		return false
	var payload := JSON.stringify({"world_id": world_id, "base_hash": base_hash, "mutations": replay["mutations"]}, "", false, true).to_utf8_buffer()
	var envelope := _encode_transport(payload)
	var path := destination.simplify_path()
	if path.is_empty() or path.contains(".."):
		return false
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		return false
	file.store_buffer(envelope)
	file.flush()
	return FileAccess.get_open_error() == OK

func import_overlay(block: PackedByteArray, journal_root: String) -> bool:
	var decoded := _decode_transport(block)
	if not decoded.get("ok", false):
		return false
	var doc: Variant = JSON.parse_string(decoded["payload"].get_string_from_utf8())
	if not (doc is Dictionary) or doc.get("world_id") != world_id or doc.get("base_hash") != base_hash or not (doc.get("mutations") is Array):
		return false
	var current := replay_overlay(journal_root)
	if not current.get("ok", false):
		return false
	var combined: Array = current["mutations"].duplicate(true)
	var ids := {}
	for old in combined:
		ids[old["mutation_id"]] = true
	for raw in doc["mutations"]:
		if not (raw is Dictionary) or ids.has(raw.get("mutation_id")):
			return false
		ids[raw["mutation_id"]] = true
		combined.append(raw)
	combined.sort_custom(_mutation_order)
	if not _validate_sequence(combined, ""):
		return false
	# Validate the entire imported journal before publishing any append.
	for mutation in doc["mutations"]:
		var path := _journal_path(journal_root, str(mutation.get("chunk_key", "")))
		if path.is_empty() or DirAccess.make_dir_recursive_absolute(path.get_base_dir()) != OK and not DirAccess.dir_exists_absolute(path.get_base_dir()):
			return false
		var handle := FileAccess.open(path, FileAccess.READ_WRITE)
		if handle == null:
			handle = FileAccess.open(path, FileAccess.WRITE)
		if handle == null:
			return false
		handle.seek_end()
		handle.store_line(JSON.stringify(mutation, "", false, true))
		handle.flush()
	chunk_cache.clear()
	return true

func _decode_chunk_transport(transport: PackedByteArray, entry: Dictionary, expected_key: String) -> Dictionary:
	if transport.size() > MAX_TRANSPORT_BYTES or _sha256(transport) != entry.get("transport_sha256"):
		return {"ok": false, "error": "transport_hash_or_size_mismatch"}
	var decoded := _decode_transport(transport)
	if not decoded.get("ok", false):
		return decoded
	var binary: PackedByteArray = decoded["payload"]
	if binary.size() < 14 or binary.slice(0, 4).get_string_from_ascii() != CHUNK_MAGIC:
		return {"ok": false, "error": "bad_chunk_magic"}
	var version := _u16be(binary, 4)
	var header_size := _u32be(binary, 6)
	if version != CHUNK_VERSION or header_size > 65536 or 10 + header_size + 4 > binary.size():
		return {"ok": false, "error": "bad_chunk_header"}
	var header_variant: Variant = JSON.parse_string(binary.slice(10, 10 + header_size).get_string_from_utf8())
	if not (header_variant is Dictionary):
		return {"ok": false, "error": "invalid_chunk_header_json"}
	var header: Dictionary = header_variant
	if header.get("magic") != CHUNK_MAGIC or header.get("version") != CHUNK_VERSION:
		return {"ok": false, "error": "chunk_header_identity_mismatch"}
	var payload_length := _u32be(binary, 10 + header_size)
	var payload := binary.slice(14 + header_size)
	if payload_length > MAX_TRANSPORT_BYTES or payload_length != payload.size() or payload.size() != header.get("uncompressed_bytes") or _sha256(payload) != header.get("payload_sha256"):
		return {"ok": false, "error": "chunk_payload_integrity_failed"}
	for pair in [["world_id", world_id], ["base_hash", base_hash], ["chunk_key", expected_key], ["resource_hashes", entry.get("resource_hashes", {})], ["dependencies", entry.get("dependencies", [])], ["uncompressed_bytes", entry.get("uncompressed_bytes")], ["payload_sha256", entry.get("payload_sha256")]]:
		if header.get(pair[0]) != pair[1]:
			return {"ok": false, "error": "chunk_manifest_header_mismatch"}
	if payload.size() < 8 or payload.slice(0, 4).get_string_from_ascii() != RECORD_MAGIC:
		return {"ok": false, "error": "invalid_typed_record_payload"}
	var count := _u32be(payload, 4)
	if count > MAX_RECORDS:
		return {"ok": false, "error": "record_count_limit_exceeded"}
	var cursor := 8
	var records: Array[Dictionary] = []
	var seen := {}
	var previous := ""
	for _index in range(count):
		if cursor + 6 > payload.size():
			return {"ok": false, "error": "truncated_typed_record"}
		var record_type := _u16be(payload, cursor)
		var record_size := _u32be(payload, cursor + 2)
		cursor += 6
		if record_type != 1 or record_size > MAX_RECORD_BYTES or cursor + record_size > payload.size():
			return {"ok": false, "error": "unknown_or_truncated_typed_record"}
		var record_variant: Variant = JSON.parse_string(payload.slice(cursor, cursor + record_size).get_string_from_utf8())
		if not (record_variant is Dictionary):
			return {"ok": false, "error": "invalid_typed_record_json"}
		var record: Dictionary = record_variant
		var object_id := str(record.get("object_id", ""))
		if object_id.is_empty() or seen.has(object_id) or (not previous.is_empty() and object_id <= previous) or record.get("world_id") != world_id or record.get("chunk_key") != expected_key:
			return {"ok": false, "error": "invalid_or_unstable_chunk_membership"}
		seen[object_id] = true
		previous = object_id
		records.append(record)
		cursor += record_size
	if cursor != payload.size():
		return {"ok": false, "error": "typed_record_trailing_bytes"}
	return {"ok": true, "header": header, "records": records}

func _read_overlay_journal(journal_root: String) -> Dictionary:
	var directory_path := journal_root.path_join(world_id)
	if not DirAccess.dir_exists_absolute(directory_path):
		return {"ok": true, "mutations": []}
	var directory := DirAccess.open(directory_path)
	if directory == null:
		return {"ok": false, "error": "overlay_directory_open_failed"}
	var mutations: Array[Dictionary] = []
	var seen := {}
	directory.list_dir_begin()
	var filename := directory.get_next()
	while not filename.is_empty():
		if not directory.current_is_dir() and filename.ends_with(".jsonl"):
			var chunk_name := filename.trim_suffix(".jsonl")
			if chunk_name.contains("..") or chunk_name.contains("/") or chunk_name.contains("\\"):
				return {"ok": false, "error": "unsafe_overlay_journal_name"}
			var path := directory_path.path_join(filename)
			var bytes := _read_no_symlinks(path)
			if bytes.is_empty():
				return {"ok": false, "error": "overlay_journal_read_failed"}
			for line in bytes.get_string_from_utf8().split("\n", false):
				var value: Variant = JSON.parse_string(line)
				if not (value is Dictionary):
					return {"ok": false, "error": "corrupt_overlay_record"}
				var mutation: Dictionary = value
				var mid := str(mutation.get("mutation_id", ""))
				if str(mutation.get("chunk_key", "")).replace(":", "_") != chunk_name or mid.is_empty() or seen.has(mid):
					return {"ok": false, "error": "duplicate_or_misfiled_overlay_record"}
				if mutation.get("world_id") != world_id or mutation.get("base_hash") != base_hash:
					return {"ok": false, "error": "wrong_overlay_base"}
				seen[mid] = true
				mutations.append(mutation)
		filename = directory.get_next()
	directory.list_dir_end()
	mutations.sort_custom(_mutation_order)
	return {"ok": true, "mutations": mutations}

func _validate_sequence(mutations: Array, granted_mutation_id: String) -> bool:
	var state := {}
	var seen_objects := {}
	for raw in base_objects:
		var object_id := str(raw.get("object_id", ""))
		if object_id.is_empty() or seen_objects.has(object_id):
			return false
		state[object_id] = raw.duplicate(true)
		seen_objects[object_id] = true
	for mutation in mutations:
		if not _validate_and_apply(mutation, state, seen_objects, true):
			return false
	return true

func _validate_and_apply(mutation: Dictionary, state: Dictionary, seen_objects: Dictionary, require_grant: bool) -> bool:
	var required := ["world_id", "base_hash", "chunk_key", "mutation_id", "player_id", "permission_area_id", "asset_id", "transform", "action", "sequence"]
	for key in required:
		if not mutation.has(key):
			return false
	for key in ["world_id", "base_hash", "chunk_key", "mutation_id", "player_id", "permission_area_id", "asset_id"]:
		if not (mutation[key] is String) or mutation[key].is_empty():
			return false
	if not (mutation["action"] is String) or mutation["world_id"] != world_id or mutation["base_hash"] != base_hash or (typeof(mutation["sequence"]) != TYPE_INT and typeof(mutation["sequence"]) != TYPE_FLOAT) or not is_finite(float(mutation["sequence"])) or floor(float(mutation["sequence"])) != float(mutation["sequence"]) or mutation["sequence"] < 0 or mutation["action"] not in ["place", "remove"]:
		return false
	var asset_id := str(mutation["asset_id"])
	if not assets.has(asset_id):
		return false
	var transform: Variant = mutation["transform"]
	if not (transform is Dictionary) or transform.keys().size() != 3 or not transform.has("position") or not transform.has("rotation") or not transform.has("scale"):
		return false
	var position: Variant = transform["position"]
	var rotation: Variant = transform["rotation"]
	var scale: Variant = transform["scale"]
	if not _finite_vector(position, 3) or not _finite_vector(rotation, 4) or not _finite_vector(scale, 3):
		return false
	if scale.has(0.0) or not _normalized_axis_angle(rotation):
		return false
	var key := str(mutation["chunk_key"])
	if key != _godot_chunk_key(position):
		return false
	var grant_key := _grant_key(str(mutation["player_id"]), str(mutation["permission_area_id"]))
	if require_grant and not local_grants.get(grant_key, false):
		return false
	if mutation["action"] == "place":
		var object_id := str(mutation.get("object_id", mutation["mutation_id"]))
		if seen_objects.has(object_id) or not _within_permission_area(mutation):
			return false
		var placed: Dictionary = mutation.duplicate(true)
		placed["object_id"] = object_id
		placed["owner_player_id"] = mutation["player_id"]
		state[object_id] = placed
		seen_objects[object_id] = true
		return true
	var target_id := str(mutation.get("object_id", mutation.get("target_mutation_id", "")))
	if not state.has(target_id):
		return false
	var target: Dictionary = state[target_id]
	if target.get("world_id", world_id) != world_id or target.get("chunk_key") != key or target.get("asset_id") != asset_id or target.get("permission_area_id") != mutation["permission_area_id"] or target.get("transform") != transform:
		return false
	var owner := str(target.get("owner_player_id", ""))
	if not owner.is_empty() and owner != str(mutation["player_id"]):
		return false
	if not _within_permission_area(mutation):
		return false
	state.erase(target_id)
	return true

func _within_permission_area(mutation: Dictionary) -> bool:
	var area_id := str(mutation["permission_area_id"])
	if not areas.has(area_id):
		return false
	var area: Dictionary = areas[area_id]
	if area.get("coordinate_frame") != "godot" or area.get("status") != "verified":
		return false
	var center: Variant = area.get("center")
	var size: Variant = area.get("size")
	var area_rotation: Variant = area.get("rotation", [0.0, 0.0, 0.0, 0.0])
	if not _finite_vector(center, 3) or not _finite_vector(size, 3) or not _finite_vector(area_rotation, 4) or not _normalized_axis_angle(area_rotation):
		return false
	for dimension in size:
		if abs(float(dimension)) <= 0.0:
			return false
	var asset: Dictionary = assets[mutation["asset_id"]]
	var bounds: Dictionary = asset.get("bounds", {})
	if bounds.get("coordinate_frame") != "godot" or not _finite_vector(bounds.get("min"), 3) or not _finite_vector(bounds.get("max"), 3):
		return false
	for index in range(3):
		if float(bounds["min"][index]) > float(bounds["max"][index]):
			return false
	var transform: Dictionary = mutation["transform"]
	for x in [bounds["min"][0], bounds["max"][0]]:
		for y in [bounds["min"][1], bounds["max"][1]]:
			for z in [bounds["min"][2], bounds["max"][2]]:
				var local := Vector3(float(x) * transform["scale"][0], float(y) * transform["scale"][1], float(z) * transform["scale"][2])
				var world_point := Vector3(transform["position"][0], transform["position"][1], transform["position"][2]) + _rotate(local, transform["rotation"])
				var area_local := _rotate(world_point - Vector3(center[0], center[1], center[2]), [-area_rotation[0], -area_rotation[1], -area_rotation[2], area_rotation[3]])
				if abs(area_local.x) > abs(float(size[0])) / 2.0 or abs(area_local.y) > abs(float(size[1])) / 2.0 or abs(area_local.z) > abs(float(size[2])) / 2.0:
					return false
	return true

func _effective_chunk(key: String, records: Array[Dictionary]) -> Array[Dictionary]:
	var state := {}
	for record in records:
		state[record["object_id"]] = record.duplicate(true)
	var replay := replay_overlay(overlay_root)
	if replay.get("ok", false):
		for mutation in replay["mutations"]:
			if mutation.get("chunk_key") != key:
				continue
			var object_id := str(mutation.get("object_id", mutation.get("mutation_id", "")))
			if mutation["action"] == "place":
				var placed: Dictionary = mutation.duplicate(true)
				placed["object_id"] = object_id
				state[object_id] = placed
			else:
				state.erase(object_id)
	var result: Array[Dictionary] = []
	for object_id in state.keys():
		result.append(state[object_id])
	result.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return str(a["object_id"]) < str(b["object_id"]))
	return result

func _chunk_manifest(key: String) -> Dictionary:
	for entry in manifest.get("chunks", []):
		if entry is Dictionary and entry.get("chunk_key") == key:
			return entry
	return {}

func _valid_chunk_entry(entry: Dictionary, key: String) -> bool:
	var fields := ["world_id", "base_hash", "chunk_key", "resource_hashes", "uncompressed_bytes", "payload_sha256", "transport_sha256", "dependencies"]
	if entry.size() != fields.size():
		return false
	for field in fields:
		if not entry.has(field):
			return false
	if entry.get("world_id") != world_id or entry.get("base_hash") != base_hash or entry.get("chunk_key") != key:
		return false
	if not _is_integer_number(entry.get("uncompressed_bytes")) or int(entry["uncompressed_bytes"]) < 0 or int(entry["uncompressed_bytes"]) > MAX_TRANSPORT_BYTES:
		return false
	for field in ["payload_sha256", "transport_sha256"]:
		var digest := str(entry.get(field, ""))
		if digest.length() != 64 or digest.to_lower() != digest or not digest.is_valid_hex_number(false):
			return false
	var hashes: Variant = entry.get("resource_hashes")
	var dependencies: Variant = entry.get("dependencies")
	if not (hashes is Dictionary) or not (dependencies is Array):
		return false
	var sorted_dependencies: Array = dependencies.duplicate()
	sorted_dependencies.sort()
	if dependencies != sorted_dependencies or dependencies.size() != hashes.size():
		return false
	for dependency in dependencies:
		if not hashes.has(dependency):
			return false
		var resource_hash := str(hashes[dependency])
		if resource_hash.length() != 64 or resource_hash.to_lower() != resource_hash or not resource_hash.is_valid_hex_number(false):
			return false
	return true

func _journal_path(root: String, key: String) -> String:
	if key.split(":").size() != 2 or key.contains("..") or key.contains("/") or key.contains("\\"):
		return ""
	return root.path_join(world_id).path_join(key.replace(":", "_") + ".jsonl").simplify_path()

func _read_no_symlinks(path: String) -> PackedByteArray:
	var absolute := path.simplify_path()
	if _has_symlink_component(absolute):
		return PackedByteArray()
	if not FileAccess.file_exists(absolute):
		return PackedByteArray()
	var f := FileAccess.open(absolute, FileAccess.READ)
	if f == null or f.get_length() > MAX_TRANSPORT_BYTES:
		return PackedByteArray()
	return f.get_buffer(f.get_length())

func _publish_verified_cache(path: String, transport: PackedByteArray, entry: Dictionary) -> bool:
	var temporary := path + ".tmp"
	if _has_symlink_component(path) or _has_symlink_component(temporary) or _sha256(transport) != entry.get("transport_sha256") or not _decode_chunk_transport(transport, entry, entry.get("chunk_key", "")).get("ok", false):
		return false
	var directory := path.get_base_dir()
	if DirAccess.make_dir_recursive_absolute(directory) != OK and not DirAccess.dir_exists_absolute(directory):
		return false
	var file := FileAccess.open(temporary, FileAccess.WRITE)
	if file == null:
		return false
	file.store_buffer(transport)
	file.flush()
	file = null
	var existing := FileAccess.get_file_as_bytes(temporary)
	if _sha256(existing) != entry.get("transport_sha256"):
		DirAccess.remove_absolute(temporary)
		return false
	return DirAccess.rename_absolute(temporary, path) == OK

func _has_symlink_component(path: String) -> bool:
	var absolute := path.simplify_path()
	var components := absolute.trim_prefix("/").split("/", false)
	var walking := "/"
	var directory_access := DirAccess.open("/")
	if directory_access == null:
		return true
	for component in components:
		walking = walking.path_join(component)
		if directory_access.is_link(walking):
			return true
	return false

func _encode_transport(payload: PackedByteArray) -> PackedByteArray:
	var result := PackedByteArray([79, 86, 90, 49])
	for shift in [56, 48, 40, 32, 24, 16, 8, 0]:
		result.append((payload.size() >> shift) & 255)
	result.append_array(_hash_bytes(payload))
	result.append_array(payload.compress(FileAccess.COMPRESSION_ZSTD))
	return result

func _decode_transport(transport: PackedByteArray) -> Dictionary:
	if transport.size() < 44 or transport.size() > MAX_TRANSPORT_BYTES or transport.slice(0, 4).get_string_from_ascii() != TRANSPORT_MAGIC:
		return {"ok": false, "error": "bad_transport_magic_or_size"}
	var expected_size := _u64be(transport, 4)
	if expected_size > MAX_TRANSPORT_BYTES:
		return {"ok": false, "error": "decompressed_size_limit_exceeded"}
	var expected_hash := transport.slice(12, 44).hex_encode()
	var payload := transport.slice(44).decompress(expected_size, FileAccess.COMPRESSION_ZSTD)
	if payload.size() != expected_size or _sha256(payload) != expected_hash:
		return {"ok": false, "error": "transport_integrity_failed"}
	return {"ok": true, "payload": payload}

func _safe_relative(path: String) -> bool:
	return not path.is_empty() and not path.is_absolute_path() and not path.contains("..") and not path.contains("\\") and not path.begins_with("/")

func _finite_vector(value: Variant, count: int) -> bool:
	if not (value is Array) or value.size() != count:
		return false
	for v in value:
		if (typeof(v) != TYPE_INT and typeof(v) != TYPE_FLOAT) or not is_finite(float(v)):
			return false
	return true

func _is_integer_number(value: Variant) -> bool:
	return (typeof(value) == TYPE_INT or typeof(value) == TYPE_FLOAT) and is_finite(float(value)) and floor(float(value)) == float(value)

func _normalized_axis_angle(rotation: Array) -> bool:
	var axis := Vector3(float(rotation[0]), float(rotation[1]), float(rotation[2]))
	if axis.length_squared() < 1e-12:
		return abs(float(rotation[3])) < 1e-9
	return abs(axis.length() - 1.0) <= 1e-4

func _rotate(value: Vector3, rotation: Array) -> Vector3:
	var axis := Vector3(float(rotation[0]), float(rotation[1]), float(rotation[2]))
	if axis.length_squared() < 1e-12 or abs(float(rotation[3])) < 1e-9:
		return value
	return Basis(axis.normalized(), deg_to_rad(float(rotation[3]))) * value

func _godot_chunk_key(position: Array) -> String:
	return "%d:%d" % [floori(float(position[0]) / GRID_SIZE), floori(-float(position[2]) / GRID_SIZE)]

func _grant_key(player: String, area: String) -> String:
	return player + ":" + area

func _mutation_order(a: Dictionary, b: Dictionary) -> bool:
	if int(a.get("sequence", -1)) == int(b.get("sequence", -1)):
		return str(a.get("mutation_id", "")) < str(b.get("mutation_id", ""))
	return int(a.get("sequence", -1)) < int(b.get("sequence", -1))

static func _sha256(data: PackedByteArray) -> String:
	return _hash_bytes(data).hex_encode()

static func _hash_bytes(data: PackedByteArray) -> PackedByteArray:
	var context := HashingContext.new()
	context.start(HashingContext.HASH_SHA256)
	context.update(data)
	return context.finish()

static func _u16be(data: PackedByteArray, offset: int) -> int:
	return (int(data[offset]) << 8) | int(data[offset + 1])

static func _u32be(data: PackedByteArray, offset: int) -> int:
	return (int(data[offset]) << 24) | (int(data[offset + 1]) << 16) | (int(data[offset + 2]) << 8) | int(data[offset + 3])

static func _u64be(data: PackedByteArray, offset: int) -> int:
	var result: int = 0
	for index in range(8):
		result = (result << 8) | int(data[offset + index])
	return result
