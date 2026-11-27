extends RefCounted
## Integrates one common control slice. The caller owns admission, world identity,
## and commit. Prepared own-command velocities survive foreign control cuts;
## returned states/cache are newly owned and rejected steps do not mutate input.
const MovementState = preload("movement_state.gd")
const Contacts = preload("player_contacts.gd")
const Group = preload("simultaneous_contacts.gd")
const StaticMotion = preload("static_motion.gd")
# Recovered onverse/server/scripts/playerData.cs:817,844,857,864,875-880.
# Integration/gravity: public MIT Torque3D Engine/source/T3D/player.cpp,
# Player::updateMove and Player::mGravity; not recovered Onverse engine code.
# Units are metres/seconds: Torque (x,y,z) maps to Godot (x,z,-y).
const RUN_ACCELERATION: float = 360.0 / 9.0
const AIR_CONTROL: float = 0.1
const AIR_ACCELERATION_SCALE: float = 0.3
const GRAVITY: float = 20.0
# Original jump impulse (2015 client Player::updateMove): impulse = jumpForce * jumpForceMod / mass
# (0x4954dc..0x4954f7), PlayerData defaults 0x48c40f..0x48c447 (ovNow datablocks.cs:766-772). A jump that
# canJump allows is refused above MAX_JUMP_SPEED (0x494bef..0x494c0a); its speed scale is 1 up to MIN_JUMP_SPEED, then
# falls linearly to 0 at MAX_JUMP_SPEED (0x494c10..0x494c27); the vertical factor is 0.25 * scale_z + 0.75
# (0x4954b6..0x4954d8). A command overrides them with "jump_force", "min_jump_speed", "max_jump_speed",
# "jump_force_mod" and "scale_z"; the jump surface normal is the ground probe's, default up.
const MASS: float = 9.0
const JUMP_FORCE: float = 85.0
const MIN_JUMP_SPEED: float = 500.0
const MAX_JUMP_SPEED: float = 1000.0
const JUMP_FORCE_MOD: float = 1.0
const SCALE_Z: float = 1.0
const FALL_CAP: float = INF
const RESIST_SPEED: float = 38.0
const MAX_RESIST_SPEED: float = 80.0
const RESIST_FACTOR: float = 1.0
# Default jump timing of the 2015 client, in movement calls (one call is one 32 ms tick):
# PlayerData jumpDelay (+0x2cc, constructor default 10 at 0x48c329), the canJump
# airborne limit 8 (0x48a139), and one jump per airborne run without power-ups. A command
# overrides them with "jump_delay_ticks", "jump_skip_contacts_max" and "jump_count".
const JUMP_DELAY_TICKS: int = 10
const JUMP_SKIP_CONTACTS_MAX: int = 8
const JUMP_COUNT: int = 1

