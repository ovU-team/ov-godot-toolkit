extends SceneTree
## Prints a deterministic JSON description of the registered motion classes.
## Usage: godot --headless --path <project> --script res://tests/native_motion/dump_motion_api.gd -- <output.json>

const CLASSES: Array[String] = [
	"OVMotionState", "OVAuthoritativeCheckpoint", "OVPeerMotionContext",
	"OVPredictionReplay", "OVSupportPresentation", "OVPlayerContacts",
	"OVMotionCertifier", "OVWorldMovementStep", "OVMovementStep",
]

func _initialize() -> void:
	var manager: Object = Engine.get_singleton("GDExtensionManager")
	manager.call("load_extension", "res://addons/ov_toolkit/ov_toolkit.gdextension")
	var result: Dictionary = {}
	for name: String in CLASSES:
		result[name] = _describe(name)
	var text: String = JSON.stringify(result, "\t", true)
	var args: PackedStringArray = OS.get_cmdline_user_args()
	if args.size() > 0:
		var file: FileAccess = FileAccess.open(args[0], FileAccess.WRITE)
		file.store_string(text + "\n")
		file.close()
	else:
		print(text)
	quit(0)

func _describe(name: String) -> Dictionary:
	if not ClassDB.class_exists(name):
		return {"registered": false}
	var methods: Array = []
	for method: Dictionary in ClassDB.class_get_method_list(name, true):
		var entry: Dictionary = method.duplicate(true)
		entry["default_args"] = _text(method.get("default_args", []))
		entry.erase("id")
		methods.append(_normalize(entry))
	methods.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return str(a["name"]) < str(b["name"]))
	var properties: Array = []
	for property: Dictionary in ClassDB.class_get_property_list(name, true):
		var entry: Dictionary = _normalize(property)
		entry["getter"] = ClassDB.class_get_property_getter(name, property["name"]) if ClassDB.has_method(&"class_get_property_getter") else ""
		entry["setter"] = ClassDB.class_get_property_setter(name, property["name"]) if ClassDB.has_method(&"class_get_property_setter") else ""
		properties.append(entry)
	properties.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return str(a["name"]) < str(b["name"]))
	var signals: Array = []
	for item: Dictionary in ClassDB.class_get_signal_list(name, true):
		signals.append(_normalize(item))
	signals.sort_custom(func(a: Dictionary, b: Dictionary) -> bool: return str(a["name"]) < str(b["name"]))
	var constants: Dictionary = {}
	for constant: String in ClassDB.class_get_integer_constant_list(name, true):
		constants[constant] = {"value": ClassDB.class_get_integer_constant(name, constant),
				"enum": ClassDB.class_get_integer_constant_enum(name, constant, true)}
	var enums: Array = Array(ClassDB.class_get_enum_list(name, true))
	enums.sort()
	return {
		"registered": true,
		"parent": ClassDB.get_parent_class(name),
		"instantiable": ClassDB.can_instantiate(name),
		"methods": methods,
		"properties": properties,
		"signals": signals,
		"constants": constants,
		"enums": enums,
	}

func _text(value: Variant) -> Array:
	var out: Array = []
	for item: Variant in value:
		out.append(var_to_str(item))
	return out

func _normalize(value: Variant) -> Variant:
	if value is Dictionary:
		var out: Dictionary = {}
		var keys: Array = value.keys()
		keys.sort()
		for key: Variant in keys:
			out[str(key)] = _normalize(value[key])
		return out
	if value is Array:
		var out_array: Array = []
		for item: Variant in value:
			out_array.append(_normalize(item))
		return out_array
	if value is StringName:
		return str(value)
	if typeof(value) in [TYPE_INT, TYPE_FLOAT, TYPE_BOOL, TYPE_STRING]:
		return value
	return var_to_str(value)
