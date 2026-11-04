extends RefCounted
## Samples independent visual tracks, then gives each currently valid support
## component one translation. Physics poses and support eligibility are inputs
## only: leaving a support severs the component rather than carrying a rider.
const Contacts = preload("player_contacts.gd")
const MAX_EXTRAPOLATION: float = 0.2

static func sample(motion: Dictionary, time: float, delta: float, previous: Vector3) -> Dictionary:
	var samples: Array = motion["samples"]
	while samples.size() > 2 and float(samples[1]["time"]) <= time:
		samples.pop_front()
	var first: Dictionary = samples[0]
	var last: Dictionary = samples.back()
	var position: Vector3 = last["position"]
	var facing: Quaternion = last["rotation"]
	var velocity: Vector3 = last["velocity"]
	if time < float(first["time"]):
		position = first["position"]
		facing = first["rotation"]
		velocity = Vector3.ZERO
	elif time <= float(last["time"]) and samples.size() > 1:
		var span: float = float(last["time"]) - float(first["time"])
		var weight: float = clampf((time - float(first["time"])) / span, 0.0, 1.0)
		position = (first["position"] as Vector3).lerp(last["position"], weight)
		facing = (first["rotation"] as Quaternion).slerp(last["rotation"], weight)
		velocity = ((last["position"] as Vector3) - (first["position"] as Vector3)) / span
	else:
		var gap: float = clampf(time - float(last["time"]), 0.0, MAX_EXTRAPOLATION)
		position += velocity * gap
		if gap >= MAX_EXTRAPOLATION:
			velocity = Vector3.ZERO
	var error: Vector3 = motion.get("error", Vector3.ZERO)
	if bool(motion.get("rebase", false)):
		error = (previous - position).limit_length(4.0)
		motion["rebase"] = false
	error *= exp(-12.0 * delta)
	motion["error"] = error
	return {"position": position + error, "rotation": facing, "velocity": velocity}

static func connect_poses(body: Node3D, local_id: String, motions: Dictionary, rendered: Dictionary) -> Dictionary:
	var physical: Dictionary = {local_id: body.global_position}
	var supports: Dictionary = {local_id: body.support_session_id}
	for index: int in mini(body.player_contacts.size(), body.player_contact_ids.size()):
		var id: String = body.player_contact_ids[index]
		physical[id] = body.player_contacts[index]
		var samples: Array = motions.get(id, {}).get("samples", [])
		supports[id] = str(samples.back().get("support", "")) if not samples.is_empty() else ""
	var edges: Dictionary = {}
	for id: String in physical:
		edges[id] = []
	for id: String in physical:
		var support: String = supports[id]
		if not support.is_empty() and physical.has(support) and rendered.has(id) and rendered.has(support):
			if not Contacts.select_support(physical[id], {support: physical[support]}, "").is_empty():
				edges[id].append(support)
				edges[support].append(id)
	var result: Dictionary = rendered.duplicate()
	var visited: Dictionary = {}
	for id: String in physical:
		if visited.has(id) or edges[id].is_empty():
			continue
		var component: Array[String] = [id]
		visited[id] = true
		var cursor: int = 0
		var anchor: String = id
		while cursor < component.size():
			var member: String = component[cursor]
			if (physical[member] as Vector3).y < (physical[anchor] as Vector3).y:
				anchor = member
			for neighbor: String in edges[member]:
				if not visited.has(neighbor):
					visited[neighbor] = true
					component.append(neighbor)
			cursor += 1
		if component.has(local_id):
			anchor = local_id
		var offset: Vector3 = (rendered[anchor] as Vector3) - (physical[anchor] as Vector3)
		for member: String in component:
			result[member] = (physical[member] as Vector3) + offset
	return result
