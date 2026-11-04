extends RefCounted
## Common-time player CCD for already prepared, constant per-command velocities.
## Static geometry and control boundaries belong to the caller. Scratch feet
## coordinates use scalar doubles; world Vector3 quantization occurs only at
## entry/return, not on every contact event. No separation nudges are applied.
const Contacts = preload("player_contacts.gd")

static func advance(origins: Dictionary, requests: Dictionary, seconds: float, event_limit: int = -1, certify: Callable = Callable()) -> Dictionary:
	var ids: Array = origins.keys()
	ids.sort()
	requests = requests.duplicate()
	var positions: Dictionary = {}
	for id: String in ids:
		var feet: Vector3 = origins[id]
		positions[id] = [float(feet.x), float(feet.y), float(feet.z)]
	var pairs: Array[Dictionary] = []
	var escaping: Dictionary = {}
	for i: int in ids.size():
		for j: int in range(i + 1, ids.size()):
			var a: String = ids[i]
			var b: String = ids[j]
			var pair: Dictionary = {"a": a, "b": b, "key": Vector2i(i, j), "tolerance": Contacts.contact_tolerance(origins[a], origins[b])}
			pairs.append(pair)
			if _overlaps(positions[a], positions[b], pair["tolerance"]):
				var axis: int = 0
				for component: int in range(1, 3):
					if absf(float(positions[a][component]) - float(positions[b][component])) / Contacts.SIZE[component] > absf(float(positions[a][axis]) - float(positions[b][axis])) / Contacts.SIZE[axis]:
						axis = component
				escaping[pair["key"]] = _edge(a, b, axis, float(positions[a][axis]) <= float(positions[b][axis]))
	var remaining: float = seconds
	var events: int = 0
	var budget: int = 16 + 4 * ids.size() if event_limit < 0 else event_limit
	var velocities: Dictionary = requests.duplicate()
	var ascent_blocked: Dictionary = {}
	var static_rebuilds: int = 0
	while remaining > 0.0:
		var edges: Array[Dictionary] = []
		for pair: Dictionary in pairs:
			var a: String = pair["a"]
			var b: String = pair["b"]
			if escaping.has(pair["key"]):
				if _overlaps(positions[a], positions[b], pair["tolerance"]):
					edges.append(escaping[pair["key"]])
					continue
				escaping.erase(pair["key"])
			edges.append_array(_touching(positions[a], positions[b], requests[a] - requests[b], pair))
		velocities = Contacts.clip_contact_motion(requests, edges)
		# Clipping against one face can activate another touching corner.
		# Edges only accumulate, and each positive ascent is consumed once,
		# so this closure has at most 3*pairs + actors changes.
		for _closure: int in 3 * pairs.size() + ids.size() + 1:
			var changed: bool = false
			for id: String in ids:
				var requested: Vector3 = requests[id]
				if requested.y > 0.0 and (velocities[id] as Vector3).y < requested.y:
					requested.y = 0.0
					requests[id] = requested
					ascent_blocked[id] = true
					changed = true
			velocities = Contacts.clip_contact_motion(requests, edges)
			for pair: Dictionary in pairs:
				if escaping.has(pair["key"]):
					continue
				var a: String = pair["a"]
				var b: String = pair["b"]
				for edge: Dictionary in _touching(positions[a], positions[b], velocities[a] - velocities[b], pair):
					if not edges.has(edge):
						edges.append(edge)
						changed = true
			if not changed:
				break
			velocities = Contacts.clip_contact_motion(requests, edges)
		var duration: float = remaining
		var has_event: bool = false
		for edge: Dictionary in edges:
			var a: String = edge["negative"]
			var b: String = edge["positive"]
			for axis: int in 3:
				if axis == int(edge["axis"]):
					continue
				var delta: float = float(positions[a][axis]) - float(positions[b][axis])
				var speed: float = (velocities[a] as Vector3)[axis] - (velocities[b] as Vector3)[axis]
				if speed == 0.0:
					continue
				var release: float = (signf(speed) * Contacts.SIZE[axis] - delta) / speed
				if release > 0.0 and release < duration:
					duration = release
					has_event = true
		for pair: Dictionary in pairs:
			if escaping.has(pair["key"]):
				continue
			var a: String = pair["a"]
			var b: String = pair["b"]
			var offset: Array[float] = [float(positions[a][0]) - float(positions[b][0]), float(positions[a][1]) - float(positions[b][1]), float(positions[a][2]) - float(positions[b][2])]
			var first_velocity: Vector3 = velocities[a]
			var second_velocity: Vector3 = velocities[b]
			var relative_motion: Array[float] = [(float(first_velocity.x) - float(second_velocity.x)) * remaining, (float(first_velocity.y) - float(second_velocity.y)) * remaining, (float(first_velocity.z) - float(second_velocity.z)) * remaining]
			var hit: Dictionary = Contacts.sweep_relative_components(offset, relative_motion, pair["tolerance"])
			if hit["hit"]:
				var contact_time: float = float(hit["fraction"]) * remaining
				if contact_time < duration:
					duration = contact_time
					has_event = true
		if has_event and events >= budget:
			return _result(false, "player_contact_events_exhausted", positions, velocities, seconds - remaining, events)
		if duration <= 0.0:
			return _result(false, "player_contact_nonprogress", positions, velocities, seconds - remaining, events)
		if certify.is_valid():
			var checkpoint: Dictionary = _result(true, "", positions, velocities, seconds - remaining, events)
			var certificate: Dictionary = certify.call(checkpoint["positions"], velocities, duration)
			for _static_event: int in 4:
				if not certificate.get("ok", false) or float(certificate.get("seconds", duration)) >= duration:
					break
				duration = float(certificate["seconds"])
				has_event = true
				if duration <= 0.0:
					return _result(false, "static_segment_nonprogress", positions, velocities, seconds - remaining, events)
				certificate = certify.call(checkpoint["positions"], velocities, duration)
			if certificate.get("ok", false) and float(certificate.get("seconds", duration)) < duration:
				return _result(false, "static_segment_events_exhausted", positions, velocities, seconds - remaining, events)
			if not certificate.get("ok", false):
				return _result(false, str(certificate.get("error", "static_segment_rejected")), positions, velocities, seconds - remaining, events)
			var approved: Dictionary = certificate["velocities"]
			if approved != velocities:
				if static_rebuilds >= 4:
					return _result(false, "player_static_rebuilds_exhausted", positions, velocities, seconds - remaining, events)
				for id: String in ids:
					if approved[id] != velocities[id]:
						var requested: Vector3 = requests[id]
						for axis: int in 3:
							if (approved[id] as Vector3)[axis] != (velocities[id] as Vector3)[axis]:
								requested[axis] = (approved[id] as Vector3)[axis]
						requests[id] = requested
				static_rebuilds += 1
				continue
		static_rebuilds = 0
		if has_event and events >= budget:
			return _result(false, "player_contact_events_exhausted", positions, velocities, seconds - remaining, events)
		for id: String in ids:
			var motion: Vector3 = velocities[id]
			for axis: int in 3:
				positions[id][axis] = float(positions[id][axis]) + float(motion[axis]) * duration
		remaining = maxf(0.0, remaining - duration)
		if has_event:
			events += 1
	var result: Dictionary = _result(true, "", positions, velocities, seconds, events)
	result["ascent_blocked"] = ascent_blocked
	return result

