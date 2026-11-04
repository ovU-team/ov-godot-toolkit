extends SceneTree

const Source = preload("res://tests/native_rendering/reference/torque_split_terrain.gd")
var failures: Array[String] = []
var checks: int = 0

func _initialize() -> void:
	_run.call_deferred()

func _expect(condition: bool, label: String) -> void:
	checks += 1
	if not condition:
		failures.append(label)

func _run() -> void:
	var native: RefCounted = ClassDB.instantiate("OVTerrainMesh")
	_expect(native != null, "native class registered")
	if native == null:
		_finish()
		return
	for width: int in [2, 3, 7]:
		var depth: int = width + 1
		var heights: PackedFloat32Array = PackedFloat32Array()
		for index: int in width * depth:
			heights.append(sin(float(index)) * 2.125 + float(index % 3))
		var prior: PackedFloat32Array = heights.duplicate()
		for spacing: float in [0.5, 8.0]:
			var origin: Vector2 = Vector2(-8, 16)
			var expected: Dictionary = Source.build(heights, width, depth, origin, spacing)
			var actual: Dictionary = native.build(heights, width, depth, origin, spacing)
			_expect(expected.faces == actual.faces, "collision faces exact")
			_expect(expected.triangle_count == actual.triangle_count and expected.vertex_count == actual.vertex_count, "counts exact")
			var expected_arrays: Array = expected.mesh.surface_get_arrays(0)
			var actual_arrays: Array = actual.mesh.surface_get_arrays(0)
			_expect(expected_arrays == actual_arrays, "render mesh arrays exact")
			for x: int in width - 1:
				for y: int in depth - 1:
					_expect(native.square_triangles(x, y) == Source.square_triangles(x, y), "triangle split exact")
					for fraction: float in [0.0, 0.125, 0.5, 0.875]:
						var wx: float = origin.x + (x + fraction) * spacing
						var wz: float = -(origin.y + (y + 1.0 - fraction) * spacing)
						var e: float = Source.height_at(heights, width, depth, origin, spacing, wx, wz)
						var a: float = native.height_at(heights, width, depth, origin, spacing, wx, wz)
						_expect((is_nan(e) and is_nan(a)) or e == a, "source height exact")
		_expect(prior == heights, "input heights immutable")
		var alpha: PackedByteArray = PackedByteArray()
		alpha.resize(width * depth * 8)
		for index: int in alpha.size():
			alpha[index] = (index * 17) % 256
		var expected_alpha: Array[ImageTexture] = Source.alpha_textures(alpha, width, depth)
		var actual_alpha: Array = native.alpha_textures(alpha, width, depth)
		for index: int in 2:
			_expect(expected_alpha[index].get_image().get_data() == actual_alpha[index].get_image().get_data(), "alpha pixels exact")
	_expect(native.prepare(PackedFloat32Array(), 0, 0, Vector2.ZERO, 0.0).get("error") == "terrain_mesh_frame_invalid", "invalid frame rejected")
	var worker: Thread = Thread.new()
	worker.start(func() -> Dictionary:
		var data: PackedFloat32Array = PackedFloat32Array([0, 1, 2, 3])
		return {"prepared": native.prepare(data, 2, 2, Vector2.ZERO, 1.0), "built": native.build(data, 2, 2, Vector2.ZERO, 1.0)}
	)
	var worker_result: Dictionary = worker.wait_to_finish()
	_expect(worker_result.prepared.get("ok", false), "CPU arrays prepare on worker")
	_expect(worker_result.built.get("error") == "terrain_resource_thread_invalid", "worker resource installation rejected")
	_finish()

func _finish() -> void:
	for failure: String in failures:
		push_error(failure)
	print(JSON.stringify({"checks": checks, "failures": failures.size(), "ok": failures.is_empty()}))
	if failures.is_empty():
		print("NATIVE_RENDERING_OK")
	quit(0 if failures.is_empty() else 1)
