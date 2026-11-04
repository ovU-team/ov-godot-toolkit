extends SceneTree

var failures: Array[String] = []
var native_fixture_root: String = ""

func _initialize() -> void:
    call_deferred("_run")

func _fixture_root() -> String:
    if not native_fixture_root.is_empty():
        return native_fixture_root
    var configured_root: String = OS.get_environment("OV_NATIVE_FIXTURE_ROOT").strip_edges()
    var base_root: String = OS.get_cache_dir().path_join("onv-native-content-fixtures")
    if not configured_root.is_empty():
        if not configured_root.is_absolute_path():
            failures.append("OV_NATIVE_FIXTURE_ROOT must be an absolute path")
            return ""
        base_root = configured_root
    if not base_root.is_absolute_path():
        failures.append("Godot user cache path must be absolute")
        return ""
    native_fixture_root = base_root.path_join("native-content-" + str(Time.get_ticks_usec()))
    var error: Error = DirAccess.make_dir_recursive_absolute(native_fixture_root)
    if error != OK and not DirAccess.dir_exists_absolute(native_fixture_root):
        failures.append("Could not create native content fixture root: " + native_fixture_root)
        native_fixture_root = ""
    return native_fixture_root

func _fixture_path(label: String) -> String:
    var root_path: String = _fixture_root()
    if root_path.is_empty():
        return ""
    return root_path.path_join(label + "-" + str(Time.get_ticks_usec()))

func _run() -> void:
    var reference_lifecycle = load("res://tests/native_content/reference_loading_lifecycle.gd")
    var reference_terrain = load("res://tests/native_content/reference_source_terrain_samples.gd")
    var reference_stream = load("res://tests/native_content/reference_sli009_stream_runtime.gd")
    if reference_lifecycle == null or reference_terrain == null or reference_stream == null:
        push_error("native content differential references failed to load")
        quit(1)
        return
    _check_class("OVLoadingLifecycle", "Node")
    _check_class("OVSourceTerrainSamples", "RefCounted")
    _check_class("OVStreamRuntime", "RefCounted")
    if failures.is_empty():
        _compare_lifecycle()
        _compare_terrain_samples()
        _compare_stream_overlay(reference_stream)
        _test_producer_permission_area()
        var package_mode := _package_fixture_root()
        if package_mode.is_empty():
            if OS.get_cmdline_user_args().has("--require-packages"):
                failures.append("package fixtures were required but not found; set OV_NATIVE_CONTENT_PACKAGE_ROOT")
            else:
                print("NATIVE_CONTENT_PACKAGE_FIXTURES_SKIPPED (set OV_NATIVE_CONTENT_PACKAGE_ROOT or pass --require-packages)")
        else:
            _compare_stream_packages(reference_stream, package_mode)
    if failures.is_empty():
        print("NATIVE_CONTENT_OK synthetic=readiness,terrain,overlay packages=" + ("skipped" if _package_fixture_root().is_empty() else "verified"))
        quit(0)
        return
    for failure: String in failures:
        push_error(failure)
    quit(1)

func _check_class(native_name: String, expected_parent: String) -> void:
    if not ClassDB.class_exists(native_name):
        failures.append("missing native class: " + native_name)
    elif not ClassDB.is_parent_class(native_name, expected_parent):
        failures.append(native_name + " must inherit " + expected_parent)

