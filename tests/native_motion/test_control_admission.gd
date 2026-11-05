extends SceneTree
const SourceIngress = preload("res://tests/reference/motion/motion_ingress.gd")
const SourceTimeline = preload("res://tests/reference/motion/control_timeline.gd")
const SourceStatic = preload("res://tests/reference/motion/static_motion.gd")
var failures: int = 0
var checks: int = 0
func _initialize() -> void:
	var source: RefCounted = SourceIngress.new()
	var native: RefCounted = ClassDB.instantiate("OVMotionIngress")
	for batch: int in 5:
		var steps: Array = []
		for index: int in 3:
			steps.append({"seconds": [0.003, 0.032, 0.005][index], "move": [0.5, -0.25], "look": [0.1, 0.2], "jump": index == 1, "sprint": false})
		var body: Dictionary = {"sequence": batch + 1, "steps": steps}
		_check(source.admit(body) == native.admit(body), "admission exact")
		_check(source.admit(body) == native.admit(body), "stale exact")
		for seconds: float in [0.001, 0.013, 0.032]:
			_check(source.consume(seconds) == native.consume(seconds), "consumed prefix exact")
			_check(source.cursor() == native.cursor(), "cursor exact")
			_check(source.held_jump() == native.held_jump(), "jump edge exact")
			_check(source.queued_seconds == native.queued_seconds, "remaining credit exact")
	for body: Dictionary in [{}, {"sequence": NAN}, {"sequence": 20, "steps": []}, {"sequence": 20, "steps": [{"seconds": 1.0}]}, {"sequence": 20, "steps": [{"seconds": 0.032, "move": [1,1], "look": [0,0]}]}]:
		_check(source.admit(body) == native.admit(body), "rejection exact")
	_check_per_axis_envelope()
	var commands_a: Array = [{"seconds":0.003,"jump":true}, {"seconds":0.029,"jump":false,"batch_end":true}]
	var commands_b: Array = [{"seconds":0.003000000001,"jump":true},{"seconds":0.028999999999,"jump":false}]
	var streams: Dictionary = {"b":commands_b,"a":commands_a}
	var timeline: RefCounted = ClassDB.instantiate("OVControlTimeline")
	_check(SourceTimeline.partition(streams,0.032) == timeline.partition(streams,0.032), "distinct timeline boundaries exact")
	var static_motion: RefCounted = ClassDB.instantiate("OVStaticMotion")
	_check(SourceStatic.resolve(Vector3.ZERO, Vector3(1,2,3), false, _slide) == static_motion.resolve(Vector3.ZERO, Vector3(1,2,3), false, _slide), "static Y X Z query order exact")
	print(JSON.stringify({"checks":checks,"failures":failures,"ok":failures==0}))
	if failures == 0:
		print("NATIVE_CONTROL_ADMISSION_OK")
	quit(0 if failures == 0 else 1)
func _check_per_axis_envelope() -> void:
	# The envelope is per axis (like the original Move x/y), so a keyboard diagonal of length 1.414 is valid.
	for move: Array in [[1.0, 1.0], [-1.0, 1.0], [1.0, -1.0], [-1.0, -1.0], [1.0, 0.0]]:
		var native: RefCounted = ClassDB.instantiate("OVMotionIngress")
		var source: RefCounted = SourceIngress.new()
		var body: Dictionary = {"sequence": 1, "steps": [{"seconds": 0.032, "move": move, "look": [0.0, 0.0], "jump": false, "sprint": false}]}
		var result: Dictionary = native.admit(body)
		_check(result.get("ok", false) and source.admit(body) == result, "diagonal %s admitted" % [move])
		var consumed: Array = native.consume(0.032)
		_check(not consumed.is_empty() and consumed[0].get("move") == Vector2(move[0], move[1]), "diagonal %s keeps both axes" % [move])
	for bad: Array in [[1.0001, 0.0], [0.0, -1.0001], [1.0, 1.0001], [NAN, 0.0], [0.0, INF], [-INF, 0.0]]:
		var native: RefCounted = ClassDB.instantiate("OVMotionIngress")
		var source: RefCounted = SourceIngress.new()
		var body: Dictionary = {"sequence": 1, "steps": [{"seconds": 0.032, "move": bad, "look": [0.0, 0.0], "jump": false, "sprint": false}]}
		var result: Dictionary = native.admit(body)
		_check(not result.get("ok", true) and result.get("error") == "input_non_finite_or_out_of_range" and source.admit(body) == result, "move %s rejected per axis" % [bad])

func _slide(origin: Vector3, displacement: Vector3, grounded: bool) -> Dictionary:
	if displacement.x != 0.0 and displacement.z != 0.0:
		return {"ok":false,"error":"static_object_collision"}
	return {"ok":true,"position":origin+displacement,"grounded":grounded}
func _check(ok: bool, label: String) -> void:
	checks += 1
	if not ok:
		failures += 1
		push_error(label)
