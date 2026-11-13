extends SceneTree
## World collision category: registered with the built-in categories; counts
## and draws a loaded world's colliders by kind with catalog provenance ("no
## source" for a body the catalog does not know); shows legacy boxes only while
## the policy still builds them; shows the last blocked move a host publishes;
## turning it on and off changes no movement result and no loaded collision
## state; and its panels fit every window size, display scale and reserved band
## at every compactness level, with and without a world.

const Checks = preload("res://tests/debug/debug_layout_checks.gd")
const Categories = preload("res://addons/ov_toolkit/resources/debug/debug_categories.gd")
const Index = preload("res://addons/ov_toolkit/resources/debug/world_collision_index.gd")
const Fixture = preload("res://tests/native_static/static_shape_fixture.gd")
const CATEGORY_ID: String = "world_collision"
const MASK: int = 1 << 19

var checks: RefCounted
var fixture: RefCounted
var scene: Node3D
var terrain: Object
var owners: Dictionary = {}
var policy: Object

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	checks = Checks.new(self)
	var ids: Array[String] = []
	for category: Node3D in Categories.create_all():
		ids.append(category.get("id"))
		category.free()
	checks.check(ids.count(CATEGORY_ID) == 1, "registered_once")
	await _load_world()
	await _check_provider()
	await _check_blocker_row()
	await _check_motion_unchanged()
	await checks.layout_matrix(CATEGORY_ID)
	await checks.layout_matrix(CATEGORY_ID, func(shell: Node3D) -> void:
		shell.call("set_provider", CATEGORY_ID, _provider(_index(false), Vector3(5, 0, -2)))
		shell.call("publish", "world_collision_blocked", {"ok": false, "error": "static_object_collision", "object_id": "source_rotated"}))
	checks.finish("debug_world_collision_category")

func _load_world() -> void:
	var directory: String = OS.get_environment("OV_NATIVE_FIXTURE_ROOT")
	if directory.is_empty():
		directory = ProjectSettings.globalize_path("user://world_collision_fixture")
	fixture = Fixture.new(directory)
	terrain = Fixture.flat_terrain()
	scene = fixture.build_scene()
	root.add_child(scene)
	var stray: StaticBody3D = StaticBody3D.new()
	var holder: CollisionShape3D = CollisionShape3D.new()
	holder.shape = BoxShape3D.new()
	stray.add_child(holder)
	stray.position = Vector3(3, 0.5, 3)
	scene.add_child(stray)
	var bound: Dictionary = ClassDB.class_call_static("OVSceneCollisionBinder", "prepare_static_shape_bodies", scene, fixture.catalog, MASK)
	checks.check(bool(bound.get("ok", false)), "fixture_bound")
	owners = (bound.get("owners", {}) as Dictionary).duplicate()
	owners[stray.get_rid()] = "stray_body"
	var hulls: Object = ClassDB.instantiate("OVStaticHullQueries")
	hulls.call("configure", scene.get_world_3d().space, bound.get("owners", {}), MASK)
	policy = fixture.policy(terrain, hulls)
	await physics_frame
	await physics_frame

func _index(legacy_boxes: bool) -> RefCounted:
	var boxes: Object = ClassDB.instantiate("OVStaticObjectBoxes")
	boxes.call("configure", fixture.catalog, legacy_boxes)
	var index: RefCounted = Index.new()
	index.configure(fixture.catalog, owners, boxes, terrain)
	return index

func _provider(index: RefCounted, origin: Vector3) -> Callable:
	return func() -> Dictionary: return {"index": index, "origin": origin, "radius": 40.0}

