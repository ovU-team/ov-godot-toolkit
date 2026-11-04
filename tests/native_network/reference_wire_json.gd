extends RefCounted
## Test-only WireJson and UTF-8 extraction from backend_control.gd.
## Source SHA-256: 7d743cbbceaad6a9ed22e30e4ed30ab44120c2b76c477079d48a9ff1e5065e5b

static func parse(bytes: PackedByteArray, max_bytes: int = 65536, max_depth: int = 128) -> Dictionary:
	if bytes.is_empty() or max_bytes < 0 or max_depth < 1 or max_depth > 128 or bytes.size() > max_bytes or not _utf8(bytes):
		return {"ok": false, "value": null}
	var text: String = bytes.get_string_from_utf8()
	var parser: WireJson = WireJson.new()
	parser.text = text
	parser.depth_limit = max_depth
	var value: Variant = parser.value()
	parser.space()
	if not parser.valid or parser.at != text.length():
		return {"ok": false, "value": null}
	return {"ok": true, "value": value}

static func _utf8(bytes: PackedByteArray) -> bool:
	var index: int = 0
	while index < bytes.size():
		var first: int = bytes[index]
		index += 1
		if first < 128:
			continue
		var count: int = 0
		var point: int = 0
		var minimum: int = 0
		if first >= 194 and first <= 223:
			count = 1
			point = first & 31
			minimum = 128
		elif first >= 224 and first <= 239:
			count = 2
			point = first & 15
			minimum = 2048
		elif first >= 240 and first <= 244:
			count = 3
			point = first & 7
			minimum = 65536
		else:
			return false
		if index + count > bytes.size():
			return false
		for offset in range(count):
			var continuation: int = bytes[index + offset]
			if continuation < 128 or continuation > 191:
				return false
			point = (point << 6) | (continuation & 63)
		if point < minimum or point > 1114111 or (point >= 55296 and point <= 57343):
			return false
		index += count
	return true

class WireJson:
	var text: String = ""
	var at: int = 0
	var valid: bool = true
	var depth: int = 0
	var depth_limit: int = 128

	func space() -> void:
		while at < text.length() and text[at] in [" ", "\t", "\n", "\r"]:
			at += 1

	func value() -> Variant:
		space()
		if at >= text.length() or depth >= depth_limit:
			valid = false
			return null
		depth += 1
		var result: Variant
		match text[at]:
			"{": result = container(true)
			"[": result = container(false)
			"\"": result = string_token()
			_:
				var regex: RegEx = RegEx.new()
				regex.compile("\\G(?:true|false|null|-?(?:0|[1-9][0-9]*)(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)")
				var token: RegExMatch = regex.search(text, at)
				if token == null:
					valid = false
				else:
					var raw: String = token.get_string()
					at = token.get_end()
					match raw:
						"true": result = true
						"false": result = false
						"null": result = null
						_:
							if "." in raw or "e" in raw or "E" in raw or raw == "-0":
								result = raw.to_float()
							elif raw.length() > 16:
								result = raw.to_float()
							else:
								result = raw.to_int()
		depth -= 1
		return result

	func string_token() -> String:
		var regex: RegEx = RegEx.new()
		regex.compile("\\G\"(?:[^\"\\\\\\x00-\\x1f]|\\\\(?:[\"\\\\/bfnrt]|u[0-9a-fA-F]{4}))*\"")
		var token: RegExMatch = regex.search(text, at)
		if token == null:
			valid = false
			return ""
		at = token.get_end()
		var json: JSON = JSON.new()
		if json.parse(token.get_string()) != OK:
			valid = false
			return ""
		return json.data

	func container(object_mode: bool) -> Variant:
		at += 1
		space()
		var object_value: Dictionary = {}
		var array_value: Array = []
		var ending: String = "}" if object_mode else "]"
		if at < text.length() and text[at] == ending:
			at += 1
			if object_mode:
				return object_value
			return array_value
		while valid and at < text.length():
			space()
			if object_mode:
				var key: String = string_token()
				space()
				if object_value.has(key) or at >= text.length() or text[at] != ":":
					valid = false
					break
				at += 1
				object_value[key] = value()
			else:
				array_value.append(value())
			space()
			if at < text.length() and text[at] == ending:
				at += 1
				if object_mode:
					return object_value
				return array_value
			if at >= text.length() or text[at] != ",":
				break
			at += 1
		valid = false
		return null
