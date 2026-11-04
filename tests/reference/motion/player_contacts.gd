extends RefCounted
## Keep byte-identical with server/player_contacts.gd.
## Recovered playerData.cs:866 supplies dimensions; feet anchoring and sliding
## reconstruct the saved Torque lineage, not verified original binary response.
const SIZE: Vector3 = Vector3(0.42, 1.8, 0.42)
const EPSILON: float = 0.00001

## At source-world coordinates, one float32 ULP exceeds the local contact epsilon.
## This is a distance tolerance, never a sweep-time fraction.
static func contact_tolerance(first: Vector3, second: Vector3) -> float:
	var extent: Vector3 = first.abs().max(second.abs())
	return maxf(EPSILON, extent[extent.max_axis_index()] * 0.00000011920928955078125)

## Sweep a feet-anchored box, remove inward motion, and retain top-face support.
## Others are same-world, connected players only. Initial spawn overlap permits
## escape; player bodies are not automatic stairs or pushable rigid bodies.
static func move_box(origin: Vector3, displacement: Vector3, others: Array[Vector3]) -> Dictionary:
	var position: Vector3 = origin
	var remaining: Vector3 = displacement
	var grounded: bool = false
	var ceiling: bool = false
	for _plane: int in 4:
		var fraction: float = 1.0
		var normal: Vector3 = Vector3.ZERO
		for feet: Vector3 in others:
			var lower: Vector3 = feet - SIZE
			lower.y = feet.y - SIZE.y
			var upper: Vector3 = feet + SIZE
			var contact: Dictionary = _sweep(position, remaining, lower, upper)
			if not contact.is_empty() and float(contact["fraction"]) < fraction:
				fraction = contact["fraction"]
				normal = contact["normal"]
		position += remaining * fraction
		if normal == Vector3.ZERO:
			break
		grounded = grounded or normal.y > 0.7
		ceiling = ceiling or normal.y < -0.7
		position += normal * EPSILON
		remaining = (remaining * (1.0 - fraction)).slide(normal)
	return {"position":position,"grounded":grounded,"ceiling":ceiling}


## Sweep both players from the same pre-step poses. Normals point from second
## toward first; all tied entry faces are returned so corners cannot pick an
## axis by iteration order. Distance tolerance is never used as a time fraction.
static func sweep_relative(first: Vector3, first_motion: Vector3, second: Vector3, second_motion: Vector3, distance_tolerance: float = 0.0) -> Dictionary:
	var tolerance: float = maxf(distance_tolerance, contact_tolerance(first, second))
	var offset: Array[float] = [float(first.x) - float(second.x), float(first.y) - float(second.y), float(first.z) - float(second.z)]
	var motion: Array[float] = [float(first_motion.x) - float(second_motion.x), float(first_motion.y) - float(second_motion.y), float(first_motion.z) - float(second_motion.z)]
	return sweep_relative_components(offset, motion, tolerance)

## Three scalar components preserve relative travel and entry time without
## quantizing a long sweep to float32 before collision detection.
static func sweep_relative_components(offset: Array[float], motion: Array[float], tolerance: float) -> Dictionary:
	var initial_overlap: bool = true
	for axis: int in 3:
		initial_overlap = initial_overlap and absf(offset[axis]) < SIZE[axis] - tolerance
	if initial_overlap:
		return {"hit": false, "initial_overlap": true}
	var entry: float = -INF
	var exit: float = INF
	var entries: Array[Dictionary] = []
	for axis: int in 3:
		if motion[axis] == 0.0:
			if absf(offset[axis]) >= SIZE[axis]:
				return {"hit": false, "initial_overlap": false}
			continue
		var near: float = (-SIZE[axis] - offset[axis]) / motion[axis]
		var far: float = (SIZE[axis] - offset[axis]) / motion[axis]
		if near > far:
			var swap: float = near
			near = far
			far = swap
		entries.append({"axis": axis, "near": near})
		entry = maxf(entry, near)
		exit = minf(exit, far)
	if entry >= exit or exit <= 0.0:
		return {"hit": false, "initial_overlap": false}
	if entry > 1.0:
		for face: Dictionary in entries:
			var axis: int = face["axis"]
			if (float(face["near"]) - 1.0) * absf(motion[axis]) > tolerance:
				return {"hit": false, "initial_overlap": false}
	var normals: Array[Vector3] = []
	for face: Dictionary in entries:
		var axis: int = face["axis"]
		var near: float = face["near"]
		if absf((entry - near) * motion[axis]) <= tolerance:
			# Small initial penetration from float32 rounding may close at t=0;
			# a separating trajectory must not be turned into a new contact.
			if entry < 0.0 and absf(near * motion[axis]) > tolerance:
				continue
			var normal: Vector3 = Vector3.ZERO
			normal[axis] = -signf(motion[axis])
			normals.append(normal)
	if normals.is_empty():
		return {"hit": false, "initial_overlap": false}
	return {"hit": true, "initial_overlap": false, "fraction": clampf(entry, 0.0, 1.0), "normals": normals}