static func advance(states: Dictionary, commands: Dictionary, queries: Dictionary, seconds: float, prepared: Dictionary, event_limit: int = -1) -> Dictionary:
	var cache: Dictionary = prepared.duplicate(true)
	var origins: Dictionary = {}
	var requests: Dictionary = {}
	var static_ground: Dictionary = {}
	for id: String in states:
		var state: MovementState = states[id]
		origins[id] = state.position
		var probe: Dictionary = queries[id].call(state.position, Vector3(0, -minf(0.001, maxf(0.0, state.position.y)), 0), false)
		if not probe.get("ok", false):
			return probe
		static_ground[id] = bool(probe.get("grounded", false)) and absf((probe["position"] as Vector3).y - state.position.y) <= 0.002 and state.vertical_velocity <= 0.0
	var rooted: Dictionary = _rooted(origins, static_ground)
	var jump_normals: Dictionary = {}
	for id: String in states:
		# The jump surface normal is the ground probe's, when it reports an upward one.
		var normal_probe: Dictionary = queries[id].call(states[id].position, Vector3(0, -minf(0.001, maxf(0.0, (states[id].position as Vector3).y)), 0), false)
		if normal_probe.get("normal", null) is Vector3 and bool(normal_probe.get("grounded", false)) and (normal_probe["normal"] as Vector3).y > 0.0:
			jump_normals[id] = normal_probe["normal"]
	var launched: Dictionary = {}
	var jump_counters: Dictionary = {}
	for id: String in states:
		var state: MovementState = states[id]
		var command: Dictionary = commands[id]
		launched[id] = false
		if bool(command["interval_start"]):
			var duration: float = float(command["interval_seconds"])
			var planar: Vector3 = Vector3(state.velocity.x, 0.0, state.velocity.z)
			var intent: Vector3 = command["intent"]
			var acceleration: Vector3 = Vector3(intent.x, 0.0, intent.z) - planar
			var acceleration_limit: float = RUN_ACCELERATION * duration
			if not bool(rooted[id]):
				acceleration *= AIR_CONTROL
				acceleration_limit *= AIR_ACCELERATION_SCALE
			planar += acceleration.limit_length(acceleration_limit)
			var vy: float = state.vertical_velocity
			var above_max_speed: bool = vy > float(command.get("max_jump_speed", MAX_JUMP_SPEED)) # tested only after canJump: 0x494bef..0x494c0a
			var jump: Dictionary = jump_tick(state, bool(command["jump"]), bool(rooted[id]), int(command.get("jump_delay_ticks", JUMP_DELAY_TICKS)), int(command.get("jump_skip_contacts_max", JUMP_SKIP_CONTACTS_MAX)), int(command.get("jump_count", JUMP_COUNT)), above_max_speed)
			jump_counters[id] = jump
			if bool(jump["launched"]):
				var min_speed: float = float(command.get("min_jump_speed", MIN_JUMP_SPEED))
				var max_speed: float = float(command.get("max_jump_speed", MAX_JUMP_SPEED))
				var speed_scale: float = 1.0 if vy <= min_speed else 1.0 - (vy - min_speed) / (max_speed - min_speed) # 0x494c10..0x494c27
				var impulse: float = float(command.get("jump_force", JUMP_FORCE)) * float(command.get("jump_force_mod", JUMP_FORCE_MOD)) / MASS # 0x4954dc..0x4954f7
				var vertical_factor: float = 0.25 * float(command.get("scale_z", SCALE_Z)) + 0.75 # 0x4954b6..0x4954d8
				var mid_air: bool = bool(jump["mid_air"]) # presses > 0 (0x4955fe), then contact_timer != 0 (0x49560a)
				var normal: Vector3 = Vector3.UP if mid_air else (jump_normals.get(id, Vector3.UP) as Vector3)
				var base: float = vy
				if mid_air:
					base = maxf(base, 0.0)
				base = maxf(base - float(command.get("gravity", GRAVITY)) * duration, -float(command.get("max_fall_speed", FALL_CAP))) # one sum with the jump (0x494566..0x494591)
				vy = base + normal.y * impulse * speed_scale * vertical_factor
				if not mid_air:
					# Horizontal part only when moving into the slope normal (0x495953..0x495977).
					var flat: Vector3 = Vector3(intent.x, 0.0, intent.z)
					if flat.length() > 0.0:
						var direction: Vector3 = flat.normalized()
						var dot: float = direction.x * normal.x + direction.z * normal.z
						if dot > 0.0:
							planar += direction * dot * impulse # before drag (0x495bc5..0x495bef)
				launched[id] = true
				static_ground[id] = false
			elif bool(static_ground[id]):
				vy = 0.0
			else:
				vy = maxf(vy - float(command.get("gravity", GRAVITY)) * duration, -float(command.get("max_fall_speed", FALL_CAP)))
			var horizontal_speed: float = planar.length()
			if horizontal_speed > RESIST_SPEED: # 0x495c11..0x495cad
				var capped: float = minf(horizontal_speed, MAX_RESIST_SPEED)
				planar *= (capped - RESIST_FACTOR * duration * (capped - RESIST_SPEED)) / horizontal_speed
			if vy > RESIST_SPEED: # 0x495cb7..0x495d07
				vy = minf(vy, MAX_RESIST_SPEED)
				vy -= RESIST_FACTOR * duration * (vy - RESIST_SPEED)
			cache[id] = Vector3(planar.x, vy, planar.z)
		requests[id] = cache[id]
	var certify: Callable = func(segment_positions: Dictionary, velocities: Dictionary, duration: float) -> Dictionary:
		var approved: Dictionary = velocities.duplicate()
		var static_event: float = duration
		for id: String in segment_positions:
			var from: Vector3 = segment_positions[id]
			var motion: Vector3 = velocities[id] * duration
			if from.y + motion.y < 0.0:
				if from.y > 0.0:
					static_event = minf(static_event, -from.y / (velocities[id] as Vector3).y)
				motion.y = -from.y
			var query: Callable = queries[id]
			var result: Dictionary = StaticMotion.resolve(from, motion, bool(static_ground[id]), query)
			if not result.get("ok", false):
				return result
			var target: Vector3 = result["position"]
			var tolerance: float = Contacts.contact_tolerance(from, target)
			if bool(result.get("grounded", false)) and not bool(static_ground[id]) and motion.y < 0.0 and target.y > from.y + motion.y + tolerance and from.y > target.y + tolerance:
				static_event = minf(static_event, (target.y - from.y) / (velocities[id] as Vector3).y)
			if target.distance_to(from + (velocities[id] as Vector3) * duration) > tolerance:
				var direct: Dictionary = query.call(from, target - from, bool(static_ground[id]))
				if not direct.get("ok", false) or (direct["position"] as Vector3).distance_to(target) > tolerance:
					return {"ok": false, "error": "static_segment_non_linear"}
				approved[id] = (target - from) / duration
		if static_event < duration:
			return {"ok": true, "velocities": velocities, "seconds": static_event}
		return {"ok": true, "velocities": approved, "seconds": duration}
	var solved: Dictionary = Group.advance(origins, requests, seconds, event_limit, certify)
	if not solved["ok"]:
		return solved
	var positions: Dictionary = solved["positions"]
	for id: String in states:
		var probe: Dictionary = queries[id].call(positions[id], Vector3(0, -minf(0.001, maxf(0.0, (positions[id] as Vector3).y)), 0), false)
		if not probe.get("ok", false):
			return probe
		static_ground[id] = bool(probe.get("grounded", false)) and absf((probe["position"] as Vector3).y - (positions[id] as Vector3).y) <= 0.002 and ((requests[id] as Vector3).y <= 0.0 or (solved["velocities"][id] as Vector3).y <= 0.0)
	rooted = _rooted(positions, static_ground)
	var next_states: Dictionary = {}
	var support_ids: Dictionary = {}
	for id: String in states:
		var next: MovementState = MovementState.new()
		next.position = positions[id]
		next.velocity = (next.position - (origins[id] as Vector3)) / seconds
		next.static_grounded = static_ground[id]
		var candidates: Dictionary = {}
		for other: String in states:
			if other != id and bool(rooted[other]):
				candidates[other] = positions[other]
		var support: String = Contacts.select_support(next.position, candidates, str(commands[id].get("prior_support", "")))
		next.player_grounded = not support.is_empty() and (solved["velocities"][id] as Vector3).y <= 0.0
		next.grounded = next.static_grounded or next.player_grounded
		var ascent_cancelled: bool = solved["ascent_blocked"].has(id) or ((requests[id] as Vector3).y > 0.0 and (solved["velocities"][id] as Vector3).y < (requests[id] as Vector3).y)
		if ascent_cancelled:
			for other: String in states:
				if other != id and not Contacts.select_support(positions[other], {id: next.position}, "").is_empty():
					next.ceiling = true
			var head: Dictionary = queries[id].call(next.position, Vector3(0, 0.001, 0), false)
			if not head.get("ok", false):
				if head.get("error") != "static_object_collision":
					return head
				next.ceiling = true
			else:
				next.ceiling = next.ceiling or (head["position"] as Vector3).y < next.position.y + 0.001 - Contacts.EPSILON
		next.vertical_velocity = 0.0 if next.grounded or next.ceiling else (solved["velocities"][id] as Vector3).y
		if ascent_cancelled:
			var velocity: Vector3 = cache[id]
			velocity.y = 0.0
			cache[id] = velocity
		var counters: Dictionary = jump_counters.get(id, {})
		var prior: MovementState = states[id]
		next.jump_delay = int(counters.get("delay", prior.jump_delay))
		next.jump_since_contact = int(counters.get("since_contact", prior.jump_since_contact))
		next.jump_presses = int(counters.get("presses", prior.jump_presses))
		next.jump_contact_timer = int(counters.get("contact_timer", prior.jump_contact_timer))
		next.contact_time = (states[id] as MovementState).contact_time
		next.support_session_id = support if next.player_grounded else ""
		next_states[id] = next
		support_ids[id] = support if next.player_grounded else ""
	return {"ok": true, "states": next_states, "prepared": cache, "support_ids": support_ids, "launched": launched, "events": solved["events"], "impact_velocities": requests}

