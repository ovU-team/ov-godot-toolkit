extends RefCounted
## World-bound static movement policy. The loader owns source verification,
## physics-space lifetime and readiness. Bind hulls and boxes before admitting
## motion; terrain-only floor diagnostics remain available during preparation.

const TerrainSamples = preload("source_terrain_samples.gd")
const HullQueries = preload("static_hull_queries.gd")
const ObjectBoxes = preload("static_object_boxes.gd")
const WORLD_HORIZONTAL_LIMIT: float = 2040.0
const WORLD_MIN_Y: float = 0.0
const WORLD_MAX_Y: float = 2048.0
const MAX_STEP_HEIGHT: float = 0.5
const MAX_WALKABLE_SLOPE_DEGREES: float = 45.0
const GROUND_SNAP_DISTANCE: float = 0.35
const SPAWN_SETTLE_HEADROOM: float = 2.0
var hulls: HullQueries
var boxes: ObjectBoxes
var _terrain: TerrainSamples

func _init(terrain: TerrainSamples) -> void:
	_terrain = terrain

static func _finite(value: Vector3) -> bool:
	return is_finite(value.x) and is_finite(value.y) and is_finite(value.z)

static func within_bounds(value: Vector3) -> bool:
	return _finite(value) and absf(value.x) <= WORLD_HORIZONTAL_LIMIT and absf(value.z) <= WORLD_HORIZONTAL_LIMIT and value.y >= WORLD_MIN_Y and value.y <= WORLD_MAX_Y

func validate_motion(origin: Vector3, displacement: Vector3, grounded: bool = true) -> Dictionary:
	if hulls == null or boxes == null:
		return {"ok": false, "error": "collision_geometry_unavailable"}
	if not _finite(origin) or not _finite(displacement):
		return {"ok": false, "error": "non_finite_motion"}
	var candidate: Vector3 = origin + displacement
	if not within_bounds(candidate):
		return {"ok": false, "error": "world_bounds_exceeded"}
	var horizontal: float = Vector2(displacement.x, displacement.z).length()
	var slope_allowance: float = horizontal * tan(deg_to_rad(MAX_WALKABLE_SLOPE_DEGREES))
	var climb_allowance: float = MAX_STEP_HEIGHT + slope_allowance
	var probe_top: float = maxf(origin.y, candidate.y) + climb_allowance
	# Hull steps and terrain slopes have distinct rise envelopes.
	var hull_top: float = maxf(origin.y, candidate.y) + MAX_STEP_HEIGHT
	var from_terrain: float = _terrain.height_at(origin.x, origin.z)
	# Terrain above an interior cave is a roof, not an impassable outdoor cliff.
	var terrain_blocks: bool = not is_finite(from_terrain) or origin.y >= from_terrain - 0.05
	var surface: Dictionary = floor_at(candidate.x, candidate.z, probe_top, hull_top, terrain_blocks)
	if not surface.get("ok", false):
		var rejected: Dictionary = {"ok": false, "error": str(surface.get("error", "terrain_footprint_exceeded"))}
		if surface.has("floor_y"):
			rejected["floor_y"] = surface["floor_y"]
		return rejected
	var floor_y: float = float(surface["y"])
	var settled: Vector3 = candidate
	var on_ground: bool = false
	if candidate.y <= floor_y:
		if floor_y - origin.y > climb_allowance:
			return {"ok": false, "error": "terrain_step_exceeded", "floor_y": floor_y}
		settled.y = floor_y
		on_ground = true
	elif grounded and candidate.y - floor_y <= GROUND_SNAP_DISTANCE + slope_allowance:
		settled.y = floor_y
		on_ground = true
	var wall: String = hulls.sweep(origin, settled)
	if not wall.is_empty():
		return {"ok": false, "error": "static_object_collision", "object_id": wall}
	var hit: String = boxes.collision_at(settled)
	if not hit.is_empty():
		return {"ok": false, "error": "static_object_collision", "object_id": hit}
	return {"ok": true, "position": settled, "grounded": on_ground, "floor_y": floor_y, "floor_source": surface["source"]}

## Keep the two scalar probe heights separate: terrain rise and hull stair
## limits differ, and packing coordinates into vectors would lose precision.
func floor_at(x: float, z: float, probe_top: float, hull_top: float, terrain_blocks: bool) -> Dictionary:
	var terrain_y: float = _terrain.height_at(x, z)
	var best: float = -INF
	var source: String = ""
	if is_finite(terrain_y) and terrain_y <= probe_top:
		best = terrain_y
		source = "terrain"
	elif is_finite(terrain_y) and terrain_blocks:
		return {"ok": false, "error": "terrain_step_exceeded", "floor_y": terrain_y}
	var top: Dictionary = hulls.top_below(x, z, hull_top) if hulls != null else {}
	if not top.is_empty() and float(top["y"]) > best:
		best = float(top["y"])
		source = str(top["object_id"])
	if source.is_empty():
		if is_finite(terrain_y):
			return {"ok": false, "error": "terrain_step_exceeded", "floor_y": terrain_y}
		return {"ok": false, "error": _terrain.missing_floor_error(x, z)}
	return {"ok": true, "y": best, "source": source, "terrain_y": terrain_y}

func settle_spawn(position: Vector3) -> Dictionary:
	if hulls == null or boxes == null:
		return {"ok": false, "error": "collision_geometry_unavailable"}
	if not _finite(position):
		return {"ok": false, "error": "unknown_world"}
	var ceiling: float = position.y + SPAWN_SETTLE_HEADROOM
	var surface: Dictionary = floor_at(position.x, position.z, ceiling, ceiling, false)
	if not surface.get("ok", false):
		return {"ok": false, "error": str(surface.get("error", "spawn_floor_unavailable"))}
	var settled: Vector3 = Vector3(position.x, float(surface["y"]), position.z)
	var hit: String = hulls.penetration(settled)
	if hit.is_empty():
		hit = boxes.collision_at(settled)
	if not hit.is_empty():
		return {"ok": false, "error": "static_object_collision", "object_id": hit}
	return {"ok": true, "position": settled, "grounded": true, "floor_y": settled.y, "floor_source": surface["source"]}