func _compare_lifecycle() -> void:
    var reference: Node = load("res://tests/native_content/reference_loading_lifecycle.gd").new()
    var native: Node = ClassDB.instantiate("OVLoadingLifecycle") as Node
    root.add_child(reference)
    root.add_child(native)
    var ref_preparations: Array[int] = []
    var native_preparations: Array[int] = []
    reference.preparation_requested.connect(func(token: int, _world: Dictionary, _destination: Dictionary) -> void: ref_preparations.append(token))
    native.preparation_requested.connect(func(token: int, _world: Dictionary, _destination: Dictionary) -> void: native_preparations.append(token))

    var ref_token: int = reference.begin_startup()
    var native_token: int = native.begin_startup()
    _expect(reference.snapshot() == native.snapshot(), "startup initial snapshot diverged")
    for gate: String in ["resources", "settings", "menu"]:
        _expect(reference.report(ref_token, gate, true) == native.report(native_token, gate, true), "startup gate result diverged: " + gate)
        _expect(reference.snapshot() == native.snapshot(), "startup gate snapshot diverged: " + gate)

    var target := {"world_id": "fixture-world"}
    ref_token = reference.begin_destination(target)
    native_token = native.begin_destination(target)
    _expect(reference.snapshot() == native.snapshot(), "destination acquisition snapshot diverged")
    _expect(reference.cancel() == null, "reference cancel contract changed")
    native.cancel()
    _expect(reference.snapshot() == native.snapshot(), "cancellation state diverged")
    _expect(not reference.report(ref_token, "terrain", true), "reference accepted stale cancelled report")
    _expect(not native.report(native_token, "terrain", true), "native accepted stale cancelled report")
    ref_token = reference.retry()
    native_token = native.retry()
    _expect(reference.snapshot() == native.snapshot(), "retry snapshot diverged")
    _expect(reference.delivery_progress(ref_token, {"stage": "verify", "bytes": 8}) == native.delivery_progress(native_token, {"stage": "verify", "bytes": 8}), "delivery progress result diverged")
    _expect(reference.resources_mounted(ref_token, {"package": "verified"}) == native.resources_mounted(native_token, {"package": "verified"}), "mount transition diverged")
    _expect(reference.snapshot() == native.snapshot(), "prepare snapshot diverged")
    for gate: String in ["terrain", "collision", "spawn", "settings"]:
        _expect(reference.report(ref_token, gate, true) == native.report(native_token, gate, true), "prepare gate result diverged: " + gate)
        _expect(reference.snapshot() == native.snapshot(), "prepare gate snapshot diverged: " + gate)
    _expect(reference.report(ref_token, "frame", true) == native.report(native_token, "frame", true), "first frame result diverged")
    _expect(reference.snapshot() == native.snapshot(), "ready snapshot diverged")
    _expect(ref_preparations == native_preparations, "preparation signal tokens diverged")

    var ref_reentrant: Node = load("res://tests/native_content/reference_loading_lifecycle.gd").new()
    var native_reentrant: Node = ClassDB.instantiate("OVLoadingLifecycle") as Node
    root.add_child(ref_reentrant)
    root.add_child(native_reentrant)
    var ref_prepared: Array[int] = []
    var native_prepared: Array[int] = []
    ref_reentrant.preparation_requested.connect(func(token: int, _world: Dictionary, _destination: Dictionary) -> void: ref_prepared.append(token))
    native_reentrant.preparation_requested.connect(func(token: int, _world: Dictionary, _destination: Dictionary) -> void: native_prepared.append(token))
    var ref_reentrant_token: int = ref_reentrant.begin_destination(target)
    var native_reentrant_token: int = native_reentrant.begin_destination(target)
    ref_reentrant.changed.connect(func(snapshot: Dictionary) -> void:
        if snapshot.stage == "prepare": ref_reentrant.cancel()
    )
    native_reentrant.changed.connect(func(snapshot: Dictionary) -> void:
        if snapshot.stage == "prepare": native_reentrant.cancel()
    )
    _expect(ref_reentrant.resources_mounted(ref_reentrant_token, {}) == native_reentrant.resources_mounted(native_reentrant_token, {}), "reentrant mount return value diverged")
    _expect(ref_reentrant.snapshot() == native_reentrant.snapshot(), "reentrant cancellation state diverged")
    _expect(ref_prepared.is_empty() and native_prepared.is_empty(), "preparation escaped after reentrant cancellation")