func _check_provider() -> void:
	var made: Array = checks.make(Vector2i(1280, 720), 1.0, 0.0)
	var shell: Node3D = made[1]
	shell.call("set_active_category", CATEGORY_ID)
	shell.call("set_mode", 2)
	var category: Node3D = shell.call("get_category", CATEGORY_ID)
	shell.call("refresh")
	checks.check(category.call("value_text", "static_mesh") == "-" and category.call("value_text", "nearest") == "-", "no_world_shows_unknown")
	shell.call("set_provider", CATEGORY_ID, _provider(_index(false), Vector3(5, 0, -2)))
	shell.call("refresh")
	await checks.settle()
	checks.check(category.call("value_text", "static_mesh") == "2", "source_meshes_counted " + category.call("value_text", "static_mesh"))
	# The uncatalogued box body is drawn by its convex shape kind.
	checks.check(category.call("value_text", "interior_hull") == "1", "stray_body_counted")
	checks.check(category.call("value_text", "legacy_box") == "0", "no_legacy_boxes_after_repair")
	checks.check(int(category.call("value_text", "terrain")) > 0, "terrain_squares_in_range")
	checks.check(category.call("value_text", "nearest").begins_with("source_rotated"), "nearest_object " + category.call("value_text", "nearest"))
	checks.check(category.call("value_text", "nearest_class") == "ClientEditTSStatic" and category.call("value_text", "nearest_asset") == "pillar.dts", "nearest_catalog_provenance")
	checks.check(category.call("value_text", "nearest_profile") == "source" and category.call("value_text", "nearest_step") == "dts collision mesh", "nearest_converter_step")
	var label: Label = shell.call("value_label", "nearest_step")
	checks.check(label != null and label.text == "dts collision mesh", "provenance_on_screen")
	# Protects: the component owning the nearest collider is shown on its own row under the converter step.
	# Truth: the ledger component IDs, spelled out by hand (the converters write the static mesh).
	var component: Label = shell.call("value_label", "nearest_component")
	checks.check(component != null and component.text == "toolkit.converters" and category.call("value_text", "nearest_component") == "toolkit.converters", "component_on_screen")
	var snapshot: Dictionary = category.call("snapshot")
	var stray: Array = snapshot["colliders"].filter(func(c: Dictionary) -> bool: return c["object_id"] == "stray_body")
	checks.check(stray.size() == 1 and stray[0]["provenance"]["step"] == Index.NO_SOURCE, "uncatalogued_body_has_no_source")
	var rotated: Array = snapshot["colliders"].filter(func(c: Dictionary) -> bool: return c["object_id"] == "source_rotated")
	checks.check(rotated.size() == 1 and (rotated[0]["segments"] as PackedVector3Array).size() == 36, "mesh_drawn_as_its_18_edges")
	checks.check(rotated.size() == 1 and rotated[0]["provenance"]["source_sha256"] == Fixture.PILLAR_SHA, "source_sha256_recorded")
	var with_meshes: int = category.call("drawn_wire_vertices")
	checks.check(with_meshes > 72, "wireframes_drawn")
	checks.check(category.call("world_labels").size() > 0, "colliders_labelled")
	category.call("set_item_enabled", Index.KIND_MESH, false)
	checks.check(int(category.call("drawn_wire_vertices")) < with_meshes, "kind_toggle_hides_its_drawing")
	category.call("set_item_enabled", Index.KIND_MESH, true)
	checks.check(category.call("value_text", "last_blocked") == "none published", "no_blocked_move_yet")
	shell.call("publish", "world_collision_blocked", {"ok": false, "error": "static_object_collision", "object_id": "source_rotated"})
	checks.check(category.call("value_text", "last_blocked") == "source_rotat dts mesh", "last_blocked_provenance " + category.call("value_text", "last_blocked"))
	shell.call("publish", "world_collision_blocked", {"ok": false, "error": "static_object_collision", "object_id": "ghost"})
	checks.check(category.call("value_text", "last_blocked") == "ghost no source" and category.call("value_tone", "last_blocked") == "absent", "unknown_blocker_shows_no_source")
	shell.call("set_provider", CATEGORY_ID, _provider(_index(true), Vector3(5, 0, -2)))
	shell.call("refresh")
	checks.check(category.call("value_text", "legacy_box") == "4", "legacy_boxes_shown_while_built " + category.call("value_text", "legacy_box"))
	var boxes: Array = category.call("snapshot")["colliders"].filter(func(c: Dictionary) -> bool: return c["kind"] == Index.KIND_BOX)
	checks.check(boxes.size() == 4 and boxes.all(func(c: Dictionary) -> bool: return c["provenance"]["step"] == "legacy visual box"), "legacy_box_step")
	made[0].free()

