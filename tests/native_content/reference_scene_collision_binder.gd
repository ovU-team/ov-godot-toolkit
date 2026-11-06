extends RefCounted
## Retained reference extracted from client_world_collision.gd.
## Traverses a Node3D world scene, validates StaticBody3D interior instances
## against a catalog dictionary, places each at its catalog transform, assigns
## the reserved query collision mask, and returns the owners map.

const INTERIOR_MASK: int = 1 << 19

static func prepare_world_bodies(world: Node3D, catalog: Dictionary, interior_group: String = "sli008_placed_interior", interior_mask: int = INTERIOR_MASK) -> Dictionary:
	if world == null or not world.is_inside_tree():
		return {"ok": false, "error": "collision_world_not_in_tree"}
	var assets: Dictionary = catalog.get("assets", {})
	var objects: Dictionary = catalog.get("objects", {})
	var eligible: Dictionary = {}
	for value: Variant in objects.values():
		var entry: Dictionary = value
		var asset: Dictionary = assets.get(str(entry.get("asset_id", "")), {})
		if str(asset.get("kind", "")) != "interior" or str(entry.get("collision_profile", "source")) == "none":
			continue
		var resource: Dictionary = asset.get("resource", {})
		var collision: Dictionary = resource.get("collision", {})
		if str(collision.get("status", "")) == "source" and int(collision.get("shape_count", 0)) > 0:
			var placement: Variant = _catalog_placement(entry.get("transform"))
			if placement == null:
				return {"ok": false, "error": "interior_collision_transform_invalid", "object_id": str(entry.get("object_id", ""))}
			eligible[str(entry.get("object_id", ""))] = placement
	var owners: Dictionary = {}
	var present: Dictionary = {}
	var bodies: Array[StaticBody3D] = []
	for node: Node in world.find_children("*", "StaticBody3D", true, false):
		var body: StaticBody3D = node as StaticBody3D
		var parent: Node = body.get_parent()
		if parent != null and parent.is_in_group(interior_group):
			var object_id: String = str(parent.get_meta("object_id", ""))
			if object_id.is_empty():
				return {"ok": false, "error": "interior_object_identity_missing"}
			if not eligible.has(object_id):
				return {"ok": false, "error": "interior_collision_instance_unexpected", "object_id": object_id}
			if present.has(object_id):
				return {"ok": false, "error": "interior_collision_instance_duplicate", "object_id": object_id}
			owners[body.get_rid()] = object_id
			present[object_id] = true
			bodies.append(body)
		elif body.collision_layer & interior_mask:
			return {"ok": false, "error": "interior_query_layer_conflict"}
	for object_id: String in eligible:
		if not present.has(object_id):
			return {"ok": false, "error": "interior_collision_instance_missing", "object_id": object_id}
	for body: StaticBody3D in bodies:
		body.top_level = true
		body.global_transform = world.global_transform * (eligible[owners[body.get_rid()]] as Transform3D)
		body.collision_layer |= interior_mask
	return {"ok": true, "owners": owners, "interior_bodies": bodies.size()}

## Catalog axis-angle placement, as the authority builds it
## (ovU-backend authority_provider.gd _catalog_transform), or null.
static func _catalog_placement(raw: Variant) -> Variant:
	if not (raw is Dictionary):
		return null
	var position: Variant = raw.get("position")
	var rotation: Variant = raw.get("rotation")
	var scale_raw: Variant = raw.get("scale")
	if not (position is Array and rotation is Array and scale_raw is Array) or position.size() != 3 or rotation.size() != 4 or scale_raw.size() != 3:
		return null
	for value: Variant in position + rotation + scale_raw:
		if not (value is float or value is int) or not is_finite(float(value)):
			return null
	var scale: Vector3 = Vector3(scale_raw[0], scale_raw[1], scale_raw[2])
	if absf(scale.x) < 1e-6 or absf(scale.y) < 1e-6 or absf(scale.z) < 1e-6:
		return null
	var axis: Vector3 = Vector3(rotation[0], rotation[1], rotation[2])
	var basis: Basis = Basis.IDENTITY
	if axis.length() > 1e-6:
		basis = Basis(axis.normalized(), float(rotation[3]))
	elif absf(float(rotation[3])) > 1e-6:
		return null
	return Transform3D(basis * Basis.from_scale(scale), Vector3(position[0], position[1], position[2]))
