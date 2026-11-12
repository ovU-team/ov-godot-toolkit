extends SceneTree
var failures: Array[String] = []
func _initialize() -> void: call_deferred("_run")
func _run() -> void:
    if not ClassDB.class_exists("OVTerrainRuntime"):
        push_error("OVTerrainRuntime must be registered by the rendering integration")
        quit(1)
        return
    _test_unconfigured()
    await _test_synthetic_load()
    if failures.is_empty():
        print("NATIVE_TERRAIN_RUNTIME_OK unconfigured, synthetic_2x2_geometry")
        quit(0)
        return
    for failure: String in failures: push_error(failure)
    quit(1)
func _test_unconfigured() -> void:
    var terrain: Node = ClassDB.instantiate("OVTerrainRuntime") as Node
    _expect(terrain != null, "native class did not instantiate")
    if terrain == null: return
    _expect(terrain.has_method("get_surface_height") and terrain.has_method("load_now") and terrain.has_method("terrain3d_available"), "runtime methods missing")
    _expect(terrain.get("render_surface") == "source_mesh", "default render surface changed")
    _expect(terrain.get("terrain3d_class_name") == "Terrain3D", "Terrain3D class default changed")
    _expect(terrain.get("_source_samples") == null, "unloaded migration sampler should be null")
    _expect(terrain.get_load_report().is_empty(), "unloaded terrain should have empty report")
    _expect(is_nan(terrain.get_surface_height(Vector3.ZERO)), "unloaded sampler should return NAN")
    terrain.free()
func _test_synthetic_load() -> void:
    var root_path: String = OS.get_environment("OV_NATIVE_FIXTURE_ROOT")
    if root_path.is_empty() or not root_path.is_absolute_path():
        failures.append("run through tools/native/run_fixture.py with an isolated fixture directory")
        return
    var world_path := root_path.path_join("world")
    DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(world_path))
    var zero_bytes := PackedByteArray()
    zero_bytes.resize(512 * 512 * 4)
    for filename: String in ["height.rf", "control.rf"]:
        var raw := FileAccess.open(world_path.path_join(filename), FileAccess.WRITE)
        _expect(raw != null, "could not write synthetic " + filename)
        if raw != null:
            raw.store_buffer(zero_bytes)
            raw.close()
    var alpha_bytes := PackedByteArray()
    alpha_bytes.resize(2 * 2 * 8)
    var alpha_file := FileAccess.open(world_path.path_join("alpha.bin"), FileAccess.WRITE)
    _expect(alpha_file != null, "could not create synthetic alpha fixture")
    if alpha_file != null:
        alpha_file.store_buffer(alpha_bytes)
        alpha_file.close()
    var rows: Array[Dictionary] = []
    for index: int in range(8):
        var image := Image.create(2, 2, false, Image.FORMAT_RGBA8)
        image.fill(Color(0.2, 0.4, 0.6, 1.0))
        var image_path := root_path.path_join("layer_%d.tres" % index)
        var texture := ImageTexture.create_from_image(image)
        _expect(ResourceSaver.save(texture, image_path) == OK, "could not save synthetic Texture2D resource " + str(index))
        rows.append({"index": index, "name": "layer-%d" % index, "texture": {"resource_path": "layer_%d.tres" % index}})
    var metadata := {
        "height": {"path": "height.rf"},
        "control_map": {"path": "control.rf", "width": 512, "height": 512},
        "origin_adaptation": {"region_size": 256, "source_square_size": 2.0, "source_grid_origin": [-1.0, -1.0], "expected_regions": [[0, 0]]},
        "source_dimensions": [2, 2],
        "source_material_settings": {"terrain_layer_uv_scale": 0.03125},
        "materials": rows,
        "alpha_planes": {"path": "alpha.bin"},
        "source_height_range": [0.0, 0.0]
    }
    var metadata_path := root_path.path_join("terrain.json")
    var metadata_file := FileAccess.open(metadata_path, FileAccess.WRITE)
    _expect(metadata_file != null, "could not write synthetic terrain metadata")
    if metadata_file == null: return
    metadata_file.store_string(JSON.stringify(metadata))
    metadata_file.close()
    var terrain: Node = ClassDB.instantiate("OVTerrainRuntime") as Node
    terrain.set("world_id", "native-static-fixture")
    terrain.set("terrain_resource_path", metadata_path)
    terrain.set("world_root_path", world_path)
    terrain.set("terrain3d_class_name", "Terrain3DUnavailableFixture")
    var reports: Array[Dictionary] = []
    terrain.terrain_loaded.connect(func(report: Dictionary) -> void: reports.append(report))
    root.add_child(terrain)
    var report: Dictionary = terrain.get_load_report()
    _expect(report.get("status", "") == "loaded", "synthetic terrain did not load: " + str(report))
    _expect(reports.size() == 1 and reports[0] == report, "terrain_loaded signal did not carry the published report")
    _expect(terrain.get_collision_adapter() != null and terrain.get_source_surface() != null, "synthetic source mesh/collider nodes missing")
    _expect(terrain.get_surface_height(Vector3.ZERO) == 0.0, "synthetic source sampler did not return the expected floor")
    var retained_sampler: RefCounted = terrain.get("_source_samples") as RefCounted
    _expect(retained_sampler != null and retained_sampler.call("height_at", 0.0, 0.0) == 0.0, "migration sampler property must expose the prepared source heights")
    # A 2x2-sample block has 2x2 squares: the last square joins sample 1 to the wrapped sample 0 (original index & 0xff), so 8 triangles and 3x3 vertices.
    _expect(report.get("collision_adapter", {}).get("triangle_count", -1) == 8, "synthetic collision triangle count mismatch")
    _expect(report.get("source_surface", {}).get("vertex_count", -1) == 9, "synthetic mesh vertex count mismatch")
    _expect(report.get("source_surface", {}).get("alpha_planes", "") == "loaded", "synthetic alpha textures were not loaded")
    _expect(report.get("render_surface", "") == "source_mesh" and report.get("terrain3d", "") == "unavailable", "Terrain3D fallback report mismatch")
    terrain.queue_free()
    await process_frame
    _expect(retained_sampler != null and retained_sampler.call("height_at", 0.0, 0.0) == 0.0, "retained sampler must survive terrain node teardown")
    DirAccess.remove_absolute(ProjectSettings.globalize_path(metadata_path))
    DirAccess.remove_absolute(ProjectSettings.globalize_path(world_path.path_join("height.rf")))
    DirAccess.remove_absolute(ProjectSettings.globalize_path(world_path.path_join("control.rf")))
    DirAccess.remove_absolute(ProjectSettings.globalize_path(world_path.path_join("alpha.bin")))
    for index: int in range(8): DirAccess.remove_absolute(ProjectSettings.globalize_path(root_path.path_join("layer_%d.tres" % index)))
    DirAccess.remove_absolute(ProjectSettings.globalize_path(world_path))
    DirAccess.remove_absolute(ProjectSettings.globalize_path(root_path))

func _expect(ok: bool, message: String) -> void:
    if not ok: failures.append(message)
