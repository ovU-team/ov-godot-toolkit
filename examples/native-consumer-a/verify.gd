extends SceneTree

const RuntimeExtension: GDExtension = preload("res://addons/ov_toolkit/ov_toolkit.gdextension")
func _initialize() -> void:
    var clock = ClassDB.instantiate("OVTimingScheduler")
    assert(clock.advance(31999))
    assert(clock.pending(0) == 0)
    assert(clock.advance(1))
    assert(clock.pending(0) == 1)
    assert(clock.next_deadline_us(0) == 32000)
    assert(clock.drain(0, 1) == 1)
    assert(not clock.advance(-1))
    assert(clock.pending(9) == -1)
    var motion = ClassDB.instantiate("OVSequentialMotion")
    var state = {"velocity": Vector3.ZERO, "vertical_velocity": 0.0}
    var result = motion.prepare(state, Vector3(10, 0, 0), true, 0.032, true, true)
    assert(result.ok and result.launched)
    assert(is_equal_approx(result.velocity.x, 1.28))
    assert(state.velocity == Vector3.ZERO)
    assert(not motion.prepare({}, Vector3.ZERO, false, 0.032, false, false).ok)
    print("NATIVE_CORE_BINDING_OK")
    quit(0)
