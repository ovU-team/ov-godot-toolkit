extends SceneTree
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
    # Protects: the binding launches a settled actor and does not launch a dictionary without counters.
    # Truth: canJump 0x48a12f (delay 0 and since_contact < 8 launches); a dictionary with no counters is a
    #   new actor, whose constructor sets since_contact 15 (0x48c994), so its first tick cannot jump; the
    #   launch sums gravity -0.64 and 85/9 (0x494566..0x494591): vy = 8.804444.
    var state = {"velocity": Vector3.ZERO, "vertical_velocity": 0.0, "jump_delay": 0, "jump_since_contact": 0, "jump_presses": 0, "jump_contact_timer": 0}
    var result = motion.prepare(state, Vector3(10, 0, 0), true, 0.032, true, true)
    assert(result.ok and result.launched)
    assert(is_equal_approx(result.velocity.x, 1.28))
    assert(is_equal_approx(result.velocity.y, -0.64 + 85.0 / 9.0))
    var fresh = motion.prepare({"velocity": Vector3.ZERO, "vertical_velocity": 0.0}, Vector3(10, 0, 0), true, 0.032, true, true)
    assert(fresh.ok and not fresh.launched)
    assert(state.velocity == Vector3.ZERO)
    assert(not motion.prepare({}, Vector3.ZERO, false, 0.032, false, false).ok)
    print("NATIVE_CORE_BINDING_OK")
    quit(0)
