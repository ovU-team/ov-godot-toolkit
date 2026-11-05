extends SceneTree
## Movement cost on Hub2012's real collider set, authority form (one
## OVInteriorPhysicsWorld with every interior hull and static mesh; see
## hub_world.gd). Prints BENCH lines (µs): one static query, one avatar's
## advance_move tick and 64 avatars' OVWorldMovementStep.advance tick on flat
## terrain, a slope and the waterfall-chute rock; then authority ticks for
## 64 and 256 avatars (BENCH_COUNTS=a,b,... to change) in an average case
## (half walking, half idle, spread over open terrain) and a worst case (all
## walking into a different static mesh). BENCH_SCALING_ONLY=1 skips the
## scenarios, BENCH_CASE=worst skips the average case, BENCH_LABEL tags lines.
##
##   godot --headless --path <project> -s res://tests/native_static/hub2012/contact_bench.gd
const HubWorld = preload("res://tests/native_static/hub2012/hub_world.gd")
const TICK: float = 0.032
const ROCK: Vector3 = Vector3(-112.49, 1114.55, -267.79)

var hub: RefCounted
var rng: RandomNumberGenerator = RandomNumberGenerator.new()

func _initialize() -> void:
	_run.call_deferred()

func state_at(position: Vector3, velocity: Vector3 = Vector3.ZERO) -> Object:
	var s: Object = ClassDB.instantiate("OVMotionState")
	s.call("set_position", position)
	s.call("set_velocity", Vector3(velocity.x, 0, velocity.z))
	s.call("set_vertical_velocity", velocity.y)
	return s

func ground(x: float, z: float, top: float) -> Vector3:
	var f: Dictionary = hub.authority.call("floor_at", x, z, top, top, false)
	return Vector3(x, float(f.get("y", NAN)), z) if f.get("ok", false) else Vector3(NAN, NAN, NAN)

## Median of `runs` averages of µs per advance_move tick over `ticks` ticks.
func one_avatar(start: Vector3, v0: Vector3, yaw: float, ticks: int, runs: int) -> Dictionary:
	var q: Callable = Callable(hub.authority, "validate_motion")
	var samples: Array = []
	var errors: int = 0
	var path: Array = []
	for r: int in runs:
		var step: Object = ClassDB.instantiate("OVMovementStep")
		var state: Object = state_at(start, v0)
		var spent: int = 0
		for n: int in ticks:
			var t0: int = Time.get_ticks_usec()
			var out: Dictionary = step.call("advance_move", state, Vector2(0, 1), yaw, false, TICK, [], q)
			spent += Time.get_ticks_usec() - t0
			if out.get("ok", false):
				state = out["state"]
			elif r == 0:
				errors += 1
			if r == 0:
				path.append(state.call("get_position"))
		samples.append(float(spent) / ticks)
	samples.sort()
	return {"us_per_tick": samples[samples.size() / 2], "rejected_ticks": errors, "path": path}

## µs per validate_motion call of one tick's run displacement at each path point.
func query_cost(path: Array, yaw: float) -> float:
	var d: Vector3 = Vector3(-sin(yaw), 0, -cos(yaw)) * 0.192
	var t0: int = Time.get_ticks_usec()
	var calls: int = 0
	for rep: int in 5:
		for p: Vector3 in path:
			hub.authority.call("validate_motion", p, d, true)
			calls += 1
	return float(Time.get_ticks_usec() - t0) / calls

## µs per OVWorldMovementStep.advance tick for the given actors, after `warm` ticks.
func many(starts: Array, moves: Array, yaws: Array, warm: int, ticks: int) -> Dictionary:
	var states: Dictionary = {}
	var queries: Dictionary = {}
	var commands: Dictionary = {}
	var q: Callable = Callable(hub.authority, "validate_motion")
	for i: int in starts.size():
		var id: String = "p%04d" % i
		states[id] = state_at(starts[i])
		queries[id] = q
		commands[id] = {"interval_start": true, "interval_seconds": TICK, "move": moves[i], "yaw": yaws[i], "jump": false}
	var spent: int = 0
	var measured: int = 0
	var rejected: int = 0
	var mem0: int = OS.get_static_memory_usage()
	var peak: int = 0
	for n: int in warm + ticks:
		var t0: int = Time.get_ticks_usec()
		var out: Dictionary = OVWorldMovementStep.advance(states, commands, queries, TICK, {})
		var dt: int = Time.get_ticks_usec() - t0
		peak = maxi(peak, OS.get_static_memory_usage() - mem0)
		if not out.get("ok", false):
			if rejected == 0 and OS.get_environment("BENCH_DEBUG") != "":
				print("BENCH reject ", out.get("error"), " ", out.get("object_id", ""))
			rejected += 1
		else:
			states = out["states"]
		if n >= warm:
			spent += dt
			measured += 1
	var blocked: int = 0
	var moving: int = 0
	for i: int in starts.size():
		var id: String = "p%04d" % i
		var p: Vector3 = states[id].call("get_position")
		if moves[i] != Vector2.ZERO:
			moving += 1
			var r: Dictionary = hub.authority.call("validate_motion", p, Vector3(-sin(yaws[i]), 0, -cos(yaws[i])) * 0.192, true)
			if not r.get("ok", false):
				blocked += 1
	var per_tick: float = float(spent) / maxi(measured, 1)
	return {"n": starts.size(), "us_per_tick": per_tick, "us_per_avatar": per_tick / starts.size(), "rejected_ticks": rejected,
		"moving": moving, "blocked_at_end": blocked, "state_bytes_per_avatar_peak": float(peak) / starts.size()}

