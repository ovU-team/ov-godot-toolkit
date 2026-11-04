extends RefCounted
## Retained JSON-line journal reference extracted from authority_provider.gd.
## Provides baseline implementations for load_journal, append_line, and events_window.

static func load_journal(path: String, apply_callback: Callable) -> String:
	if not FileAccess.file_exists(path):
		return ""
	var content: String = FileAccess.get_file_as_string(path)
	if content.is_empty() and FileAccess.get_open_error() != OK:
		return "overlay_journal_unreadable"
	for raw_line in content.split("\n"):
		var line: String = raw_line.strip_edges()
		if line.is_empty():
			continue
		var parser := JSON.new()
		if parser.parse(line) != OK:
			return "overlay_journal_corrupt"
		var parsed: Variant = parser.data
		var items: Array = []
		if parsed is Dictionary:
			items.append(parsed)
		elif parsed is Array:
			items = parsed
		else:
			return "overlay_journal_corrupt"
		for item in items:
			if not (item is Dictionary):
				return "overlay_journal_corrupt"
			var event: Dictionary = item
			if apply_callback.is_valid():
				var res: Variant = apply_callback.call(event)
				if res is bool and not res:
					return "overlay_journal_corrupt"
				elif res is String and not (res as String).is_empty():
					return "overlay_journal_corrupt"
	return ""

static func append_line(path: String, event: Dictionary) -> bool:
	if path.is_empty():
		return false
	var handle: FileAccess = FileAccess.open(path, FileAccess.READ_WRITE)
	if handle == null:
		handle = FileAccess.open(path, FileAccess.WRITE)
	if handle == null:
		return false
	handle.seek_end()
	handle.store_line(JSON.stringify(event))
	handle.flush()
	var ok: bool = handle.get_error() == OK
	handle.close()
	return ok

static func events_window(raw_events: Array, after_seq: int, byte_budget: int, head_seq: int) -> Dictionary:
	var events: Array = []
	var through: int = after_seq
	var used: int = 0
	var complete: bool = true
	for item in raw_events:
		if not (item is Dictionary) or int((item as Dictionary).get("seq", 0)) <= after_seq:
			continue
		var size: int = JSON.stringify(item).to_utf8_buffer().size() + 1
		if not events.is_empty() and used + size > byte_budget:
			complete = false
			break
		events.append((item as Dictionary).duplicate(true))
		used += size
		through = int((item as Dictionary).get("seq", through))
	return {"events": events, "after_seq": after_seq, "through_seq": through, "head_seq": head_seq, "complete": complete}
