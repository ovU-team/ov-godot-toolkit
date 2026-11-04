extends SceneTree

const HEIGHTFIELDS: Dictionary = {
	"Hub2012": {"directory": "b75bcbf032fcbc66581a", "sha256": "4121af5eed3d6db8602cf6a27ceb3ab4d236589560c274765fc8ce8c849819c4"},
	"Volcano_Island": {"directory": "f5e4c7a7a64160968abe", "sha256": "e872fd4e6bc475e253030404e08254b255b4d06a20ef98a3820fa57eae0817ef"},
}
const FIXTURE_ROOTS: Array[Dictionary] = [
	{"label": "r144", "environment": "OV_NATIVE_HEIGHTFIELD_ROOT_R144"},
	{"label": "r33", "environment": "OV_NATIVE_HEIGHTFIELD_ROOT_R33"},
]
const HEIGHTFIELD_SOURCE_SHA256: String = "532b9f6c9800d4753c0167564c9cb37cea406535785554ec01b77d180803332a"
const SOURCE_DIMENSIONS: Vector2i = Vector2i(256, 256)
const CANVAS_DIMENSIONS: Vector2i = Vector2i(512, 512)
const FIRST_SAMPLE: Vector2i = Vector2i(128, 384)
const ROW_STEP: int = -1

var assertions: int = 0
var failures: Array[String] = []

func _initialize() -> void:
	call_deferred("_run")

func _expect(condition: bool, message: String) -> void:
	assertions += 1
	if not condition:
		failures.append(message)

func _compare(actual: Dictionary, expected: Dictionary, label: String) -> void:
	_expect(actual.get("ok") == expected.get("ok"), label + " ok")
	_expect(actual.get("error") == expected.get("error"), label + " error")
	if bool(expected.get("ok", false)):
		_expect(actual["heights"] == expected["heights"], label + " heights")
		_expect(actual["flags"] == expected["flags"], label + " flags")
		_expect(actual["minimum"] == expected["minimum"], label + " minimum")
		_expect(actual["maximum"] == expected["maximum"], label + " maximum")

func _sample_canvas(dimensions: Vector2i) -> PackedByteArray:
	var samples: PackedFloat32Array = PackedFloat32Array()
	samples.resize(dimensions.x * dimensions.y)
	for y: int in range(dimensions.y):
		for x: int in range(dimensions.x):
			samples[y * dimensions.x + x] = float(y * 100 + x) / 8.0 - 20.0
	return samples.to_byte_array()

func _synthetic_cases(reference: Script) -> void:
	var bytes: PackedByteArray = _sample_canvas(Vector2i(5, 4))
	for first: Vector2i in [Vector2i(1, 0), Vector2i(1, 3)]:
		var step: int = 1 if first.y == 0 else -1
		var squares: Array = [[0.9, 0.9], [-0.5, -0.5], [1.0, 0.0]]
		var expected: Dictionary = reference.call("prepare_canvas", bytes, Vector2i(5, 4), Vector2i(3, 2), first, step, squares)
		var actual: Dictionary = ClassDB.class_call_static("OVSourceTerrainSamples", "prepare_canvas", bytes, Vector2i(5, 4), Vector2i(3, 2), first, step, squares)
		_compare(actual, expected, "synthetic mapping " + str(first))
		_expect(actual["flags"][0] == (OVSourceTerrainSamples.SPLIT45 | OVSourceTerrainSamples.EMPTY), "fractional empty coordinate truncates toward zero")

	var irrelevant_nan_samples: PackedFloat32Array = bytes.to_float32_array()
	irrelevant_nan_samples[0] = NAN
	var irrelevant_nan_bytes: PackedByteArray = irrelevant_nan_samples.to_byte_array()
	var irrelevant_expected: Dictionary = reference.call("prepare_canvas", irrelevant_nan_bytes, Vector2i(5, 4), Vector2i(3, 2), Vector2i(1, 1), 1, [])
	var irrelevant_actual: Dictionary = ClassDB.class_call_static("OVSourceTerrainSamples", "prepare_canvas", irrelevant_nan_bytes, Vector2i(5, 4), Vector2i(3, 2), Vector2i(1, 1), 1, [])
	_compare(irrelevant_actual, irrelevant_expected, "unselected non-finite canvas sample")

	var selected_nan_samples: PackedFloat32Array = bytes.to_float32_array()
	selected_nan_samples[1 + 5] = INF
	var selected_nan_bytes: PackedByteArray = selected_nan_samples.to_byte_array()
	var selected_nan: Dictionary = ClassDB.class_call_static("OVSourceTerrainSamples", "prepare_canvas", selected_nan_bytes, Vector2i(5, 4), Vector2i(3, 2), Vector2i(1, 1), 1, [])
	_expect(not selected_nan["ok"] and selected_nan["error"] == "terrain_heightfield_non_finite", "selected non-finite sample keeps legacy error class")
	var wrong_size: Dictionary = ClassDB.class_call_static("OVSourceTerrainSamples", "prepare_canvas", bytes.slice(0, bytes.size() - 4), Vector2i(5, 4), Vector2i(3, 2), Vector2i(1, 1), 1, [])
	_expect(not wrong_size["ok"] and wrong_size["error"] == "terrain_heightfield_size_mismatch", "wrong byte count keeps legacy error class")
	var wrong_empty_type: Dictionary = ClassDB.class_call_static("OVSourceTerrainSamples", "prepare_canvas", bytes, Vector2i(5, 4), Vector2i(3, 2), Vector2i(1, 1), 1, "bad")
	_expect(not wrong_empty_type["ok"] and wrong_empty_type["error"] == "terrain_empty_squares_invalid", "wrong empty-square type keeps legacy error class")
	var bad_empty_coordinate: Dictionary = ClassDB.class_call_static("OVSourceTerrainSamples", "prepare_canvas", bytes, Vector2i(5, 4), Vector2i(3, 2), Vector2i(1, 1), 1, [[1.0, 1.0]])
	_expect(not bad_empty_coordinate["ok"] and bad_empty_coordinate["error"] == "terrain_empty_squares_invalid", "out-of-range empty square keeps legacy error class")
	for invalid_frame: Array in [
		[Vector2i(1, 4), Vector2i(3, 2), Vector2i(1, 0), 1],
		[Vector2i(5, 4), Vector2i(3, 2), Vector2i(4, 0), 1],
		[Vector2i(5, 4), Vector2i(3, 2), Vector2i(1, 0), 0],
		[Vector2i(5, 4), Vector2i(3, 2), Vector2i(1, 0), 2147483647],
		[Vector2i(512, 512), Vector2i(4097, 4097), Vector2i(0, 0), 1],
	]:
		var malformed: Dictionary = ClassDB.class_call_static("OVSourceTerrainSamples", "prepare_canvas", bytes, invalid_frame[0], invalid_frame[1], invalid_frame[2], invalid_frame[3], [])
		_expect(not malformed["ok"] and malformed["error"] == "invalid_frame", "malformed/unbounded frame rejected")