## `count` valid standing points on a `spacing` grid around `centre`, nearest first.
func grid(centre: Vector3, count: int, spacing: float) -> Array:
	var cells: Array = []
	for i: int in range(-20, 21):
		for j: int in range(-20, 21):
			cells.append(Vector2i(i, j))
	cells.sort_custom(func(a: Vector2i, b: Vector2i) -> bool: return a.length_squared() < b.length_squared() or (a.length_squared() == b.length_squared() and (a.x < b.x or (a.x == b.x and a.y < b.y))))
	var out: Array = []
	for cell: Vector2i in cells:
		if out.size() >= count:
			break
		var g: Vector3 = ground(centre.x + cell.x * spacing, centre.z + cell.y * spacing, centre.y + 3.0)
		if g.is_finite() and valid(g):
			out.append(g)
	return out

func valid(p: Vector3) -> bool:
	return str(hub.authority_hulls.call("penetration", p)) == "" and bool(hub.authority.call("validate_motion", p, Vector3.ZERO, true).get("ok", false)) \
		and bool(hub.authority.call("validate_motion", p, Vector3(0, -0.001, 0), false).get("ok", false))

## Sum over actors of advancing each alone (no player pairs), µs per tick.
func alone(starts: Array, moves: Array, yaws: Array, ticks: int) -> float:
	var q: Callable = Callable(hub.authority, "validate_motion")
	var spent: int = 0
	for i: int in starts.size():
		var states: Dictionary = {"a": state_at(starts[i])}
		var commands: Dictionary = {"a": {"interval_start": true, "interval_seconds": TICK, "move": moves[i], "yaw": yaws[i], "jump": false}}
		for n: int in ticks:
			var t0: int = Time.get_ticks_usec()
			var out: Dictionary = OVWorldMovementStep.advance(states, commands, {"a": q}, TICK, {})
			spent += Time.get_ticks_usec() - t0
			if out.get("ok", false):
				states = out["states"]
	return float(spent) / ticks

## Open terrain points (finite floor, nothing within the body) spread over the world.
func open_points(count: int) -> Array:
	var out: Array = []
	while out.size() < count:
		var x: float = rng.randf_range(-1000, 1000)
		var z: float = rng.randf_range(-1000, 1000)
		var t: float = hub.samples.call("height_at", x, z)
		if not is_finite(t):
			continue
		var p: Vector3 = ground(x, z, t + 0.5)
		if p.is_finite() and valid(p):
			out.append(p)
	return out

## Starts 1.5 m outside a static mesh's bounds, facing its centre, one per avatar,
## cycling over Hub2012's source meshes.
func blocked_points(count: int) -> Array:
	var ids: Array = []
	for oid: String in hub.cat["objects"]:
		var o: Dictionary = hub.cat["objects"][oid]
		if str(o.get("collision_profile", "")) == "source" and not str(o["class"]).contains("Interior"):
			ids.append(oid)
	ids.sort()
	var out: Array = []
	var i: int = 0
	var tries: int = 0
	while out.size() < count and tries < count * 40:
		tries += 1
		var o: Dictionary = hub.cat["objects"][ids[i % ids.size()]]
		i += 1
		var c: Array = o["transform"]["position"]
		var b: Dictionary = o["bounds"]
		var half: float = maxf(absf(float(b["godot_max"][0]) - float(b["godot_min"][0])), absf(float(b["godot_max"][2]) - float(b["godot_min"][2]))) * 0.5 * float(o["transform"]["scale"][0])
		var a: float = rng.randf_range(0, TAU)
		var x: float = float(c[0]) + cos(a) * (minf(half, 6.0) + 1.5)
		var z: float = float(c[2]) + sin(a) * (minf(half, 6.0) + 1.5)
		var t: float = hub.samples.call("height_at", x, z)
		if not is_finite(t):
			continue
		var p: Vector3 = ground(x, z, maxf(t, float(c[1])) + 0.5)
		if not p.is_finite() or not valid(p):
			continue
		var dir: Vector3 = Vector3(float(c[0]) - x, 0, float(c[2]) - z).normalized()
		out.append([p, atan2(-dir.x, -dir.z)])
	return out

