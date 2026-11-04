extends SceneTree

func _initialize() -> void:
	call_deferred("_run")

func _expect(cond: bool, msg: String) -> void:
	if not cond:
		push_error("TEST_FAILED: " + msg)
		assert(false, msg)

func _run() -> void:
	if not ClassDB.class_exists("OVOrderedWorkers"):
		# If extension not pre-loaded into current project, attempt loading
		var ext_mgr = Engine.get_singleton("GDExtensionManager")
		if ext_mgr != null:
			ext_mgr.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")

	_expect(ClassDB.class_exists("OVOrderedWorkers"), "OVOrderedWorkers class registered")
	var workers1 = ClassDB.instantiate("OVOrderedWorkers")
	_expect(workers1 != null, "instance created")
	_expect(workers1.get_worker_count() == 1, "default worker count is 1")

	_expect(workers1.configure(4), "configure 4 workers succeeds")
	_expect(workers1.get_worker_count() == 4, "worker count is 4")

	_expect(not workers1.configure(0), "configure 0 workers rejected")
	_expect(not workers1.configure(65), "configure 65 workers rejected")

	var workers4 = ClassDB.instantiate("OVOrderedWorkers")
	workers4.configure(4)
	workers1.configure(1)

	# 1. Independent actors (different positions, far apart)
	var actors_independent: Array = [
		{
			"id": "actor_a",
			"position": Vector3(0, 0, 0),
			"velocity": Vector3.ZERO,
			"vertical_velocity": 0.0,
			"grounded": true,
			"static_grounded": true,
			"intent": Vector3(1, 0, 0),
			"jump": false
		},
		{
			"id": "actor_b",
			"position": Vector3(50, 0, 0),
			"velocity": Vector3.ZERO,
			"vertical_velocity": 0.0,
			"grounded": true,
			"static_grounded": true,
			"intent": Vector3(0, 0, 1),
			"jump": false
		}
	]

	var res1_indep: Array = workers1.step_interaction_groups(actors_independent, 0.032)
	_expect(workers1.get_last_group_count() == 2, "independent actors partitioned into 2 groups")
	var res4_indep: Array = workers4.step_interaction_groups(actors_independent, 0.032)
	_expect(workers4.get_last_group_count() == 2, "workers4 partitioned into 2 groups")

	_expect(res1_indep.size() == 2, "2 results returned")
	_expect(res4_indep.size() == 2, "2 results returned")
	for i in range(2):
		var a1 = res1_indep[i]
		var a4 = res4_indep[i]
		_expect(a1["ok"] == true and a4["ok"] == true, "steps succeeded")
		_expect(a1["position"].is_equal_approx(a4["position"]), "positions match between 1 and 4 workers")
		_expect(a1["velocity"].is_equal_approx(a4["velocity"]), "velocities match between 1 and 4 workers")

	# 2. Interacting actors (close together in the same group)
	var actors_interacting: Array = [
		{
			"id": "lead",
			"position": Vector3(0, 0, 0),
			"velocity": Vector3.ZERO,
			"vertical_velocity": 0.0,
			"grounded": true,
			"static_grounded": true,
			"intent": Vector3(2, 0, 0),
			"jump": false
		},
		{
			"id": "chaser",
			"position": Vector3(0.5, 0, 0),
			"velocity": Vector3.ZERO,
			"vertical_velocity": 0.0,
			"grounded": true,
			"static_grounded": true,
			"intent": Vector3(1, 0, 0),
			"jump": false
		}
	]

	var res1_inter: Array = workers1.step_interaction_groups(actors_interacting, 0.032)
	_expect(workers1.get_last_group_count() == 1, "interacting actors grouped into 1 group")
	var res4_inter: Array = workers4.step_interaction_groups(actors_interacting, 0.032)
	_expect(workers4.get_last_group_count() == 1, "interacting actors grouped into 1 group")

	for i in range(2):
		var a1 = res1_inter[i]
		var a4 = res4_inter[i]
		_expect(a1["ok"] == true and a4["ok"] == true, "interacting steps succeeded")
		_expect(a1["position"].is_equal_approx(a4["position"]), "interacting positions match exactly")
		_expect(a1["velocity"].is_equal_approx(a4["velocity"]), "interacting velocities match exactly")

	print("NATIVE_ORDERED_WORKERS_OK")
	quit(0)
