extends RefCounted
## Mirrored in net/static_motion.gd for isolated server and exported client roots.
## The query accepts (origin, displacement, grounded) and must not mutate the
## mover. A failed component discards the entire tentative slide.

## Physics inputs remain separate from the injected world collision query.
static func resolve(origin: Vector3, displacement: Vector3, grounded: bool, query: Callable) -> Dictionary:
	var direct: Dictionary = query.call(origin, displacement, grounded)
	if direct.get("ok", false) or not _can_slide(direct):
		return direct
	var position: Vector3 = origin
	var on_ground: bool = grounded
	for axis: int in [1, 0, 2]:
		var component: Vector3 = Vector3.ZERO
		component[axis] = displacement[axis]
		var slide: Dictionary = query.call(position, component, on_ground)
		if slide.get("ok", false):
			position = slide["position"]
			on_ground = bool(slide.get("grounded", false))
		elif not _can_slide(slide):
			return slide
	return {"ok": true, "position": position, "grounded": on_ground}

static func _can_slide(result: Dictionary) -> bool:
	return result.get("error") in ["static_object_collision", "terrain_step_exceeded"]
