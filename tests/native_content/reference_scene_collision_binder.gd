extends RefCounted
## Retained reference extracted from client_world_collision.gd.
## Traverses a Node3D world scene, validates StaticBody3D interior instances
## against a catalog dictionary, assigns the reserved query collision mask,
## and returns the owners map and validated bodies.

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
			eligible[str(entry.get("object_id", ""))] = true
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
		body.collision_layer |= interior_mask
	return {"ok": true, "owners": owners, "interior_bodies": bodies.size()}
