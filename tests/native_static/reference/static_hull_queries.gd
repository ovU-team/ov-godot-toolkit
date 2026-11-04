extends RefCounted
## Shared by the standalone authority and exported client; keep both copies identical.
## Borrows an interior-only physics space and its immutable RID-to-object mapping.
## The caller owns the space and bodies and must stop querying before freeing them.

# Recovered playerData.cs:843,853,866; collision response is a Godot reconstruction.
const BODY_BOTTOM: float = 0.501
const BODY_TOP: float = 1.8
const BODY_RADIUS: float = 0.21
const FLOOR_MIN_Y: float = 0.0
const FLOOR_RAY_LIFT: float = 0.1
const FLOOR_RAY_MAX_RECASTS: int = 8
const CONTACT_PROBE_DISTANCE: float = 0.0001

var _space: RID
var _body_objects: Dictionary
var _ray_query: PhysicsRayQueryParameters3D = PhysicsRayQueryParameters3D.new()
var _body_query: PhysicsShapeQueryParameters3D = PhysicsShapeQueryParameters3D.new()

func _init(space: RID, body_objects: Dictionary, collision_mask: int = 0xFFFFFFFF) -> void:
	_space = space
	_body_objects = body_objects
	_ray_query.collision_mask = collision_mask
	_ray_query.collide_with_bodies = true
	_ray_query.collide_with_areas = false
	_ray_query.hit_from_inside = false
	_ray_query.hit_back_faces = true
	var shape: BoxShape3D = BoxShape3D.new()
	shape.size = Vector3(BODY_RADIUS * 2.0, BODY_TOP - BODY_BOTTOM, BODY_RADIUS * 2.0)
	_body_query.shape = shape
	_body_query.collision_mask = collision_mask
	_body_query.collide_with_bodies = true
	_body_query.collide_with_areas = false
	_body_query.margin = 0.0

func _state() -> PhysicsDirectSpaceState3D:
	return PhysicsServer3D.space_get_direct_state(_space) if _space.is_valid() else null

func _object_id(body: RID) -> String:
	var object_id: String = str(_body_objects.get(body, ""))
	return object_id if not object_id.is_empty() else "interior_hull"

## Highest hull top at (x,z) no higher than y_max. Recast below excluded roofs
## without treating an inside start as a floor, matching the source-world policy.
func top_below(x: float, z: float, y_max: float) -> Dictionary:
	var state: PhysicsDirectSpaceState3D = _state()
	if state == null:
		return {}
	var start: float = y_max + FLOOR_RAY_LIFT
	for _attempt: int in FLOOR_RAY_MAX_RECASTS:
		_ray_query.from = Vector3(x, start, z)
		_ray_query.to = Vector3(x, FLOOR_MIN_Y - 1.0, z)
		var hit: Dictionary = state.intersect_ray(_ray_query)
		if hit.is_empty():
			return {}
		var y: float = (hit["position"] as Vector3).y
		if y <= y_max:
			return {"y": y, "object_id": _object_id(hit["rid"])}
		start = y - 0.0005
	return {}

func _body_origin(feet: Vector3) -> Transform3D:
	return Transform3D(Basis.IDENTITY, feet + Vector3(0.0, (BODY_BOTTOM + BODY_TOP) * 0.5, 0.0))

func penetration(feet: Vector3) -> String:
	var state: PhysicsDirectSpaceState3D = _state()
	if state == null:
		return ""
	_body_query.transform = _body_origin(feet)
	_body_query.motion = Vector3.ZERO
	var hits: Array[Dictionary] = state.intersect_shape(_body_query, 1)
	return "" if hits.is_empty() else _object_id(hits[0]["rid"])

## Returns a blocking identity, or empty for a free sweep. Initial overlap may
## escape only when the final pose is free; it does not permit tunnelling in.
## Contact recovery probes 0.1 mm beyond impact, independent of move length;
## an unrecoverable or unmapped contact remains blocked as "interior_hull".
func sweep(from_feet: Vector3, to_feet: Vector3) -> String:
	var state: PhysicsDirectSpaceState3D = _state()
	if state == null:
		return ""
	var path: Vector3 = to_feet - from_feet
	if path.length_squared() < 1e-12:
		return penetration(to_feet)
	# cast_motion ignores shapes already overlapping at the start.
	if not penetration(from_feet).is_empty():
		var endpoint_blocker: String = penetration(to_feet)
		if not endpoint_blocker.is_empty():
			return endpoint_blocker
	_body_query.transform = _body_origin(from_feet)
	_body_query.motion = path
	var fractions: PackedFloat32Array = state.cast_motion(_body_query)
	_body_query.motion = Vector3.ZERO
	if fractions.size() == 2 and fractions[1] >= 1.0:
		return ""
	var contact: float = fractions[1] if fractions.size() == 2 else 1.0
	var blocker: String = penetration(from_feet + path * minf(1.0, contact + CONTACT_PROBE_DISTANCE / path.length()))
	if blocker.is_empty():
		blocker = penetration(to_feet)
	return blocker if not blocker.is_empty() else "interior_hull"
