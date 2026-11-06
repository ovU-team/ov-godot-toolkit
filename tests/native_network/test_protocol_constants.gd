extends SceneTree

var failures: Array[String] = []

func _initialize() -> void:
	call_deferred("_run")

func _run() -> void:
	_expect(ClassDB.class_get_integer_constant("OVLegacyProtocol", "VERSION") == 3, "protocol version changed")
	_expect(ClassDB.class_get_integer_constant("OVLegacyProtocol", "MOTION_REVISION") == 1, "motion revision changed")
	_expect(ClassDB.class_get_integer_constant("OVLegacyProtocol", "MAX_PACKET_BYTES") == 16384, "packet limit changed")
	_expect(ClassDB.class_get_integer_constant("OVLegacyProtocol", "OVERLAY_PACKET_RESERVE_BYTES") == 512, "overlay reserve changed")
	_expect(ClassDB.class_get_integer_constant("OVNativeV2Transport", "NATIVE_CHANNELS") == 3, "native channel count changed")
	_expect(OVLegacyProtocol.motion_policy() == "onv.fixed-motion.v1", "motion policy changed")
	_expect(OVPlayerContacts.get_size() == Vector3(0.42, 1.8, 0.42), "player contact box changed")
	var limit: int = OVLegacyProtocol.MAX_PACKET_BYTES
	var fits: Dictionary = {"pad": "x".repeat(limit - 64)}
	_expect(not OVLegacyProtocol.encode_packet("input", fits).is_empty(), "packet below the limit was rejected")
	_expect(OVLegacyProtocol.encode_packet("input", {"pad": "x".repeat(limit)}).is_empty(), "packet above the limit was accepted")
	print(JSON.stringify({"ok": failures.is_empty(), "failures": failures}))
	quit(0 if failures.is_empty() else 1)

func _expect(condition: bool, message: String) -> void:
	if not condition:
		failures.append(message)