static func _touching(first: Array, second: Array, relative: Vector3, pair: Dictionary) -> Array[Dictionary]:
	var edges: Array[Dictionary] = []
	var tolerance: float = pair["tolerance"]
	for axis: int in 3:
		var delta: float = float(first[axis]) - float(second[axis])
		if absf(absf(delta) - Contacts.SIZE[axis]) > tolerance:
			continue
		var footprint: bool = true
		for tangent: int in 3:
			if tangent == axis:
				continue
			var separation: float = float(first[tangent]) - float(second[tangent])
			if absf(separation) >= Contacts.SIZE[tangent] and separation * relative[tangent] >= 0.0:
				footprint = false
			if absf(separation) > Contacts.SIZE[tangent] + tolerance:
				footprint = false
		if footprint:
			edges.append(_edge(pair["a"], pair["b"], axis, delta <= 0.0))
	return edges

static func _edge(a: String, b: String, axis: int, a_negative: bool) -> Dictionary:
	return {"negative": a if a_negative else b, "positive": b if a_negative else a, "axis": axis}

static func _overlaps(first: Array, second: Array, tolerance: float) -> bool:
	for axis: int in 3:
		if absf(float(first[axis]) - float(second[axis])) >= Contacts.SIZE[axis] - tolerance:
			return false
	return true

static func _result(ok: bool, error: String, scratch: Dictionary, velocities: Dictionary, elapsed: float, events: int) -> Dictionary:
	var positions: Dictionary = {}
	for id: String in scratch:
		positions[id] = Vector3(scratch[id][0], scratch[id][1], scratch[id][2])
	return {"ok": ok, "error": error, "positions": positions, "velocities": velocities, "elapsed": elapsed, "events": events}
