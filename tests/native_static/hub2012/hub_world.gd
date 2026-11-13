extends RefCounted
## Hub2012 collision in both forms, for the checks in this folder: the client
## form (the converted scene's interiors plus bound Collision_<id> bodies) and
## the authority form (one OVInteriorPhysicsWorld with the parsed DIF hulls and
## the collected static meshes), each with the world's player blockers attached
## by OVSourceBlockers. Needs a project whose res://generated holds the
## converted Hub2012 world (terrain scene, world asset scene and blockers, world catalog
## catalog). HUB_BLOCKERS=0 leaves the blockers out, to compare costs.
const MASK: int = 1 << 19

var cat: Dictionary
var samples: Object
var client: Object
var authority: Object
var client_hulls: Object
var authority_hulls: Object
var world_owner: Object
var stats: Dictionary = {}
var owners: Dictionary = {}
var boxes: Object
var blockers: Dictionary = {}
var client_blockers: Object
var authority_blockers: Object

func policy(hulls: Object) -> Object:
	var boxes: Object = ClassDB.instantiate("OVStaticObjectBoxes")
	boxes.call("configure", cat, false)
	var p: Object = ClassDB.instantiate("OVStaticWorldPolicy")
	p.call("configure", samples)
	p.call("bind_hulls", hulls)
	p.call("bind_boxes", boxes)
	return p

func hullq(space: RID, owners: Dictionary, mask: int) -> Object:
	var q: Object = ClassDB.instantiate("OVStaticHullQueries")
	q.call("configure", space, owners, mask)
	return q

func load_world(tree: SceneTree) -> void:
	cat = JSON.parse_string(FileAccess.get_file_as_string("res://generated/sli010/world_catalog/Hub2012.json"))
	var w: Node3D = (load("res://generated/sli008/Hub2012/Hub2012.tscn") as PackedScene).instantiate()
	tree.root.add_child(w)
	var t: Node = (load("res://generated/sli007/Hub2012/terrain-world.tscn") as PackedScene).instantiate()
	tree.root.add_child(t)
	for i: int in 5:
		await tree.process_frame
	samples = t.get("_source_samples")
	var space: RID = w.get_world_3d().space
	var prep: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_world_bodies", w, cat, "sli008_placed_interior", MASK)
	var st: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_static_shape_bodies", w, cat, MASK)
	owners = (prep["owners"] as Dictionary).duplicate()
	owners.merge(st["owners"])
	var with_blockers: bool = OS.get_environment("HUB_BLOCKERS") != "0"
	if with_blockers:
		blockers = ClassDB.class_call_static("OVSourceBlockers", "collect", cat, "res://generated/sli008/Hub2012", true)
		client_blockers = ClassDB.instantiate("OVSourceBlockers")
		owners.merge(client_blockers.call("attach", space, blockers, MASK).get("body_objects", {}))
	var instances: Array = []
	var hull_cache: Dictionary = {}
	for oid: String in cat["objects"]:
		var o: Dictionary = cat["objects"][oid]
		var a: Variant = cat["assets"].get(str(o.get("asset_id", "")))
		var interior: bool = o["class"] in ["ClientEditInteriorInstance", "InteriorInstance"] or (a is Dictionary and str(a.get("kind", "")) == "interior")
		if not interior or str(o.get("collision_profile", "")) == "none":
			continue
		var res: Dictionary = cat["assets"][o["asset_id"]]["resource"]
		var path: String = "res://generated/sli008/Hub2012/" + str(res["scene"]["path"])
		if not hull_cache.has(path):
			hull_cache[path] = ClassDB.class_call_static("OVPreparedHulls", "parse", FileAccess.get_file_as_string(path))["hulls"]
		var tr: Dictionary = o["transform"]
		var r: Array = tr["rotation"]
		var sc: Vector3 = Vector3(tr["scale"][0], tr["scale"][1], tr["scale"][2])
		var axis: Vector3 = Vector3(r[0], r[1], r[2])
		var basis: Basis = (Basis(axis.normalized(), r[3]) if axis.length() > 1e-6 else Basis()) * Basis.from_scale(sc)
		instances.append({"object_id": oid, "asset_id": o["asset_id"], "transform": Transform3D(basis, Vector3(tr["position"][0], tr["position"][1], tr["position"][2])), "rotation_angle": float(r[3]), "scale": sc, "hulls": hull_cache[path]})
	var collected: Dictionary = ClassDB.class_call_static("OVStaticShapeCollision", "collect", cat, "res://generated/sli008/Hub2012", true)
	instances.append_array(collected["instances"])
	world_owner = ClassDB.instantiate("OVInteriorPhysicsWorld")
	var configured: Dictionary = world_owner.call("configure", instances)
	var authority_owners: Dictionary = (configured["body_objects"] as Dictionary).duplicate()
	if with_blockers:
		authority_blockers = ClassDB.instantiate("OVSourceBlockers")
		authority_owners.merge(authority_blockers.call("attach", configured["space"], blockers, MASK).get("body_objects", {}))
	stats = {"authority": configured.get("stats"), "client_static_bodies": st.get("static_bodies"), "client_interior_bodies": prep.get("interior_bodies"),
		"blockers": blockers.get("stats", {}), "blocker_error": blockers.get("error", "")}
	await tree.physics_frame
	await tree.physics_frame
	client_hulls = hullq(space, owners, MASK)
	authority_hulls = hullq(configured["space"], authority_owners, 0xFFFFFFFF)
	client = policy(client_hulls)
	authority = policy(authority_hulls)

## Frees the blocker bodies, then the authority space that holds some of them.
func release() -> void:
	for owner: Object in [client_blockers, authority_blockers]:
		if owner != null:
			owner.call("reset")
	world_owner.call("reset")
