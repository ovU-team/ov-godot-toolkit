extends SceneTree

func _initialize() -> void:
	var args: PackedStringArray = OS.get_cmdline_user_args()
	if args.size() != 2:
		push_error("expected <base.pck> <world>")
		quit(2)
		return
	var pck_path: String = args[0]
	var world: String = args[1]
	if not ProjectSettings.load_resource_pack(pck_path, true):
		push_error("resource pack mount failed")
		quit(1)
		return
	var resource_path: String = "res://world_packages/%s/world.ir.json" % world
	var file: FileAccess = FileAccess.open(resource_path, FileAccess.READ)
	if file == null:
		push_error("mounted world IR missing")
		quit(1)
		return
	var parsed: Variant = JSON.parse_string(file.get_as_text())
	if not (parsed is Dictionary) or str((parsed as Dictionary).get("source", {}).get("name", "")) != "%s.builder.mis" % world:
		push_error("mounted world IR identity mismatch")
		quit(1)
		return
	print("SLI005_PCK_CONSUMER_OK world=%s records=%d" % [world, (parsed as Dictionary).get("records", []).size()])
	quit(0)
