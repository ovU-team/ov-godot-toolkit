extends RefCounted
## Adapted from authority_provider.gd height extraction, source SHA-256
## 532b9f6c9800d4753c0167564c9cb37cea406535785554ec01b77d180803332a.
## The source used fixed 512x512/256x256 dimensions; this reference keeps the
## extraction, min/max, checkerboard flags and finite/truncating empty-square
## rules while accepting generic canvas/source mappings for differential tests.

const SPLIT45: int = 1
const EMPTY: int = 2

static func prepare_canvas(bytes: PackedByteArray, canvas_dimensions: Vector2i,
		source_dimensions: Vector2i, first_sample: Vector2i, row_step: int,
		empty_squares: Variant) -> Dictionary:
	if canvas_dimensions.x < 2 or canvas_dimensions.y < 2 or source_dimensions.x < 2 or source_dimensions.y < 2 or row_step == 0 or row_step < -(canvas_dimensions.y - 1) or row_step > canvas_dimensions.y - 1:
		return _result(false, "invalid_frame")
	var canvas_count: int = canvas_dimensions.x * canvas_dimensions.y
	var source_count: int = source_dimensions.x * source_dimensions.y
	var squares_width: int = source_dimensions.x - 1
	var squares_height: int = source_dimensions.y - 1
	var square_count: int = squares_width * squares_height
	if canvas_count > 16 * 1024 * 1024 or source_count > 16 * 1024 * 1024 or square_count > 16 * 1024 * 1024:
		return _result(false, "invalid_frame")
	if bytes.size() != canvas_count * 4:
		return _result(false, "terrain_heightfield_size_mismatch")
	var last_y: int = first_sample.y + (source_dimensions.y - 1) * row_step
	if first_sample.x < 0 or first_sample.x + source_dimensions.x > canvas_dimensions.x or min(first_sample.y, last_y) < 0 or max(first_sample.y, last_y) >= canvas_dimensions.y:
		return _result(false, "invalid_frame")
	var canvas: PackedFloat32Array = bytes.to_float32_array()
	if canvas.size() != canvas_count:
		return _result(false, "terrain_heightfield_size_mismatch")
	var heights: PackedFloat32Array = PackedFloat32Array()
	heights.resize(source_count)
	var minimum: float = INF
	var maximum: float = -INF
	for source_y: int in range(source_dimensions.y):
		var canvas_row: int = (first_sample.y + source_y * row_step) * canvas_dimensions.x + first_sample.x
		var source_row: int = source_y * source_dimensions.x
		for source_x: int in range(source_dimensions.x):
			var height: float = canvas[canvas_row + source_x]
			if not is_finite(height):
				return _result(false, "terrain_heightfield_non_finite")
			heights[source_row + source_x] = height
			minimum = minf(minimum, height)
			maximum = maxf(maximum, height)
	var flags: PackedByteArray = PackedByteArray()
	flags.resize(square_count)
	for source_y: int in range(squares_height):
		for source_x: int in range(squares_width):
			flags[source_y * squares_width + source_x] = SPLIT45 if ((source_x ^ source_y) & 1) == 0 else 0
	if not (empty_squares is Array):
		return _result(false, "terrain_empty_squares_invalid")
	for raw_square: Variant in empty_squares:
		if not (raw_square is Array) or (raw_square as Array).size() != 2 or not _finite_number(raw_square[0]) or not _finite_number(raw_square[1]):
			return _result(false, "terrain_empty_squares_invalid")
		var square_x: int = int(raw_square[0])
		var square_y: int = int(raw_square[1])
		if square_x < 0 or square_y < 0 or square_x >= squares_width or square_y >= squares_height:
			return _result(false, "terrain_empty_squares_invalid")
		var flag_index: int = square_y * squares_width + square_x
		flags[flag_index] = flags[flag_index] | EMPTY
	return _result(true, "", heights, flags, minimum, maximum)

static func _finite_number(value: Variant) -> bool:
	return (value is int or value is float) and is_finite(float(value))

static func _result(ok: bool, error: String, heights: PackedFloat32Array = PackedFloat32Array(),
		flags: PackedByteArray = PackedByteArray(), minimum: float = 0.0, maximum: float = 0.0) -> Dictionary:
	return {"ok": ok, "error": error, "heights": heights, "flags": flags, "minimum": minimum, "maximum": maximum}
