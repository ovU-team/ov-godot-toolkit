#pragma once

#include <godot_cpp/classes/node.hpp>
#include <godot_cpp/variant/dictionary.hpp>

namespace godot {

/** Coordinates startup and destination readiness without acquiring or mounting packages.
 * All calls and emitted signals run on the scene thread. Reentrant signal handlers may
 * cancel or replace an operation; every continuation revalidates its generation token. */
class OVLoadingLifecycle : public Node {
    GDCLASS(OVLoadingLifecycle, Node)

public:
    enum Phase {
        IDLE,
        STARTUP,
        ACQUIRE,
        VERIFY,
        MOUNT,
        PREPARE,
        ACTIVATE,
        READY,
        FAILED,
        CANCELLED,
    };

private:
    int64_t generation = 0;
    Phase phase = IDLE;
    Dictionary destination;
    Dictionary gates;
    bool restart_required = false;
    bool movement_blocked = true;
    Dictionary detail;
    bool online = false;

    bool on_scene_thread() const;
    void begin(const Dictionary &target, Phase next_phase);
    Dictionary make_snapshot() const;
    void publish();
    bool all_gates_ready() const;

protected:
    static void _bind_methods();

public:
    int64_t begin_startup();
    int64_t begin_destination(const Dictionary &target, bool online = false);
    bool is_current(int64_t token) const;
    bool delivery_progress(int64_t token, const Dictionary &progress);
    bool resources_mounted(int64_t token, const Dictionary &world);
    bool release_world(int64_t token, Node *world_root);
    bool report(int64_t token, const StringName &gate, bool ready);
    bool fail(int64_t token, const String &reason, bool requires_restart = false);
    void cancel();
    int64_t retry();
    Dictionary snapshot() const;

    int64_t get_generation() const { return generation; }
    Phase get_phase() const { return phase; }
    Dictionary get_destination() const { return destination.duplicate(true); }
    Dictionary get_gates() const { return gates.duplicate(); }
    bool get_restart_required() const { return restart_required; }
    bool get_movement_blocked() const { return movement_blocked; }
    Dictionary get_detail() const { return detail.duplicate(true); }
};

} // namespace godot

VARIANT_ENUM_CAST(godot::OVLoadingLifecycle::Phase)
