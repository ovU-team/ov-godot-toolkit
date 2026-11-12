extends SceneTree
## Real-data check of the terrain runtime on converted Volcano_Island and HubDay (needs converted worlds; skipped by run_fixture because it has no fixture).
##
## Protects: 12 and 11 layers reach the runtime, empty squares are absent from the render mesh and the collision at the
## Volcano_Island cave_geyser interior, all 256x256 squares exist, and tile = 1 repeats the block.
## Truth: mission data (Volcano_Island ClientEditInteriorInstance cave_geyser at -148.14343 228.00281 and its emptySquares entry
## 105581; 24 and 22 emptySquares entries expanding to 26 and 28 squares), the Win 2015 TER reader (12 and 11 layers), and
## Mac 0.7.3 unpackEmptySquares 0x2274e0 / getHeight 0x227edb (no height in an empty square) / renderBlock 0x233210 (tile).
## Setup: `convert_world` each world into <project>/gen/sli007 (see converters/terrain/sli007_terrain_materials.py), then
##   godot --headless --path <project with the addon> --script res://tests/native_rendering/check_real_world_terrain.gd
## Layer textures are re-saved as ImageTexture .tres here so no editor import is needed. Prints REAL_WORLD_TERRAIN_OK.

var failures: Array[String] = []

func _initialize() -> void:
	_run.call_deferred()

func _expect(ok: bool, message: String) -> void:
	if not ok:
		failures.append(message)

func _load(world: String) -> Node:
	var base := "res://gen/sli007/%s/terrain" % world
	var dir := ""
	for entry: String in DirAccess.get_directories_at(base):
		dir = base.path_join(entry)
	var meta: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(dir.path_join("terrain3d-resource.json")))
	for row: Dictionary in meta["materials"]:
		var tex: Dictionary = row["texture"]
		var image := Image.load_from_file(ProjectSettings.globalize_path(dir.path_join(tex["resource_path"])))
		var resource_path := String(tex["resource_path"]).get_basename() + ".tres"
		ResourceSaver.save(ImageTexture.create_from_image(image), dir.path_join(resource_path))
		tex["resource_path"] = resource_path
	var patched := FileAccess.open(dir.path_join("patched.json"), FileAccess.WRITE)
	patched.store_string(JSON.stringify(meta))
	patched.close()
	var terrain: Node = ClassDB.instantiate("OVTerrainRuntime") as Node
	terrain.set("world_id", world)
	terrain.set("terrain_resource_path", dir.path_join("patched.json"))
	terrain.set("world_root_path", "res://gen/sli007/" + world)
	terrain.set("terrain3d_class_name", "Terrain3DUnavailableFixture")
	root.add_child(terrain)
	return terrain

func _run() -> void:
	# world, layers, empty squares, interior position that sits on an empty square, a ground position, ground height
	var cases := [
		["Volcano_Island", 12, 26, Vector2(-148.14343, 228.00281), Vector2(-28.943613, -155.88078), 1035.0],
		["HubDay", 11, 28, Vector2(-287.0, 209.0), Vector2(33.077095, 28.770063), 1026.0],
	]
	for item: Array in cases:
		var world: String = item[0]
		var terrain := _load(world)
		var report: Dictionary = terrain.get_load_report()
		_expect(report.get("status", "") == "loaded", world + " did not load: " + str(report))
		var surface: Dictionary = report.get("source_surface", {})
		var collision: Dictionary = report.get("collision_adapter", {})
		_expect(surface.get("layer_count", -1) == item[1], "%s layers %s, expected %d" % [world, str(surface.get("layer_count")), item[1]])
		_expect(collision.get("empty_squares", -1) == item[2], "%s empty squares %s, expected %d" % [world, str(collision.get("empty_squares")), item[2]])
		# 256 x 256 squares, two triangles each, minus the empty ones: the 256th row and column are present.
		var expected_triangles: int = 2 * (256 * 256 - int(item[2]))
		_expect(collision.get("triangle_count", -1) == expected_triangles and surface.get("triangle_count", -1) == expected_triangles, "%s triangles %s, expected %d" % [world, str(collision.get("triangle_count")), expected_triangles])
		var hole: Vector2 = item[3]
		_expect(is_nan(terrain.get_surface_height(Vector3(hole.x, 0.0, -hole.y))), world + ": the interior's square must have no floor")
		var ground: Vector2 = item[4]
		_expect(absf(terrain.get_surface_height(Vector3(ground.x, 0.0, -ground.y)) - float(item[5])) < 0.01, world + ": ground height at the spawn changed")
		var shape: ConcavePolygonShape3D = terrain.get_collision_adapter().get_child(0).shape as ConcavePolygonShape3D
		var faces := shape.get_faces()
		var in_hole := 0
		for i: int in range(0, faces.size(), 3):
			var centre := (faces[i] + faces[i + 1] + faces[i + 2]) / 3.0
			if int((centre.x + 1024.0) / 8.0) == int((hole.x + 1024.0) / 8.0) and int((-centre.z + 1024.0) / 8.0) == int((hole.y + 1024.0) / 8.0):
				in_hole += 1
		_expect(in_hole == 0, "%s: %d collision faces cover the interior's empty square" % [world, in_hole])
		# Last square (x from 1016 to 1024) and the repeated block beyond the edge (tile = 1).
		_expect(not is_nan(terrain.get_surface_height(Vector3(1020.0, 0.0, -10.0))), world + ": the 256th column has no floor")
		_expect(not is_nan(terrain.get_surface_height(Vector3(1500.0, 0.0, -10.0))), world + ": tile = 1 must repeat the block")
		var tiles := terrain.get_children().filter(func(node: Node) -> bool: return node.name.begins_with("SourceTerrainSurfaceTile")).size()
		_expect(tiles == 8, "%s: %d surface copies, expected 8" % [world, tiles])
		terrain.queue_free()
	if failures.is_empty():
		print("REAL_WORLD_TERRAIN_OK")
		quit(0)
		return
	for failure: String in failures:
		push_error(failure)
	quit(1)
