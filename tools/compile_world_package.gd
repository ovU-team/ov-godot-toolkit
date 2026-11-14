extends SceneTree

const ContentNames := preload("res://tools/content_names.gd")

# World names are validated by the Python converters against the mission list
# (converters/worlds/world_poi_data.py); this only refuses names that are not plain
# identifiers so a name can never reach a path.
const WORLD_NAME_PATTERN := "^[A-Za-z0-9_]+$"

func _valid_world_name(name: String) -> bool:
	var pattern := RegEx.create_from_string(WORLD_NAME_PATTERN)
	return pattern.search(name) != null

func _initialize() -> void:
	call_deferred("_compile")

func _compile() -> void:
	var args: PackedStringArray = OS.get_cmdline_user_args()
	if args.size() != 3 or not _valid_world_name(args[0]):
		push_error("expected <world> <entry-list-json> <output-pck>")
		quit(2)
		return
	var entry_path: String = ProjectSettings.globalize_path(args[1])
	var entry_file: FileAccess = FileAccess.open(entry_path, FileAccess.READ)
	if entry_file == null:
		push_error("unable to read package entry list")
		quit(2)
	var parsed: Variant = JSON.parse_string(entry_file.get_as_text())
	if not (parsed is Array):
		push_error("package entry list must be an array")
		quit(2)
	var packer: PCKPacker = PCKPacker.new()
	var start_error: Error = packer.pck_start(ProjectSettings.globalize_path(args[2]), 32)
	if start_error != OK:
		push_error("PCKPacker.pck_start failed: %s" % error_string(start_error))
		quit(1)
		return
	for raw_entry: Variant in parsed as Array:
		if not (raw_entry is Dictionary):
			push_error("invalid package entry")
			quit(1)
			return
		var entry: Dictionary = raw_entry as Dictionary
		var source_resource: String = str(entry.get("source", ""))
		var logical_path: String = str(entry.get("path", ""))
		var source_allowed := false
		for prefix: String in ContentNames.source_prefixes("packages"):
			if source_resource.begins_with(prefix):
				source_allowed = true
		if not source_allowed or logical_path.is_empty() or logical_path.begins_with("/") or logical_path.contains("..") or logical_path == "manifest.json" or logical_path == "world_manifest.json":
			push_error("package entry path failed validation")
			quit(1)
			return
		var bytes: PackedByteArray = FileAccess.get_file_as_bytes(ProjectSettings.globalize_path(source_resource))
		if bytes.is_empty() and FileAccess.get_open_error() != OK:
			push_error("unable to read package resource: %s" % source_resource)
			quit(1)
			return
		var add_error: Error = packer.add_file_from_buffer("res://world_packages/%s/%s" % [args[0], logical_path], bytes)
		if add_error != OK:
			push_error("PCKPacker.add_file_from_buffer failed: %s" % error_string(add_error))
			quit(1)
			return
	var flush_error: Error = packer.flush(false)
	if flush_error != OK:
		push_error("PCKPacker.flush failed: %s" % error_string(flush_error))
		quit(1)
		return
	print("WORLD_PCK_OK world=%s files=%d path=%s" % [args[0], (parsed as Array).size(), args[2]])
	quit(0)
