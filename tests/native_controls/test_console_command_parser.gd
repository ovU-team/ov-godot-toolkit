extends SceneTree

var failures: Array[String] = []
var assertions: int = 0
var compared_cases: int = 0
var reference: RefCounted
var native: Object

const COMMAND_NAMES: Array[String] = [
	"clear",
	"flyspeed",
	"gravity",
	"help",
	"noclip",
	"perf",
	"pois",
	"pos",
	"speed",
	"stats",
	"tp",
	"world",
]

const WORLDS: Array[String] = ["Hub2012", "Volcano_Island"]

const TEST_POIS: Dictionary = {
	"spawn_main": Vector3(33.08, 1027.66, -28.77),
	"the_casino": Vector3(100.0, 500.0, -200.0),
	"sprouts_in": Vector3(1415.91, 510.2, -728.39),
	"art_gallery": Vector3(1415.91, 518.12, -728.39),
	"backstage_in": Vector3(368.05, 502.51, 801.24),
	"Biggy_Shop": Vector3(-628.99, 522.2, -724.48),
	"Airport_Runway": Vector3(0.0, 100.0, 0.0),
}

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	if not ClassDB.class_exists("OVConsoleCommandParser"):
		var extension_manager: Object = Engine.get_singleton("GDExtensionManager")
		if extension_manager != null and extension_manager.has_method("load_extension"):
			extension_manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	reference = load("res://tests/native_controls/reference_console_command_parser.gd").new()
	_expect(ClassDB.class_exists("OVConsoleCommandParser"), "OVConsoleCommandParser class is not registered in ClassDB")
	if not failures.is_empty():
		_finish()
		return

	native = ClassDB.instantiate("OVConsoleCommandParser")
	_expect(native != null, "OVConsoleCommandParser failed to instantiate")
	if native == null:
		_finish()
		return

	_test_find_poi_differential()
	_test_autocomplete_differential()
	_test_parse_tokens_differential()
	_test_find_poi_priority_order()
	_finish()

func _finish() -> void:
	var ok: bool = failures.is_empty()
	print(JSON.stringify({
		"scope": "OVConsoleCommandParser native vs reference differential",
		"ok": ok,
		"assertions": assertions,
		"compared_cases": compared_cases,
		"failures": failures
	}))
	if ok:
		print("NATIVE_CONSOLE_COMMAND_PARSER_OK")
	quit(0 if ok else 1)

func _test_find_poi_differential() -> void:
	var queries: Array[String] = [
		"",
		"   ",
		"	  
",
		"spawn_main",
		"SPAWN_MAIN",
		"Spawn_Main",
		"  spawn_main  ",
		"the_casino",
		"CASINO",
		"casino",
		"sprouts",
		"art",
		"gallery",
		"shop",
		"biggy",
		"runway",
		"port",
		"air",
		"backstage",
		"stage",
		"nonexistent_poi",
		"xyz_12345",
		"s",
		"a",
		"in",
	]

	for q: String in queries:
		_compare_find_poi(TEST_POIS, q)

	# Empty POI dictionary
	_compare_find_poi({}, "spawn_main")
	_compare_find_poi({}, "")

	# Single element dictionary
	_compare_find_poi({"Solo": Vector3(1, 2, 3)}, "solo")
	_compare_find_poi({"Solo": Vector3(1, 2, 3)}, "ol")
	_compare_find_poi({"Solo": Vector3(1, 2, 3)}, "diff")