func _compare_terrain_samples() -> void:
    var heights := PackedFloat32Array([0.0, 4.0, 8.0, 16.0, 20.0, 24.0, 32.0, 36.0, 40.0])
    var dimensions := Vector2i(3, 3)
    var origin := Vector2(-1.0, -1.0)
    var spacing := 2.0
    var reference = load("res://tests/native_content/reference_source_terrain_samples.gd").new(heights, dimensions, origin, spacing)
    var native: Object = ClassDB.instantiate("OVSourceTerrainSamples")
    _expect(native.bind(heights, dimensions, origin, spacing), "native terrain frame rejected valid input")
    for point: Vector2 in [Vector2(-1.0, 1.0), Vector2(0.0, 0.0), Vector2(1.0, -1.0), Vector2(2.0, 0.0), Vector2(NAN, 0.0)]:
        var expected: float = reference.height_at(point.x, point.y)
        var actual: float = native.height_at(point.x, point.y)
        _expect((is_nan(expected) and is_nan(actual)) or is_equal_approx(expected, actual), "height sample mismatch at " + str(point))
        _expect(reference.missing_floor_error(point.x, point.y) == native.missing_floor_error(point.x, point.y), "missing-floor classification mismatch at " + str(point))
    _expect(not native.bind(heights, dimensions, origin, 0.0), "native terrain frame accepted invalid spacing")

    var flags := PackedByteArray([2, 0, 0, 0])
    reference.flags = flags
    var flagged_native: Object = ClassDB.instantiate("OVSourceTerrainSamples")
    _expect(flagged_native.bind(heights, dimensions, origin, spacing, flags), "native terrain frame rejected valid square flags")
    _expect(is_nan(reference.height_at(-1.0, 1.0)) and is_nan(flagged_native.height_at(-1.0, 1.0)), "empty square did not remain floorless")
    var expected_neighbor: float = reference.height_at(1.0, 1.0)
    var actual_neighbor: float = flagged_native.height_at(1.0, 1.0)
    _expect((is_nan(expected_neighbor) and is_nan(actual_neighbor)) or is_equal_approx(expected_neighbor, actual_neighbor), "explicit split flags changed neighboring samples")

func _compare_stream_overlay(reference_script: Script) -> void:
    var reference: Object = reference_script.new()
    var native: Object = ClassDB.instantiate("OVStreamRuntime")
    for method: String in ["configure", "grant_area", "set_overlay_root", "load_chunk", "unload_chunk", "append_overlay", "replay_overlay", "export_overlay", "import_overlay"]:
        _expect(reference.has_method(method) and native.has_method(method), "stream runtime API missing method: " + method)
    var world := "native-content-fixture"
    var digest := "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    var bounds := {"coordinate_frame": "godot", "min": [-0.5, -0.5, -0.5], "max": [0.5, 0.5, 0.5]}
    var areas := {"fixture-area": {"coordinate_frame": "godot", "status": "verified", "center": [1.0, 0.0, -1.0], "size": [20.0, 20.0, 20.0], "rotation": [0.0, 0.0, 0.0, 0.0]}}
    var assets := {"fixture-asset": {"bounds": bounds}}
    var empty_objects: Array[Dictionary] = []
    for runtime: Object in [reference, native]:
        runtime.world_id = world
        runtime.base_hash = digest
        runtime.package_root = _fixture_root()
        runtime.manifest = {}
        runtime.assets = assets.duplicate(true)
        runtime.areas = areas.duplicate(true)
        runtime.base_objects = empty_objects
    _expect(reference.grant_area("fixture-player", "fixture-area") == native.grant_area("fixture-player", "fixture-area"), "overlay grant result diverged")
    var temp_root: String = _fixture_path("stream")
    var reference_root := temp_root.path_join("reference")
    var native_root := temp_root.path_join("native")
    var transform := {"position": [1.0, 0.0, -1.0], "rotation": [0.0, 0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]}
    var place := {"world_id": world, "base_hash": digest, "chunk_key": "0:0", "mutation_id": "fixture-place", "player_id": "fixture-player", "permission_area_id": "fixture-area", "asset_id": "fixture-asset", "transform": transform, "action": "place", "sequence": 1, "object_id": "fixture-place"}
    _expect(reference.append_overlay(place, reference_root) == native.append_overlay(place, native_root), "authorized overlay placement result diverged")
    var invalid := place.duplicate(true)
    invalid.mutation_id = "fixture-forged"
    invalid.sequence = 2
    invalid.permission_area_id = "unknown-area"
    _expect(reference.append_overlay(invalid, reference_root) == native.append_overlay(invalid, native_root), "unauthorized overlay rejection diverged")
    var remove := place.duplicate(true)
    remove.mutation_id = "fixture-remove"
    remove.action = "remove"
    remove.sequence = 2
    _expect(reference.append_overlay(remove, reference_root) == native.append_overlay(remove, native_root), "target-checked removal result diverged")
    var expected_replay: Dictionary = reference.replay_overlay(reference_root)
    var actual_replay: Dictionary = native.replay_overlay(native_root)
    _expect(expected_replay == actual_replay and expected_replay.get("ok", false), "overlay replay result diverged")
    var reference_export := temp_root.path_join("reference.ovz")
    var native_export := temp_root.path_join("native.ovz")
    _expect(reference.export_overlay(reference_root, reference_export) == native.export_overlay(native_root, native_export), "overlay export result diverged")
    var imported_reference_root := temp_root.path_join("imported-reference")
    var imported_native_root := temp_root.path_join("imported-native")
    var reference_block := FileAccess.get_file_as_bytes(reference_export)
    var native_block := FileAccess.get_file_as_bytes(native_export)
    _expect(reference.import_overlay(native_block, imported_reference_root) == native.import_overlay(reference_block, imported_native_root), "cross-runtime overlay import result diverged")
    _expect(reference.replay_overlay(imported_reference_root) == native.replay_overlay(imported_native_root), "imported overlay journal diverged")

