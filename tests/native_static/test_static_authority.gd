extends SceneTree
var failures: Array[String] = []
func _initialize() -> void: call_deferred("_run")
func _run() -> void:
    for native_class_name: String in ["OVStaticHullQueries", "OVStaticWorldPolicy", "OVStaticObjectBoxes"]:
        if not ClassDB.class_exists(native_class_name): failures.append("missing native class: " + native_class_name)
    var bs: Script = load("res://tests/native_static/reference/static_object_boxes.gd")
    var ps: Script = load("res://tests/native_static/reference/static_world_policy.gd")
    if bs == null or ps == null: failures.append("static references failed to load")
    if failures.is_empty():
        _constants(bs, ps)
        _boxes(bs)
        _policy(ps)
        await _compare_physics()
    if failures.is_empty():
        print("NATIVE_STATIC_AUTHORITY_OK rotated+degenerate boxes, bounds+floor+walkable+steep policy, hull ray+sweep")
        quit(0)
        return
    for failure: String in failures: push_error(failure)
    quit(1)
func _constants(box_script: Script, policy_script: Script) -> void:
    var ref_hull: Dictionary = load("res://tests/native_static/reference/static_hull_queries.gd").get_script_constant_map()
    var native_hull: Dictionary = ClassDB.class_call_static("OVStaticHullQueries", "constants")
    for key: String in ["BODY_BOTTOM", "BODY_TOP", "BODY_RADIUS"]:
        _expect(native_hull.get(key) == ref_hull.get(key), "hull constant lost precision: " + key)
    var ref_policy: Dictionary = policy_script.get_script_constant_map()
    var native_policy: Dictionary = ClassDB.class_call_static("OVStaticWorldPolicy", "constants")
    for key: String in ["WORLD_HORIZONTAL_LIMIT", "WORLD_MIN_Y", "WORLD_MAX_Y", "MAX_STEP_HEIGHT", "MAX_WALKABLE_SLOPE_DEGREES", "GROUND_SNAP_DISTANCE", "SPAWN_SETTLE_HEADROOM"]:
        _expect(native_policy.get(key) == ref_policy.get(key), "policy constant lost precision: " + key)

func _compare_physics() -> void:
    var world := Node3D.new()
    root.add_child(world)
    var floor := _static_box(world, "Floor", Vector3(0,-0.1,0), Vector3(20,0.2,20))
    var wall := _static_box(world, "Wall", Vector3(2,1,0), Vector3(0.2,2,4))
    await physics_frame
    await physics_frame
    var hulls: Object = ClassDB.instantiate("OVStaticHullQueries")
    _expect(hulls.configure(world.get_world_3d().space, {floor.get_rid():"floor", wall.get_rid():"wall"}), "hull query configuration failed")
    var floor_hit: Dictionary = hulls.top_below(0.0,0.0,0.0)
    _expect(not floor_hit.is_empty() and floor_hit.get("object_id","") == "floor" and floor_hit.get("y") == 0.0, "interior hull ray did not return mapped floor surface: " + str(floor_hit))
    _expect(hulls.penetration(Vector3(0,0,0)).is_empty(), "hull body falsely penetrated on free floor point")
    _expect(hulls.sweep(Vector3(0,0,0),Vector3(1,0,0)).is_empty(), "clear hull sweep was blocked")
    _expect(hulls.sweep(Vector3(0,0,0),Vector3(4,0,0)) == "wall", "hull sweep did not return mapped wall identity")
    world.queue_free()

func _static_box(parent: Node3D, name: String, position: Vector3, size: Vector3) -> StaticBody3D:
    var body := StaticBody3D.new()
    body.name = name
    body.position = position
    var shape_node := CollisionShape3D.new()
    var shape := BoxShape3D.new()
    shape.size = size
    shape_node.shape = shape
    body.add_child(shape_node)
    parent.add_child(body)
    return body

func _boxes(script: Script) -> void:
    var objects: Array = [_box("rotated",[0,0,0],[0,1,0,PI/4],[1,1,1]), _box("degenerate",[10,0,0],[0,0,0,0],[0,1,1]), _box("first",[32,0,0],[0,0,0,0],[1,1,1]), _box("second",[32,0,0],[0,0,0,0],[1,1,1])]
    objects.append({"object_id":"interior", "class":"InteriorInstance", "collision_profile":"solid", "bounds":{"space":"asset_local", "godot_min":[-1,-1,-1], "godot_max":[1,1,1]}, "transform":{"position":[0,0,0]}})
    var doc := {"objects":objects}
    var ref = script.new(doc)
    var native: Object = ClassDB.instantiate("OVStaticObjectBoxes")
    _expect(native.configure(doc), "box configure failed")
    _expect(ref.stats == native.get_stats(), "box counters differ")
    _expect(ref.colliders.size() == native.get_colliders().size(), "collider count differs")
    for p: Vector3 in [Vector3(0,0,1.2),Vector3(0,0,1.4),Vector3(32,0,0),Vector3(32.8,0,0),Vector3(-16,0,0)]:
        _expect(ref.collision_at(p) == native.collision_at(p), "collision mismatch at " + str(p))