func _run() -> void:
	rng.seed = 24
	hub = HubWorld.new()
	await hub.load_world(self)
	var label: String = OS.get_environment("BENCH_LABEL")
	var rock_yaw: float = atan2(-3.92, -4.14)
	var flat: Vector3 = Vector3.ZERO
	for p: Vector3 in open_points(200):
		var e: float = 0.0
		for d: Vector2 in [Vector2(1, 0), Vector2(0, 1), Vector2(-1, 0), Vector2(0, -1)]:
			e = maxf(e, absf(float(hub.samples.call("height_at", p.x + d.x, p.z + d.y)) - p.y))
		if e < 0.02:
			flat = p
			break
	var slope: Vector3 = ground(-120.0, -253.0, 1150.0)
	var scenarios: Array = [
		["flat", flat, Vector3.ZERO, 0.0],
		["slope", slope, Vector3.ZERO, PI * 0.5],
		["rock", ROCK, Vector3(3.92, -5.12, 4.14), rock_yaw],
		["rock_blocked", ROCK, Vector3(3.92, -5.12, 4.14), 7 * PI / 4.0],
	]
	for sc: Array in (scenarios if OS.get_environment("BENCH_SCALING_ONLY") == "" else []):
		var one: Dictionary = one_avatar(sc[1], sc[2], sc[3], 94, 5)
		var qc: float = query_cost(one["path"], sc[3])
		var starts: Array = grid(sc[1], 64, 1.0)
		var moves: Array = []
		var yaws: Array = []
		for i: int in 64:
			moves.append(Vector2(0, 1))
			yaws.append(sc[3])
		var m: Dictionary = many(starts, moves, yaws, 5, 30)
		print("BENCH %s %s query_us %.1f one_us %.1f one_rejected %d n64_us %.1f n64_us_per_avatar %.2f n64_rejected %d" % [label, sc[0], qc, one["us_per_tick"], one["rejected_ticks"], m["us_per_tick"], m["us_per_avatar"], m["rejected_ticks"]])
	var counts: Array = [64, 256]
	if OS.get_environment("BENCH_COUNTS") != "":
		counts = Array(OS.get_environment("BENCH_COUNTS").split(",", false)).map(func(c: String) -> int: return int(c))
	var only: String = OS.get_environment("BENCH_CASE")
	for n: int in counts:
		var pts: Array = open_points(n)
		var moves: Array = []
		var yaws: Array = []
		for i: int in n:
			moves.append(Vector2(0, 1) if i % 2 == 0 else Vector2.ZERO)
			yaws.append(rng.randf_range(0, TAU))
		var avg: Dictionary = {} if only == "worst" else many(pts, moves, yaws, 3, 10)
		if not avg.is_empty(): print("BENCH %s average n %d us_per_tick %.0f us_per_avatar %.1f rejected %d moving %d blocked %d peak_bytes_per_avatar %.0f" % [label, n, avg["us_per_tick"], avg["us_per_avatar"], avg["rejected_ticks"], avg["moving"], avg["blocked_at_end"], avg["state_bytes_per_avatar_peak"]])
		var wc: Array = blocked_points(n)
		var starts: Array = []
		var wmoves: Array = []
		var wyaws: Array = []
		for item: Array in wc:
			starts.append(item[0])
			wmoves.append(Vector2(0, 1))
			wyaws.append(item[1])
		var worst: Dictionary = many(starts, wmoves, wyaws, 12, 10)
		var solo: float = alone(starts, wmoves, wyaws, 22) if n <= 256 else NAN
		print("BENCH %s worst n %d us_per_tick %.0f us_per_avatar %.1f rejected %d moving %d blocked %d peak_bytes_per_avatar %.0f static_only_us_per_avatar %.1f" % [label, starts.size(), worst["us_per_tick"], worst["us_per_avatar"], worst["rejected_ticks"], worst["moving"], worst["blocked_at_end"], worst["state_bytes_per_avatar_peak"], solo / starts.size()])
	hub.world_owner.call("reset")
	quit(0)