## One call of the 2015 jump rule (Player::updateMove) for an actor whose
## contact (rooted) is both the run and the jump surface; `held` is the jump key
## this call. Returns the next counters, whether the jump launches and whether it takes the
## mid-air branch. Water, mounts and energy are not modelled. delay_ticks, skip_max and count are the
## jump parameters (PlayerData jumpDelay, the canJump limit, jumps per airborne run). With the key held
## and canJump passing (0x494bbf, 0x494be2), `above_max_speed` (vertical velocity above maxJumpSpeed,
## 0x494bef..0x494c0a) refuses the jump and ends the call: the counter block is skipped
## (0x494c0a -> 0x495b47). When the key or canJump fails the block runs at any speed (0x495ae2).
static func jump_tick(state: MovementState, held: bool, contact: bool, delay_ticks: int = JUMP_DELAY_TICKS, skip_max: int = JUMP_SKIP_CONTACTS_MAX, count: int = JUMP_COUNT, above_max_speed: bool = false) -> Dictionary:
	var jumps: int = maxi(count, 1)
	var delay: int = state.jump_delay
	var since_contact: int = state.jump_since_contact
	var presses: int = state.jump_presses
	var contact_timer: int = state.jump_contact_timer
	# Run-surface timer first (0x4946ea on contact, 0x494b5a and 0x494b82 airborne).
	if contact:
		contact_timer = 0
	else:
		contact_timer += 1 # 0x494b5a
		if presses == 0 and not held:
			presses = 1 # 0x494b77..0x494b82: the constant 1
	var mid_air: bool = presses > 0 and contact_timer != 0 # 0x4955fe, 0x49560a
	# canJump (0x48a12f): a ground jump inside the edge grace, or an air jump
	# after a release, once the delay has passed in airborne ticks.
	var may_ground_jump: bool = delay == 0 and since_contact < skip_max
	var may_air_jump: bool = presses != 0 and presses % 2 == 0 and presses < 2 * jumps and since_contact - skip_max >= delay
	var launched: bool = held and (may_ground_jump or may_air_jump)
	if launched and above_max_speed:
		# 0x494bef..0x494c0a -> 0x495b47: refused, the counter block 0x495ae2..0x495b45 is skipped.
		return {"launched": false, "mid_air": false, "delay": delay, "since_contact": since_contact, "presses": presses, "contact_timer": contact_timer}
	if launched:
		# 0x4959a5..0x4959cb; no other counter changes on a jump tick.
		delay = delay_ticks
		since_contact = skip_max
		presses += 1
	elif contact:
		# 0x495ae6..0x495b05
		if delay > 0:
			delay -= 1
		since_contact = 0
		presses = 0
	else:
		# 0x495b28, then a release makes an odd count even (0x495b2e..0x495b3f).
		since_contact += 1
		if presses % 2 == 1 and not held:
			presses += 1
	return {"launched": launched, "mid_air": mid_air, "delay": delay, "since_contact": since_contact, "presses": presses, "contact_timer": contact_timer}

static func _rooted(positions: Dictionary, static_ground: Dictionary) -> Dictionary:
	var rooted: Dictionary = static_ground.duplicate()
	for _pass: int in positions.size():
		var prior: Dictionary = rooted.duplicate()
		for id: String in positions:
			if bool(prior[id]):
				continue
			var candidates: Dictionary = {}
			for other: String in positions:
				if other != id and bool(prior[other]):
					candidates[other] = positions[other]
			rooted[id] = not Contacts.select_support(positions[id], candidates, "").is_empty()
		if rooted == prior:
			break
	return rooted
