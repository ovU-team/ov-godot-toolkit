extends RefCounted
## Test reference extracted from the client's ui/debug/console_commands.gd

static func find_poi(pois: Dictionary, poi_query: String) -> Dictionary:
	var q := poi_query.strip_edges().to_lower()
	if q.is_empty():
		return {"ok": false, "error": "empty_poi_query"}
	for poi_name: Variant in pois.keys():
		var name_str := str(poi_name)
		if name_str.to_lower() == q:
			return {"ok": true, "name": name_str, "position": pois[poi_name]}
	for poi_name: Variant in pois.keys():
		var name_str := str(poi_name)
		if name_str.to_lower().begins_with(q):
			return {"ok": true, "name": name_str, "position": pois[poi_name]}
	for poi_name: Variant in pois.keys():
		var name_str := str(poi_name)
		if name_str.to_lower().contains(q):
			return {"ok": true, "name": name_str, "position": pois[poi_name]}
	return {"ok": false, "error": "poi_not_found"}

static func get_autocomplete_candidates(line: String, command_names: Array, worlds: Array, pois: Dictionary) -> Dictionary:
	var stripped := line.strip_edges(true, false)
	var trailing_space := line.ends_with(" ")
	var raw_parts := stripped.split(" ", false)
	var parts: Array[String] = []
	for p: String in raw_parts:
		if not p.is_empty():
			parts.append(p)

	if parts.is_empty():
		return {
			"token_index": 0,
			"prefix": "",
			"candidates": command_names.duplicate(),
			"completed_prefix": ""
		}

	if parts.size() == 1 and not trailing_space:
		var prefix := parts[0].to_lower()
		var matches: Array[String] = []
		for cmd: Variant in command_names:
			var cmd_str := str(cmd)
			if cmd_str.begins_with(prefix):
				matches.append(cmd_str)
		return {
			"token_index": 0,
			"prefix": prefix,
			"candidates": matches,
			"completed_prefix": ""
		}

	var cmd := parts[0].to_lower()
	var arg_index := parts.size() if trailing_space else (parts.size() - 1)
	var arg_prefix := "" if trailing_space else parts[-1].to_lower()
	var base_prefix := ""
	if trailing_space:
		base_prefix = line
	else:
		var last_space_idx := line.rfind(" ")
		base_prefix = line.substr(0, last_space_idx + 1)

	var candidates: Array[String] = []

	if cmd == "tp":
		if arg_index == 1:
			for p_name: Variant in pois.keys():
				var name_str := str(p_name)
				if arg_prefix.is_empty() or name_str.to_lower().begins_with(arg_prefix):
					candidates.append(name_str)
	elif cmd == "world":
		if arg_index == 1:
			for w: Variant in worlds:
				var w_str := str(w)
				if arg_prefix.is_empty() or w_str.to_lower().begins_with(arg_prefix):
					candidates.append(w_str)
	elif cmd == "noclip" or cmd == "perf":
		if arg_index == 1:
			for opt: String in ["on", "off"]:
				if arg_prefix.is_empty() or opt.begins_with(arg_prefix):
					candidates.append(opt)
	elif cmd == "help":
		if arg_index == 1:
			for c: Variant in command_names:
				var c_str := str(c)
				if arg_prefix.is_empty() or c_str.begins_with(arg_prefix):
					candidates.append(c_str)

	return {
		"token_index": arg_index,
		"prefix": arg_prefix,
		"candidates": candidates,
		"completed_prefix": base_prefix
	}

static func parse_command_tokens(line: String) -> Array:
	var raw := line.strip_edges()
	if raw.is_empty():
		return []
	var tokens: Array[String] = []
	for t: String in raw.split(" ", false):
		if not t.is_empty():
			tokens.append(t)
	return tokens

static func tokenize_command(line: String) -> Array:
	return parse_command_tokens(line)