func _test_find_poi_priority_order() -> void:
	# Case 1: Exact matches "in", prefix matches "intro_start", substring matches "art_in".
	# Order A: substring, prefix, exact
	var pois_order_a: Dictionary = {
		"art_in": Vector3(3.0, 0.0, 0.0),
		"intro_start": Vector3(2.0, 0.0, 0.0),
		"in": Vector3(1.0, 0.0, 0.0),
	}
	_compare_find_poi(pois_order_a, "in")
	var res_exact: Dictionary = reference.call("find_poi", pois_order_a, "in")
	_expect(res_exact.get("name") == "in", "exact_match_wins_over_prefix_and_substring_a")

	# Order B: prefix, substring, exact
	var pois_order_b: Dictionary = {
		"intro_start": Vector3(2.0, 0.0, 0.0),
		"art_in": Vector3(3.0, 0.0, 0.0),
		"in": Vector3(1.0, 0.0, 0.0),
	}
	_compare_find_poi(pois_order_b, "in")
	res_exact = reference.call("find_poi", pois_order_b, "in")
	_expect(res_exact.get("name") == "in", "exact_match_wins_over_prefix_and_substring_b")

	# Case 2: Only prefix ("intro_start") and substring ("art_in") match "int"
	# Order A: substring first in dictionary
	var pois_no_exact_a: Dictionary = {
		"art_int": Vector3(3.0, 0.0, 0.0),
		"intro_start": Vector3(2.0, 0.0, 0.0),
	}
	_compare_find_poi(pois_no_exact_a, "int")
	var res_prefix: Dictionary = reference.call("find_poi", pois_no_exact_a, "int")
	_expect(res_prefix.get("name") == "intro_start", "prefix_match_wins_over_substring_a")

	# Order B: prefix first in dictionary
	var pois_no_exact_b: Dictionary = {
		"intro_start": Vector3(2.0, 0.0, 0.0),
		"art_int": Vector3(3.0, 0.0, 0.0),
	}
	_compare_find_poi(pois_no_exact_b, "int")
	res_prefix = reference.call("find_poi", pois_no_exact_b, "int")
	_expect(res_prefix.get("name") == "intro_start", "prefix_match_wins_over_substring_b")
func _test_autocomplete_differential() -> void:
	var lines: Array[String] = [
		# Empty & whitespace
		"",
		" ",
		"   ",
		"	",
		# Single command prefix (no trailing space)
		"t",
		"tp",
		"h",
		"hel",
		"help",
		"c",
		"cl",
		"clear",
		"w",
		"wo",
		"world",
		"n",
		"no",
		"noclip",
		"p",
		"pe",
		"perf",
		"po",
		"pos",
		"pois",
		"s",
		"sp",
		"speed",
		"st",
		"stats",
		"unknown",
		"z",
		# Leading whitespace
		"  t",
		"  tp",
		"   help",
		# Trailing space after command (arg_index = 1, prefix = "")
		"tp ",
		"world ",
		"noclip ",
		"perf ",
		"help ",
		"clear ",
		"pos ",
		"speed ",
		"gravity ",
		"unknown ",
		"  tp ",
		# Arg 1 with prefix
		"tp sp",
		"tp SPAWN",
		"tp the",
		"tp art",
		"tp cas",
		"tp nonexist",
		"world H",
		"world V",
		"world Volcano",
		"world Hub",
		"world X",
		"noclip o",
		"noclip on",
		"noclip of",
		"noclip off",
		"noclip x",
		"perf o",
		"perf on",
		"perf of",
		"perf off",
		"help t",
		"help tp",
		"help cl",
		"help w",
		"help x",
		# Multiple spaces between command and arg
		"tp   sp",
		"world   H",
		"help   c",
		# Trailing space after arg 1 (arg_index = 2, prefix = "")
		"tp spawn_main ",
		"world Hub2012 ",
		"noclip on ",
		"help tp ",
		# Arg 2 with text (arg_index = 2)
		"tp 10 20",
		"tp spawn_main extra",
		"world Hub2012 second",
		"help tp more",
		# Trailing space after arg 2
		"tp 10 20 ",
		# Arg 3
		"tp 10 20 30",
		"tp 10 20 30 ",
	]

	for line: String in lines:
		_compare_autocomplete(line, COMMAND_NAMES, WORLDS, TEST_POIS)

	# Test with empty command_names, worlds, and pois
	_compare_autocomplete("tp ", [], [], {})
	_compare_autocomplete("world ", [], [], {})
	_compare_autocomplete("help ", [], [], {})
	_compare_autocomplete("", [], [], {})
	_compare_autocomplete("t", [], [], {})