## Clip a whole touching-contact graph synchronously. Each edge is oriented
## negative -> positive on its axis. Every output component remains between
## zero and that actor's own request: contacts cannot push, carry, or reverse it.
## N-1 passes propagate each reachable bound without pair iteration bias.
static func clip_contact_motion(requests: Dictionary, contacts: Array[Dictionary]) -> Dictionary:
	var low: Dictionary = {}
	var high: Dictionary = {}
	for id: String in requests:
		var requested: Vector3 = requests[id]
		low[id] = requested.min(Vector3.ZERO)
		high[id] = requested.max(Vector3.ZERO)
	for _pass_index: int in maxi(0, requests.size() - 1):
		var next_low: Dictionary = low.duplicate()
		var next_high: Dictionary = high.duplicate()
		for contact: Dictionary in contacts:
			var negative: String = contact["negative"]
			var positive: String = contact["positive"]
			var axis: int = contact["axis"]
			var upper: Vector3 = next_high[negative]
			var lower: Vector3 = next_low[positive]
			upper[axis] = minf(upper[axis], (high[positive] as Vector3)[axis])
			lower[axis] = maxf(lower[axis], (low[negative] as Vector3)[axis])
			next_high[negative] = upper
			next_low[positive] = lower
		low = next_low
		high = next_high
	var result: Dictionary = {}
	for id: String in requests:
		result[id] = (requests[id] as Vector3).clamp(low[id], high[id])
	return result


## Candidates are already filtered to live players in this world. Support IDs
## describe final feet poses, not a provisional sweep; preserve an existing
## valid identity across a two-support seam before applying a lexical tie-break.
static func select_support(position: Vector3, candidates: Dictionary, prior: String) -> String:
	var selected: String = ""
	for id: String in candidates:
		var feet: Vector3 = candidates[id]
		if absf(position.y - feet.y - SIZE.y) > 0.001 or absf(position.x - feet.x) >= SIZE.x or absf(position.z - feet.z) >= SIZE.z:
			continue
		if id == prior:
			return id
		if selected.is_empty() or id < selected:
			selected = id
	return selected

static func _sweep(origin: Vector3, motion: Vector3, lower: Vector3, upper: Vector3) -> Dictionary:
	var entry: float = -INF
	var exit: float = INF
	var normal: Vector3 = Vector3.ZERO
	for axis: int in 3:
		if absf(motion[axis]) < EPSILON:
			if origin[axis] <= lower[axis] + EPSILON or origin[axis] >= upper[axis] - EPSILON:
				return {}
			continue
		var near: float = (lower[axis] - origin[axis]) / motion[axis]
		var far: float = (upper[axis] - origin[axis]) / motion[axis]
		if near > far:
			var swap: float = near
			near = far
			far = swap
		if near > entry:
			entry = near
			normal = Vector3.ZERO
			normal[axis] = -signf(motion[axis])
		exit = minf(exit, far)
		if entry > exit:
			return {}
	if entry < -EPSILON or entry >= 1.0 or exit < 0.0:
		return {}
	return {"fraction":maxf(0.0,entry),"normal":normal}
