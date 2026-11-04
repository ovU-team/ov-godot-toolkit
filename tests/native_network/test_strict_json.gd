extends SceneTree

var failures: Array[String] = []
var assertions: int = 0
var compared_values: int = 0

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	var reference: RefCounted = load("res://tests/native_network/reference_wire_json.gd").new()
	_expect(ClassDB.class_exists("OVStrictJSON"), "native strict JSON API is unavailable")
	if failures.is_empty():
		for source: String in [
			"null", "true", "false", "0", "-0", "-0.0", "-1", "1.0", "1e2", "1234567890123456", "12345678901234567",
			"  {\"unicode\":\"雪🙂\",\"escaped\":\"\\\"\\\\\\/\\b\\f\\n\\r\\t\\u0000\\u03a9\\ud83d\\ude42\",\"values\":[-12,0.25,1e-3,true,false,null]} \r\n",
			"{\"nested\":[{\"a\":[1,2,3]},[]]}", "{\"a\":1,\"a\":2}", "{\"outer\":{\"a\":1,\"a\":2}}",
			"{\"a\":1,\"\\u0061\":2}", "[1,]", "{\"a\":}", "01", "+1", ".1", "1.", "1e", "1e+", "NaN",
			"true false", "{}x", "[1 2]", "{\"x\" 1}", "\"bad\\xescape\"", "\"raw\u0001control\"",
			"\"\\ud800\"", "\"\\udc00\"", "\"\\ud800\\u0041\"", "\"\\ud800\\udc00\""
		]:
			_compare(reference, source.to_utf8_buffer(), 65536, 128)
		_compare(reference, PackedByteArray(), 65536, 128)
		_compare(reference, PackedByteArray([0xff]), 65536, 128)
		_compare(reference, PackedByteArray([0xc0, 0x80]), 65536, 128)
		_compare(reference, PackedByteArray([0xed, 0xa0, 0x80]), 65536, 128)
		_compare(reference, PackedByteArray([0xf4, 0x90, 0x80, 0x80]), 65536, 128)
		_compare(reference, PackedByteArray([34, 97, 0, 98, 34]), 65536, 128)
		_compare(reference, PackedByteArray([110, 117, 108, 108, 0]), 65536, 128)
		_compare(reference, PackedByteArray([123, 34, 97, 0, 34, 58, 49, 125]), 65536, 128)
		_compare(reference, PackedByteArray([123, 34, 97, 0, 34, 58, 49, 44, 34, 97, 239, 191, 189, 34, 58, 50, 125]), 65536, 128)
		_compare(reference, PackedByteArray([123, 125, 0, 120]), 65536, 128)
		_compare(reference, PackedByteArray([110, 117, 108, 108, 0, 255]), 65536, 128)
		var nested_127: String = _nested_arrays(127, "0")
		var nested_128: String = _nested_arrays(128, "0")
		_compare(reference, nested_127.to_utf8_buffer(), 65536, 128)
		_compare(reference, nested_128.to_utf8_buffer(), 65536, 128)
		_compare(reference, "[[]]".to_utf8_buffer(), 65536, 2)
		_compare(reference, "[[0]]".to_utf8_buffer(), 65536, 2)
		_compare(reference, "42".to_utf8_buffer(), 65536, 129)
		_compare(reference, "42".to_utf8_buffer(), 65536, 9223372036854775807)
		_compare(reference, "123".to_utf8_buffer(), 2, 128)
		_compare(reference, "12".to_utf8_buffer(), 2, 128)
		_compare(reference, "1".to_utf8_buffer(), 1, 128)
		var defaulted: Dictionary = ClassDB.class_call_static("OVStrictJSON", "parse", "42".to_utf8_buffer())
		_expect(defaulted.get("ok", false) and typeof(defaulted.get("value")) == TYPE_INT and defaulted.get("value") == 42,
			"native parser defaults differ from the documented limits")
		_compare(reference, "42".to_utf8_buffer(), -1, 128)
		_compare(reference, "42".to_utf8_buffer(), 65536, 0)
		_compare(reference, ("9".repeat(400)).to_utf8_buffer(), 65536, 128)
	print(JSON.stringify({"scope":"native strict JSON lexical parser vs extracted WireJson reference", "ok":failures.is_empty(), "assertions":assertions, "compared_values":compared_values, "known_divergences":["For a valid escaped U+0000, the reference's isolated JSON string decoder logs a Unicode parsing diagnostic while replacing it with U+FFFD; native returns the same replacement silently.", "Raw NUL bytes pass the original UTF-8 validator, then Godot String conversion logs and truncates at the first NUL. Thus `null\\u0000` admits null and `{}\\u0000suffix` admits the empty object, while an unterminated quoted prefix fails. Native preserves this output/admission behavior silently and still validates all bytes for UTF-8 before truncating."], "failures":failures}))
	quit(1 if not failures.is_empty() else 0)

func _nested_arrays(count: int, leaf: String) -> String:
	var source: String = leaf
	for _index: int in range(count):
		source = "[" + source + "]"
	return source

func _compare(reference: RefCounted, bytes: PackedByteArray, max_bytes: int, max_depth: int) -> void:
	var expected: Dictionary = reference.call("parse", bytes, max_bytes, max_depth)
	var actual: Dictionary = ClassDB.class_call_static("OVStrictJSON", "parse", bytes, max_bytes, max_depth)
	_expect(actual.size() == 2 and actual.has("ok") and actual.has("value"), "native parse result has a noncanonical shape")
	_expect(actual.get("ok") == expected.get("ok"), "native validity differs from WireJson for bytes " + bytes.hex_encode())
	if bool(expected.get("ok", false)) and bool(actual.get("ok", false)):
		compared_values += 1
		_expect(_same_variant(actual.get("value"), expected.get("value")), "native value/type differs from WireJson for bytes " + bytes.hex_encode())
	else:
		_expect(actual.get("value") == null, "invalid native parse must return null value")

func _same_variant(left: Variant, right: Variant) -> bool:
	if typeof(left) != typeof(right):
		return false
	if left is Array:
		if left.size() != right.size():
			return false
		for index: int in range(left.size()):
			if not _same_variant(left[index], right[index]):
				return false
		return true
	if left is Dictionary:
		if left.size() != right.size():
			return false
		for key: Variant in left:
			if not right.has(key) or not _same_variant(left[key], right[key]):
				return false
		return true
	return left == right

func _expect(condition: bool, message: String) -> void:
	assertions += 1
	if not condition:
		failures.append(message)
		push_error(message)