## Protects: a player blocker body (catalog profile "blocker", as
## OVSourceBlockers loads it) is counted in its own row and carries the blocker
## converter step, not the interior hull it would be drawn as by shape alone.
## Truth: the catalog provenance the index reads, on a hand-made blocker object.
func _check_blocker_row() -> void:
	var catalog: Dictionary = fixture.catalog.duplicate(true)
	catalog["objects"]["wall_blocker"] = {"object_id": "wall_blocker", "class": "ClientEditPlayerBlocker", "collision_profile": "blocker"}
	var body: StaticBody3D = StaticBody3D.new()
	var holder: CollisionShape3D = CollisionShape3D.new()
	holder.shape = BoxShape3D.new()
	body.add_child(holder)
	body.position = Vector3(-3, 0.5, 3)
	scene.add_child(body)
	var index: RefCounted = Index.new()
	index.configure(catalog, {body.get_rid(): "wall_blocker"}, null, terrain)
	var made: Array = checks.make(Vector2i(1280, 720), 1.0, 0.0)
	var shell: Node3D = made[1]
	shell.call("set_active_category", CATEGORY_ID)
	shell.call("set_mode", 2)
	shell.call("set_provider", CATEGORY_ID, _provider(index, Vector3(-3, 0, 3)))
	shell.call("refresh")
	await checks.settle()
	var category: Node3D = shell.call("get_category", CATEGORY_ID)
	checks.check(category.call("value_text", "source_blocker") == "1" and category.call("value_text", "interior_hull") == "0", "player_blocker_counted_in_its_row")
	checks.check(category.call("value_text", "nearest_step") == "source blocker" and category.call("value_text", "nearest_component") == "toolkit.converters", "player_blocker_step " + category.call("value_text", "nearest_step"))
	shell.call("publish", "world_collision_blocked", {"ok": false, "error": "static_object_collision", "object_id": "wall_blocker"})
	checks.check(category.call("value_text", "last_blocked") == "wall_blocker blocker", "player_blocker_last_blocked " + category.call("value_text", "last_blocked"))
	made[0].free()
	body.free()

## Movement results and loaded collision state before, while and after the
## category draws the world.
func _check_motion_unchanged() -> void:
	var baseline: Array = _walks()
	var state: Array = _collision_state()
	checks.check(baseline.any(func(w: Dictionary) -> bool: return w["error"] != ""), "walks_include_blocked_moves")
	var made: Array = checks.make(Vector2i(1280, 720), 1.0, 0.0)
	var shell: Node3D = made[1]
	shell.call("set_provider", CATEGORY_ID, _provider(_index(true), Vector3(5, 0, -2)))
	shell.call("set_active_category", CATEGORY_ID)
	for mode: int in [2, 1, 0, 2]:
		shell.call("set_mode", mode)
		shell.call("set_pinned", CATEGORY_ID, mode == 1)
		shell.call("refresh")
		await checks.settle()
		await physics_frame
		checks.check(_walks() == baseline, "motion_unchanged_mode_%d" % mode)
		checks.check(_collision_state() == state, "collision_state_unchanged_mode_%d" % mode)
	made[0].free()
	await physics_frame
	checks.check(_walks() == baseline, "motion_unchanged_after_removal")

func _walks() -> Array:
	var results: Array = []
	for start: Vector3 in [Vector3(5, 0, -3), Vector3(7.5, 0, -2), Vector3(-5, 0, -4), Vector3(0, 0, -9)]:
		for k: int in 8:
			results.append(Fixture.walk(policy, start, Vector3(cos(TAU * k / 8.0), 0, sin(TAU * k / 8.0)), 30))
	return results

func _collision_state() -> Array:
	var state: Array = [FileAccess.get_sha256(fixture.shape_path), str(fixture.catalog).sha256_text()]
	for body: RID in owners:
		state.append([owners[body], PhysicsServer3D.body_get_state(body, PhysicsServer3D.BODY_STATE_TRANSFORM),
			PhysicsServer3D.body_get_collision_layer(body), PhysicsServer3D.body_get_shape_count(body)])
	return state