func _test_producer_permission_area() -> void:
    var runtime: Object = ClassDB.instantiate("OVStreamRuntime")
    var digest := "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    runtime.world_id = "producer-area-fixture"
    runtime.base_hash = digest

    # This pair is copied from the prepared Hub2012 world catalog generated by
    # converters/packages/catalog.py (dendrite_event + elevator.dif). Keep the
    # producer field names and geometry so this exercises the actual adapter
    # contract alongside the synthetic rotated-box edge cases below.
    var prepared_area_id := "dendrite_event"
    var prepared_asset_id := "~/data/live_assets/interiors/housing/hub/apartments/elevator.dif"
    var prepared_area := {
        "area_id": prepared_area_id,
        "coordinate_space": "godot_world",
        "status": "verified_source_transform",
        "source_object_id": "4f1fd54d6748eb0ed7c7",
        "source_transform": {"position": [268.64734, 505.2478, 2067.375], "rotation": [1, 0, 0, 0], "scale": [80.0, 80.0, 148.31548], "valid": true},
        "transform": {"position": [268.64734, 2067.375, -505.2478], "rotation": [1.0, 0.0, -0.0, 0.0], "scale": [80.0, 148.31548, 80.0]},
        "bounds": {"space": "godot_world", "kind": "aabb_envelope_of_oriented_box", "godot_min": [188.64734, 1919.05952, -585.2478], "godot_max": [348.64734, 2215.69048, -425.2478]},
        "oriented_box": {"space": "godot_world", "center": [268.64734, 2067.375, -505.2478], "basis_rows": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], "basis_columns": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], "quaternion_xyzw": [0.0, 0.0, 0.0, 1.0], "half_extents": [80.0, 148.31548, 80.0], "containment": {"source_rule": "objInArea 0x82684c0: -scale_i <= torque_local_i < scale_i, object origin only", "godot_local": "local = basis^T * (point - center)", "godot_local_intervals": [["closed", -80.0, 80.0, "open"], ["closed", -148.31548, 148.31548, "open"], ["open", -80.0, 80.0, "closed"]]}}
    }
    var prepared_asset := {"source_sha256": "ac9958e3d8f80471d8707dae0f7f5e4ea827e592d14da2c0893fe580cdcea888", "bounds": {"space": "asset_local", "godot_min": [-1.015625, -9.059906005859375e-06, -0.09999687224626541], "godot_max": [1.0155937671661377, 2.6999874114990234, 0.10000000149011612]}}
    runtime.areas = {prepared_area_id: prepared_area}
    runtime.assets = {prepared_asset_id: prepared_asset}
    runtime.base_objects = []
    _expect(runtime.grant_area("fixture-player", prepared_area_id), "prepared producer area grant rejected")
    var prepared_mutation := {"world_id": runtime.world_id, "base_hash": digest, "chunk_key": "1:1", "mutation_id": "prepared-producer-record", "player_id": "fixture-player", "permission_area_id": prepared_area_id, "asset_id": prepared_asset_id, "transform": {"position": prepared_area.oriented_box.center, "rotation": [0.0, 0.0, 1.0, 0.0], "scale": [1.0, 1.0, 1.0]}, "action": "place", "sequence": 1, "object_id": "placed-prepared-asset"}
    _expect(runtime.append_overlay(prepared_mutation, _fixture_path("prepared-producer")), "prepared Hub2012 producer records were rejected")

    var area_id := "rotated-home-area"
    var half := [2.0, 1.0, 1.0]
    var root_half := sqrt(0.5)
    var basis_rows := [[root_half, -root_half, 0.0], [root_half, root_half, 0.0], [0.0, 0.0, 1.0]]
    var basis_columns := [[root_half, root_half, 0.0], [-root_half, root_half, 0.0], [0.0, 0.0, 1.0]]
    var area := {
        "area_id": area_id,
        "coordinate_space": "godot_world",
        "status": "verified_source_transform",
        "source_object_id": "synthetic-source-area",
        "source_transform": {"position": [0.0, 0.0, 0.0], "rotation": [1.0, 0.0, 0.0, 0.0], "scale": half, "valid": true},
        "bounds": {"space": "godot_world", "kind": "aabb_envelope_of_oriented_box", "godot_min": [-3.0 * root_half, -3.0 * root_half, -1.0], "godot_max": [3.0 * root_half, 3.0 * root_half, 1.0]},
        "oriented_box": {"space": "godot_world", "center": [0.0, 0.0, 0.0], "basis_rows": basis_rows, "basis_columns": basis_columns, "quaternion_xyzw": [0.0, 0.0, sin(PI / 8.0), cos(PI / 8.0)], "half_extents": half, "containment": {"source_rule": "objInArea 0x82684c0: -scale_i <= torque_local_i < scale_i, object origin only", "godot_local": "local = basis^T * (point - center)", "godot_local_intervals": [["closed", -2.0, 2.0, "open"], ["closed", -1.0, 1.0, "open"], ["open", -1.0, 1.0, "closed"]]}}
    }
    var asset_id := "producer-asset"
    var asset := {"source_sha256": "a".repeat(64), "bounds": {"space": "asset_local", "godot_min": [-0.25, -0.25, -0.25], "godot_max": [0.25, 0.25, 0.25]}}
    var transform := {"position": [0.0, 0.0, 0.0], "rotation": [0.0, 0.0, 1.0, PI / 2.0], "scale": [1.0, 1.0, 1.0]}
    var mutation := {"world_id": runtime.world_id, "base_hash": digest, "chunk_key": "0:0", "mutation_id": "producer-radian-rotation", "player_id": "fixture-player", "permission_area_id": area_id, "asset_id": asset_id, "transform": transform, "action": "place", "sequence": 1, "object_id": "placed-producer-asset"}
    runtime.areas = {area_id: area}
    runtime.assets = {asset_id: asset}
    runtime.base_objects = []
    _expect(runtime.grant_area("fixture-player", area_id), "producer area grant rejected")
    _expect(runtime.append_overlay(mutation, _fixture_path("producer-area")), "producer OBB and radians rotation rejected valid full-extent placement")

    # A 90-degree source OBB has a nonsymmetric row-major basis. It must be
    # accepted when its rows, columns and quaternion agree.
    var right_angle_area: Dictionary = area.duplicate(true)
    right_angle_area.oriented_box.basis_rows = [[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
    right_angle_area.oriented_box.basis_columns = [[0.0, 1.0, 0.0], [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]]
    right_angle_area.oriented_box.quaternion_xyzw = [0.0, 0.0, root_half, root_half]
    right_angle_area.bounds.godot_min = [-1.0, -2.0, -1.0]
    right_angle_area.bounds.godot_max = [1.0, 2.0, 1.0]
    runtime.areas = {area_id: right_angle_area}
    var right_angle_probe: Dictionary = mutation.duplicate(true)
    right_angle_probe.mutation_id = "producer-area-90-degree-basis"
    right_angle_probe.sequence = 7
    _expect(runtime.append_overlay(right_angle_probe, _fixture_path("producer-area-90")), "valid 90-degree producer OBB basis was rejected")

    var fractional_area: Dictionary = right_angle_area.duplicate(true)
    fractional_area.oriented_box.center = [10000.1, 0.0, 0.0]
    fractional_area.bounds.godot_min = [9999.1, -2.0, -1.0]
    fractional_area.bounds.godot_max = [10001.1, 2.0, 1.0]
    runtime.areas = {area_id: fractional_area}
    var fractional_probe: Dictionary = mutation.duplicate(true)
    fractional_probe.mutation_id = "producer-fractional-world-center"
    fractional_probe.sequence = 10
    fractional_probe.chunk_key = "39:0"
    fractional_probe.transform.position = [10000.1, 0.0, 0.0]
    _expect(runtime.append_overlay(fractional_probe, _fixture_path("producer-fractional-center")), "valid producer bounds were compared against a rounded single-precision center")

    # The source-authored asset is long on local X. A pi/2 radian rotation is
    # required to fit its full corners inside this narrow-X producer OBB.
    var axis_aligned_area: Dictionary = area.duplicate(true)
    axis_aligned_area.oriented_box.basis_rows = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    axis_aligned_area.oriented_box.basis_columns = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    axis_aligned_area.oriented_box.quaternion_xyzw = [0.0, 0.0, 0.0, 1.0]
    axis_aligned_area.oriented_box.half_extents = [0.5, 1.5, 1.0]
    axis_aligned_area.oriented_box.containment.godot_local_intervals = [["closed", -0.5, 0.5, "open"], ["closed", -1.5, 1.5, "open"], ["open", -1.0, 1.0, "closed"]]
    axis_aligned_area.bounds.godot_min = [-0.5, -1.5, -1.0]
    axis_aligned_area.bounds.godot_max = [0.5, 1.5, 1.0]
    runtime.areas = {area_id: axis_aligned_area}
    runtime.assets[asset_id].bounds.godot_min = [-1.0, -0.2, -0.2]
    runtime.assets[asset_id].bounds.godot_max = [1.0, 0.2, 0.2]
    var radians_probe: Dictionary = mutation.duplicate(true)
    radians_probe.mutation_id = "producer-object-radians"
    radians_probe.sequence = 2
    _expect(runtime.append_overlay(radians_probe, _fixture_path("producer-radians")), "producer radians rotation did not rotate complete source asset bounds")
    radians_probe.mutation_id = "producer-object-degrees-regression"
    radians_probe.sequence = 3
    radians_probe.transform.rotation = [0.0, 0.0, 1.0, 90.0]
    _expect(not runtime.append_overlay(radians_probe, _fixture_path("producer-degree-regression")), "producer object rotation was interpreted as degrees")

    # This point lies inside the producer's enclosing AABB but outside its 45-degree OBB.
    runtime.areas = {area_id: area}
    runtime.assets[asset_id].bounds.godot_min = [-0.25, -0.25, -0.25]
    runtime.assets[asset_id].bounds.godot_max = [0.25, 0.25, 0.25]
    var outside := mutation.duplicate(true)
    outside.mutation_id = "producer-aabb-only"
    outside.sequence = 4
    outside.transform.position = [1.8, 1.8, 0.0]
    outside.transform.rotation = [0.0, 0.0, 0.0, 0.0]
    _expect(not runtime.append_overlay(outside, _fixture_path("producer-area-outside")), "producer AABB envelope was accepted without exact oriented containment")

    var malformed_area: Dictionary = area.duplicate(true)
    malformed_area.oriented_box.quaternion_xyzw = [0.0, 0.0, 0.0, 1.0]
    runtime.areas = {area_id: malformed_area}
    var malformed := mutation.duplicate(true)
    malformed.mutation_id = "producer-mixed-orientation"
    malformed.sequence = 5
    _expect(not runtime.append_overlay(malformed, _fixture_path("producer-area-malformed")), "producer area with disagreeing basis and quaternion was accepted")

    var uncertain: Dictionary = area.duplicate(true)
    uncertain.status = "unverified"
    runtime.areas = {area_id: uncertain}
    var denied := mutation.duplicate(true)
    denied.mutation_id = "producer-uncertain"
    denied.sequence = 6
    _expect(not runtime.append_overlay(denied, _fixture_path("producer-area-uncertain")), "unverified producer area was accepted")

    runtime.areas = {area_id: area}
    runtime.assets = {asset_id: {"source_sha256": "a".repeat(64), "bounds": {"space": "asset_local", "godot_min": [-1e308, -0.2, -0.2], "godot_max": [1e308, 0.2, 0.2]}}}
    var double_overflow := mutation.duplicate(true)
    double_overflow.mutation_id = "producer-finite-double-to-float-overflow"
    double_overflow.sequence = 8
    double_overflow.transform.rotation = [0.0, 0.0, 0.0, 0.0]
    _expect(not runtime.append_overlay(double_overflow, _fixture_path("producer-double-overflow")), "finite double asset bounds overflowing Godot Vector3 were accepted")

    runtime.assets = {asset_id: {"source_sha256": "a".repeat(64), "bounds": {"space": "asset_local", "godot_min": [-1e20, -0.2, -0.2], "godot_max": [1e20, 0.2, 0.2]}}}
    var product_overflow := mutation.duplicate(true)
    product_overflow.mutation_id = "producer-single-precision-product-overflow"
    product_overflow.sequence = 9
    product_overflow.transform.rotation = [0.0, 0.0, 0.0, 0.0]
    product_overflow.transform.scale = [1e20, 1.0, 1.0]
    _expect(not runtime.append_overlay(product_overflow, _fixture_path("producer-product-overflow")), "finite inputs whose scaled corner overflows Godot Vector3 were accepted")

func _package_fixture_root() -> String:
    var configured_root := OS.get_environment("OV_NATIVE_CONTENT_PACKAGE_ROOT").strip_edges()
    if not configured_root.is_empty():
        return configured_root
    var project_root := ProjectSettings.globalize_path("res://generated/sli009")
    return project_root if DirAccess.dir_exists_absolute(project_root) else ""

func _compare_stream_packages(reference_script: Script, package_root: String) -> void:
    for world: String in ["Hub2012", "Volcano_Island"]:
        var manifest_path := package_root.path_join(world).path_join("catalog-manifest.json")
        var manifest_file := FileAccess.open(manifest_path, FileAccess.READ)
        _expect(manifest_file != null, "missing generated package manifest: " + manifest_path)
        if manifest_file == null:
            return
        var manifest_value: Variant = JSON.parse_string(manifest_file.get_as_text())
        _expect(manifest_value is Dictionary, "invalid generated package manifest: " + manifest_path)
        if not (manifest_value is Dictionary):
            return
        var manifest: Dictionary = manifest_value
        var package_path := package_root.path_join(world).path_join("base.pck")
        var first: Dictionary = manifest["chunks"][0]
        var asset_id := "native-differential-fixture"
        var assets := {asset_id: {"bounds": {"coordinate_frame": "godot", "min": [-0.5, -0.5, -0.5], "max": [0.5, 0.5, 0.5]}}}
        var areas := {"native-differential-area": {"coordinate_frame": "godot", "status": "verified", "center": [0.0, 0.0, 0.0], "size": [100000.0, 100000.0, 100000.0], "rotation": [0.0, 0.0, 0.0, 0.0]}}
        var reference: Object = reference_script.new()
        var native: Object = ClassDB.instantiate("OVStreamRuntime")
        var immutable_objects: Array[Dictionary] = []
        var expected_configured: bool = reference.configure(world, package_path, manifest["base_hash"], manifest, assets, areas, immutable_objects)
        var actual_configured: bool = native.configure(world, package_path, manifest["base_hash"], manifest, assets, areas, [])
        _expect(expected_configured and expected_configured == actual_configured, "package verification or mount result diverged for " + world)
        if not expected_configured or not actual_configured:
            return
        var corrupt_reference: Object = reference_script.new()
        var corrupt_native: Object = ClassDB.instantiate("OVStreamRuntime")
        var expected_corrupt: bool = corrupt_reference.configure(world, package_path, "wrong-base", manifest, assets, areas, immutable_objects)
        var actual_corrupt: bool = corrupt_native.configure(world, package_path, "wrong-base", manifest, assets, areas, [])
        _expect(not expected_corrupt and expected_corrupt == actual_corrupt, "mismatched base hash result diverged for " + world)
        var key := str(first["chunk_key"])
        var reference_cache: String = _fixture_path("cache-reference-" + world)
        var native_cache: String = _fixture_path("cache-native-" + world)
        var expected_first: Dictionary = reference.load_chunk(key, reference_cache)
        var actual_first: Dictionary = native.load_chunk(key, native_cache)
        _expect(expected_first.get("ok", false) and expected_first == actual_first, "first verified chunk failed or diverged for " + world)
        if not expected_first.get("ok", false) or not actual_first.get("ok", false):
            return
        reference.unload_chunk(key)
        native.unload_chunk(key)
        var expected_cached: Dictionary = reference.load_chunk(key, reference_cache)
        var actual_cached: Dictionary = native.load_chunk(key, native_cache)
        _expect(expected_cached == actual_cached and expected_cached.get("cached", false), "verified disk cache reload diverged for " + world)

        native.unload_chunk(key)
        var cache_path: String = native_cache.path_join(world).path_join(key.replace(":", "_") + ".ovz")
        var cache_bytes: PackedByteArray = FileAccess.get_file_as_bytes(cache_path)
        _expect(not cache_bytes.is_empty(), "verified native cache was not published for " + world)
        if cache_bytes.is_empty():
            return
        cache_bytes[0] = cache_bytes[0] ^ 1
        var damaged_cache: FileAccess = FileAccess.open(cache_path, FileAccess.WRITE)
        _expect(damaged_cache != null, "native cache corruption fixture could not open its own file")
        if damaged_cache == null:
            return
        damaged_cache.store_buffer(cache_bytes)
        damaged_cache.close()
        var recovered: Dictionary = native.load_chunk(key, native_cache)
        _expect(recovered.get("ok", false) and not recovered.get("cached", true) and recovered.get("records") == actual_cached.get("records"), "corrupt cache was activated or verified source recovery failed for " + world)

        native.unload_chunk(key)
        var rejected_manifest: Dictionary = manifest.duplicate(true)
        rejected_manifest.chunks[0].transport_sha256 = "0".repeat(64)
        native.manifest = rejected_manifest
        var rejected: Dictionary = native.load_chunk(key)
        _expect(not rejected.get("ok", true) and rejected.get("error") == "transport_hash_or_size_mismatch", "incorrect transport hash was admitted for " + world)

func _expect(condition: bool, message: String) -> void:
    if not condition:
        failures.append(message)