func _real_heightfields(reference: Script) -> void:
	var roots_found: int = 0
	for fixture: Dictionary in FIXTURE_ROOTS:
		var fixture_root: String = OS.get_environment(String(fixture["environment"])).strip_edges()
		if fixture_root.is_empty():
			continue
		roots_found += 1
		for world_id: String in ["Hub2012", "Volcano_Island"]:
			var entry: Dictionary = HEIGHTFIELDS[world_id]
			var terrain_root: String = fixture_root.path_join("generated/sli007").path_join(world_id).path_join("terrain").path_join(String(entry["directory"]))
			var path: String = terrain_root.path_join("height.rf32")
			var meta_path: String = terrain_root.path_join("terrain3d-resource.json")
			_expect(FileAccess.file_exists(path), String(fixture["label"]) + " " + world_id + " source heightfield exists")
			_expect(FileAccess.file_exists(meta_path), String(fixture["label"]) + " " + world_id + " terrain metadata exists")
			if not FileAccess.file_exists(path) or not FileAccess.file_exists(meta_path):
				continue
			var bytes: PackedByteArray = FileAccess.get_file_as_bytes(path)
			_expect(FileAccess.get_sha256(path) == entry["sha256"], String(fixture["label"]) + " " + world_id + " source heightfield hash")
			var meta: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(meta_path))
			var expected: Dictionary = reference.call("prepare_canvas", bytes, CANVAS_DIMENSIONS, SOURCE_DIMENSIONS, FIRST_SAMPLE, ROW_STEP, [])
			var actual: Dictionary = ClassDB.class_call_static("OVSourceTerrainSamples", "prepare_canvas", bytes, CANVAS_DIMENSIONS, SOURCE_DIMENSIONS, FIRST_SAMPLE, ROW_STEP, [])
			_compare(actual, expected, String(fixture["label"]) + " " + world_id + " actual package heightfield")
			_expect(actual["minimum"] == float(meta["source_height_range"][0]), String(fixture["label"]) + " " + world_id + " minimum agrees with metadata")
			_expect(actual["maximum"] == float(meta["source_height_range"][1]), String(fixture["label"]) + " " + world_id + " maximum agrees with metadata")
			print("HEIGHTFIELD_PREPARE_WORLD=" + JSON.stringify({"fixture": fixture["label"], "world": world_id, "height_sha256": entry["sha256"], "metadata_sha256": FileAccess.get_sha256(meta_path), "minimum": actual["minimum"], "maximum": actual["maximum"], "source_samples": actual["heights"].size(), "flag_count": actual["flags"].size(), "empty_square_input": "empty; unresolved source emptySquares semantics not interpreted"}))
	if roots_found < FIXTURE_ROOTS.size():
		print("HEIGHTFIELD_PREPARE_WORLD_FIXTURES_SKIPPED missing r144/r33 fixture root environment")

func _run() -> void:
	var reference: Script = load("res://tests/native_content/reference_heightfield_prepare.gd")
	if reference == null:
		push_error("heightfield preparation reference failed to load")
		quit(1)
		return
	_expect(ClassDB.class_exists("OVSourceTerrainSamples"), "native source terrain samples registered")
	_synthetic_cases(reference)
	_real_heightfields(reference)
	print("HEIGHTFIELD_PREPARE_RESULT=" + JSON.stringify({"assertions": assertions, "failures": failures, "source_provider_sha256": HEIGHTFIELD_SOURCE_SHA256}))
	for failure: String in failures:
		push_error(failure)
	quit(0 if failures.is_empty() else 1)
