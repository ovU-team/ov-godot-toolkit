extends RefCounted
## Partition already consumed per-player controls onto one common timeline.
## Each stream covers the same fixed-step duration. Exact distinct boundaries
## remain distinct; short admitted presses must not vanish through epsilon merge.
## Work is bounded by the ingress step limit times the active player capacity.
static func partition(streams: Dictionary, seconds: float) -> Dictionary:
	var ids: Array = streams.keys()
	ids.sort()
	var cuts: Dictionary = {0.0: true, seconds: true}
	var cursors: Dictionary = {}
	for id: String in ids:
		var offset: float = 0.0
		var commands: Array = streams[id]
		for index: int in commands.size():
			var command: Dictionary = commands[index]
			var next: float = seconds if index == commands.size() - 1 else minf(seconds, offset + float(command["seconds"]))
			if next <= offset:
				return {"ok": false, "error": "control_timeline_resolution_exhausted", "session_id": id}
			offset = next
			cuts[offset] = true
		cursors[id] = {"index": 0, "start": 0.0, "end": seconds if commands.size() == 1 else float(commands[0]["seconds"])}
	var boundaries: Array = cuts.keys()
	boundaries.sort()
	var result: Array[Dictionary] = []
	for cut: int in range(1, boundaries.size()):
		var start: float = boundaries[cut - 1]
		var end: float = boundaries[cut]
		var commands_for_slice: Dictionary = {}
		for id: String in ids:
			var cursor: Dictionary = cursors[id]
			var commands: Array = streams[id]
			while int(cursor["index"]) + 1 < commands.size() and start >= float(cursor["end"]):
				cursor["index"] = int(cursor["index"]) + 1
				cursor["start"] = cursor["end"]
				cursor["end"] = seconds if int(cursor["index"]) == commands.size() - 1 else minf(seconds, float(cursor["end"]) + float(commands[int(cursor["index"])]["seconds"]))
			var command: Dictionary = commands[int(cursor["index"])].duplicate()
			command["interval_index"] = int(cursor["index"])
			command["interval_seconds"] = float(command["seconds"])
			command["interval_start"] = start == float(cursor["start"])
			command["interval_end"] = end == float(cursor["end"])
			command["seconds"] = end - start
			command["jump"] = bool(command["jump"]) and bool(command["interval_start"])
			command["batch_end"] = bool(command.get("batch_end", false)) and bool(command["interval_end"])
			commands_for_slice[id] = command
		result.append({"seconds": end - start, "commands": commands_for_slice})
	return {"ok": true, "slices": result}
