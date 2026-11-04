extends RefCounted
## Source-grid sampling shared by authority and the actual terrain runtime.
## Samples, dimensions, source origin and metre spacing define one immutable
## world frame. Callers validate that frame before publishing the instance.
## Optional flags have one byte per square and remain immutable after binding.

const SPLIT45: int = 1
const EMPTY: int = 2
var flags: PackedByteArray = PackedByteArray()
var _heights: PackedFloat32Array
var _width: int
var _depth: int
var _origin: Vector2
var _spacing: float

func _init(heights: PackedFloat32Array, dimensions: Vector2i, origin: Vector2, spacing: float) -> void:
	_heights = heights
	_width = dimensions.x
	_depth = dimensions.y
	_origin = origin
	_spacing = spacing

## TerrainBlock::getHeight at 0x0836b100, without wrapping beyond the converted
## footprint. Preserve scalar double precision while mapping world coordinates.
func height_at(x: float, z: float) -> float:
	if not is_finite(x) or not is_finite(z):
		return NAN
	var xp: float = (x - _origin.x) / _spacing
	var yp: float = (-z - _origin.y) / _spacing
	var sx: int = floori(xp)
	var sy: int = floori(yp)
	if sx < 0 or sy < 0 or sx >= _width - 1 or sy >= _depth - 1:
		return NAN
	var square: int = flags[sy * (_width - 1) + sx] if not flags.is_empty() else (SPLIT45 if ((sx ^ sy) & 1) == 0 else 0)
	if square & EMPTY:
		return NAN
	var fx: float = xp - sx
	var fy: float = yp - sy
	var bl: float = _heights[sy * _width + sx]
	var br: float = _heights[sy * _width + sx + 1]
	var tl: float = _heights[(sy + 1) * _width + sx]
	var tr: float = _heights[(sy + 1) * _width + sx + 1]
	if square & SPLIT45:
		if fx > fy:
			return bl + fx * (br - bl) + fy * (tr - br)
		return bl + fx * (tr - tl) + fy * (tl - bl)
	if 1.0 - fx > fy:
		return bl + fx * (br - bl) + fy * (tl - bl)
	return tr + (1.0 - fx) * (tl - tr) + (1.0 - fy) * (br - tr)

## Called only after a missing height: holes and footprint errors stay distinct.
func missing_floor_error(x: float, z: float) -> String:
	var xp: float = (x - _origin.x) / _spacing
	var yp: float = (-z - _origin.y) / _spacing
	if is_finite(xp) and is_finite(yp) and xp >= 0.0 and yp >= 0.0 and floori(xp) < _width - 1 and floori(yp) < _depth - 1:
		return "terrain_no_floor"
	return "terrain_footprint_exceeded"