func _test_parse_tokens_differential() -> void:
	var lines: Array[String] = [
		"",
		" ",
		"   ",
		"	  
 ",
		"clear",
		"  clear  ",
		"help",
		"help tp",
		"  help   tp  ",
		"tp spawn_main",
		"tp   spawn_main",
		"tp 10 1028 -28.77",
		"tp   10   1028   -28.77   ",
		"speed 15.5",
		"gravity 9.8",
		"noclip on",
		"noclip off",
		"world Volcano_Island",
		"world   Hub2012",
		"pois casino",
		"perf on",
		"stats",
		"custom_cmd arg1 arg2 arg3 arg4 arg5",
		"one",
		"one two",
		"one two three",
		"  lots   of   spaces   between   words  ",
	]

	for line: String in lines:
		_compare_parse_tokens(line)

func _compare_find_poi(pois: Dictionary, poi_query: String) -> void:
	compared_cases += 1
	var expected: Dictionary = reference.call("find_poi", pois, poi_query)
	var actual_static: Dictionary = ClassDB.class_call_static("OVConsoleCommandParser", "find_poi", pois, poi_query)
	var actual_inst: Dictionary = native.call("find_poi", pois, poi_query)

	_expect(_same_dict(actual_static, expected), "find_poi static diverged for query: '%s'" % poi_query)
	_expect(_same_dict(actual_inst, expected), "find_poi instance diverged for query: '%s'" % poi_query)

func _compare_autocomplete(line: String, command_names: Array, worlds: Array, pois: Dictionary) -> void:
	compared_cases += 1
	var expected: Dictionary = reference.call("get_autocomplete_candidates", line, command_names, worlds, pois)
	var actual_static: Dictionary = ClassDB.class_call_static("OVConsoleCommandParser", "get_autocomplete_candidates", line, command_names, worlds, pois)
	var actual_inst: Dictionary = native.call("get_autocomplete_candidates", line, command_names, worlds, pois)

	_expect(_same_dict(actual_static, expected), "get_autocomplete_candidates static diverged for line: '%s' -> expected %s, got %s" % [line, str(expected), str(actual_static)])
	_expect(_same_dict(actual_inst, expected), "get_autocomplete_candidates instance diverged for line: '%s' -> expected %s, got %s" % [line, str(expected), str(actual_inst)])

func _compare_parse_tokens(line: String) -> void:
	compared_cases += 1
	var expected: Array = reference.call("parse_command_tokens", line)
	var actual_static: Array = ClassDB.class_call_static("OVConsoleCommandParser", "parse_command_tokens", line)
	var actual_inst: Array = native.call("parse_command_tokens", line)
	var actual_alias_static: Array = ClassDB.class_call_static("OVConsoleCommandParser", "tokenize_command", line)
	var actual_alias_inst: Array = native.call("tokenize_command", line)

	_expect(actual_static == expected, "parse_command_tokens static diverged for line: '%s' -> expected %s, got %s" % [line, str(expected), str(actual_static)])
	_expect(actual_inst == expected, "parse_command_tokens instance diverged for line: '%s' -> expected %s, got %s" % [line, str(expected), str(actual_inst)])
	_expect(actual_alias_static == expected, "tokenize_command static alias diverged for line: '%s'" % line)
	_expect(actual_alias_inst == expected, "tokenize_command instance alias diverged for line: '%s'" % line)

func _same_dict(a: Dictionary, b: Dictionary) -> bool:
	if a.size() != b.size():
		return false
	for k: Variant in a.keys():
		if not b.has(k):
			return false
		var va: Variant = a[k]
		var vb: Variant = b[k]
		if typeof(va) != typeof(vb):
			# Allow float/int equivalence if approx equal
			if (typeof(va) == TYPE_INT or typeof(va) == TYPE_FLOAT) and (typeof(vb) == TYPE_INT or typeof(vb) == TYPE_FLOAT):
				if not is_equal_approx(float(va), float(vb)):
					return false
			else:
				return false
		elif va is Array:
			if va != vb:
				return false
		elif va is Dictionary:
			if not _same_dict(va, vb):
				return false
		elif va is Vector3:
			if not (va as Vector3).is_equal_approx(vb as Vector3):
				return false
		else:
			if va != vb:
				return false
	return true

func _expect(condition: bool, message: String) -> void:
	assertions += 1
	if not condition:
		failures.append(message)
		push_error(message)