func _box(id: String, pos: Array, rot: Array, scale: Array) -> Dictionary:
    return {"object_id":id,"class":"StaticShape","collision_profile":"solid","bounds":{"space":"asset_local","godot_min":[-1,-0.5,-1],"godot_max":[1,0.5,1]},"transform":{"position":pos,"rotation":rot,"scale":scale}}
func _policy(script: Script) -> void:
    var heights := PackedFloat32Array([0,0,0,0,0,0,0,0,0])
    var dims := Vector2i(3,3)
    var org := Vector2(-1,-1)
    var rt = load("res://tests/native_static/reference/source_terrain_samples.gd").new(heights,dims,org,2.0)
    var nt: Object = ClassDB.instantiate("OVSourceTerrainSamples")
    _expect(nt.bind(heights,dims,org,2.0), "terrain fixture setup failed")
    var ref = script.new(rt)
    var native: Object = ClassDB.instantiate("OVStaticWorldPolicy")
    _expect(native.configure(nt), "policy configure failed")
    var rh = load("res://tests/native_static/reference/static_hull_queries.gd").new(RID(),{})
    var nh: Object = ClassDB.instantiate("OVStaticHullQueries")
    nh.configure(RID(),{})
    var rb = load("res://tests/native_static/reference/static_object_boxes.gd").new({"objects":[]})
    var nb: Object = ClassDB.instantiate("OVStaticObjectBoxes")
    nb.configure({"objects":[]})
    ref.hulls = rh; ref.boxes = rb
    native.bind_hulls(nh); native.bind_boxes(nb)
    for c: Array in [[Vector3(0,0,0),Vector3.ZERO,true],[Vector3(2040,0,0),Vector3(0.5,0,0),true],[Vector3(0,0,0),Vector3(0,0.6,0),false],[Vector3(0,0,0),Vector3(0,0,-0.5),true],[Vector3(NAN,0,0),Vector3.ZERO,true]]:
        var expected: Dictionary = ref.validate_motion(c[0],c[1],c[2])
        var actual: Dictionary = native.validate_motion(c[0],c[1],c[2])
        _expect(_same(expected,actual), "movement mismatch " + str(c))
    _expect(native.validate_motion(Vector3(0,0,0),Vector3.ZERO).get("floor_y") == 0.0, "flat floor policy did not retain exact terrain floor")
    _check_terrain_profile(script, [0,1,2,0,1,2,0,1,2], Vector3(0,0,0), "walkable ramp")
    _check_terrain_profile(script, [0,4,8,0,4,8,0,4,8], Vector3(0,0,0), "steep ramp")
    for p: Vector3 in [Vector3(-2040,0,2040),Vector3(2040.1,0,0),Vector3(0,-0.01,0),Vector3(0,2048.1,0),Vector3(INF,0,0)]:
        _expect(ref.within_bounds(p) == native.within_bounds(p), "bounds mismatch " + str(p))
func _check_terrain_profile(script: Script, samples: Array, start: Vector3, label: String) -> void:
    var heights := PackedFloat32Array(samples)
    var dims := Vector2i(3,3)
    var org := Vector2(-1,-1)
    var rt = load("res://tests/native_static/reference/source_terrain_samples.gd").new(heights,dims,org,2.0)
    var nt: Object = ClassDB.instantiate("OVSourceTerrainSamples")
    _expect(nt.bind(heights,dims,org,2.0), label + " native terrain failed to bind")
    var ref = script.new(rt)
    var native: Object = ClassDB.instantiate("OVStaticWorldPolicy")
    native.configure(nt)
    var rh = load("res://tests/native_static/reference/static_hull_queries.gd").new(RID(),{})
    var nh: Object = ClassDB.instantiate("OVStaticHullQueries")
    nh.configure(RID(),{})
    var rb = load("res://tests/native_static/reference/static_object_boxes.gd").new({"objects":[]})
    var nb: Object = ClassDB.instantiate("OVStaticObjectBoxes")
    nb.configure({"objects":[]})
    ref.hulls = rh; ref.boxes = rb
    native.bind_hulls(nh); native.bind_boxes(nb)
    var expected: Dictionary = ref.validate_motion(start,Vector3(1,0,0),true)
    var actual: Dictionary = native.validate_motion(start,Vector3(1,0,0),true)
    _expect(_same(expected,actual), label + " source/native results differ: " + str(expected) + " / " + str(actual))
    if label == "walkable ramp":
        _expect(actual.get("ok",false) and actual.get("floor_y") == 1.0, "walkable ramp should settle at exact 1.0m terrain height")
    else:
        _expect(not actual.get("ok",true) and actual.get("error","") == "terrain_step_exceeded", "steep ramp should reject excessive terrain rise")

func _same(a: Dictionary,b: Dictionary) -> bool:
    if a.size() != b.size(): return false
    for k: Variant in a:
        if not b.has(k): return false
        if a[k] != b[k]: return false
    return true
func _expect(ok: bool,msg: String) -> void:
    if not ok: failures.append(msg)
