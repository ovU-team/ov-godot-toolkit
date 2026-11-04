#include "loading_lifecycle.hpp"

#include <godot_cpp/classes/thread.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>

namespace godot {

void OVLoadingLifecycle::_bind_methods() {
    ClassDB::bind_method(D_METHOD("begin_startup"), &OVLoadingLifecycle::begin_startup);
    ClassDB::bind_method(D_METHOD("begin_destination", "target", "online"), &OVLoadingLifecycle::begin_destination, DEFVAL(false));
    ClassDB::bind_method(D_METHOD("is_current", "token"), &OVLoadingLifecycle::is_current);
    ClassDB::bind_method(D_METHOD("delivery_progress", "token", "progress"), &OVLoadingLifecycle::delivery_progress);
    ClassDB::bind_method(D_METHOD("resources_mounted", "token", "world"), &OVLoadingLifecycle::resources_mounted);
    ClassDB::bind_method(D_METHOD("release_world", "token", "world_root"), &OVLoadingLifecycle::release_world);
    ClassDB::bind_method(D_METHOD("report", "token", "gate", "ready"), &OVLoadingLifecycle::report);
    ClassDB::bind_method(D_METHOD("fail", "token", "reason", "requires_restart"), &OVLoadingLifecycle::fail, DEFVAL(false));
    ClassDB::bind_method(D_METHOD("cancel"), &OVLoadingLifecycle::cancel);
    ClassDB::bind_method(D_METHOD("retry"), &OVLoadingLifecycle::retry);
    ClassDB::bind_method(D_METHOD("snapshot"), &OVLoadingLifecycle::snapshot);
    ClassDB::bind_method(D_METHOD("get_generation"), &OVLoadingLifecycle::get_generation);
    ClassDB::bind_method(D_METHOD("get_phase"), &OVLoadingLifecycle::get_phase);
    ClassDB::bind_method(D_METHOD("get_destination"), &OVLoadingLifecycle::get_destination);
    ClassDB::bind_method(D_METHOD("get_gates"), &OVLoadingLifecycle::get_gates);
    ClassDB::bind_method(D_METHOD("get_restart_required"), &OVLoadingLifecycle::get_restart_required);
    ClassDB::bind_method(D_METHOD("get_movement_blocked"), &OVLoadingLifecycle::get_movement_blocked);
    ClassDB::bind_method(D_METHOD("get_detail"), &OVLoadingLifecycle::get_detail);

    ADD_PROPERTY(PropertyInfo(Variant::INT, "generation", PROPERTY_HINT_NONE, "", PROPERTY_USAGE_DEFAULT), "", "get_generation");
    ADD_PROPERTY(PropertyInfo(Variant::INT, "phase", PROPERTY_HINT_ENUM, "Idle,Startup,Acquire,Verify,Mount,Prepare,Activate,Ready,Failed,Cancelled"), "", "get_phase");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "destination"), "", "get_destination");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "gates"), "", "get_gates");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "restart_required"), "", "get_restart_required");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "movement_blocked"), "", "get_movement_blocked");
    ADD_PROPERTY(PropertyInfo(Variant::DICTIONARY, "detail"), "", "get_detail");

    ADD_SIGNAL(MethodInfo("changed", PropertyInfo(Variant::DICTIONARY, "snapshot")));
    ADD_SIGNAL(MethodInfo("preparation_requested", PropertyInfo(Variant::INT, "token"),
            PropertyInfo(Variant::DICTIONARY, "world"), PropertyInfo(Variant::DICTIONARY, "destination")));
    ADD_SIGNAL(MethodInfo("activation_requested", PropertyInfo(Variant::INT, "token")));
    ADD_SIGNAL(MethodInfo("completed", PropertyInfo(Variant::INT, "token"), PropertyInfo(Variant::DICTIONARY, "destination")));
    ADD_SIGNAL(MethodInfo("startup_completed", PropertyInfo(Variant::INT, "token")));
    ADD_SIGNAL(MethodInfo("recovery_requested", PropertyInfo(Variant::INT, "token"), PropertyInfo(Variant::STRING, "reason")));
    ADD_SIGNAL(MethodInfo("movement_gate_changed", PropertyInfo(Variant::BOOL, "blocked")));

    BIND_ENUM_CONSTANT(IDLE);
    BIND_ENUM_CONSTANT(STARTUP);
    BIND_ENUM_CONSTANT(ACQUIRE);
    BIND_ENUM_CONSTANT(VERIFY);
    BIND_ENUM_CONSTANT(MOUNT);
    BIND_ENUM_CONSTANT(PREPARE);
    BIND_ENUM_CONSTANT(ACTIVATE);
    BIND_ENUM_CONSTANT(READY);
    BIND_ENUM_CONSTANT(FAILED);
    BIND_ENUM_CONSTANT(CANCELLED);
}

bool OVLoadingLifecycle::on_scene_thread() const { return Thread::is_main_thread(); }

void OVLoadingLifecycle::begin(const Dictionary &target, Phase next_phase) {
    ++generation;
    destination = target.duplicate(true);
    phase = next_phase;
    detail.clear();
    movement_blocked = true;
}

int64_t OVLoadingLifecycle::begin_startup() {
    if (!on_scene_thread()) return -1;
    begin(Dictionary(), STARTUP);
    gates = Dictionary();
    gates["resources"] = false;
    gates["settings"] = false;
    gates["menu"] = false;
    const int64_t token = generation;
    emit_signal("movement_gate_changed", true);
    if (generation != token || phase != STARTUP) return token;
    publish();
    return token;
}

int64_t OVLoadingLifecycle::begin_destination(const Dictionary &target, bool use_online) {
    if (!on_scene_thread()) return -1;
    online = use_online;
    begin(target, ACQUIRE);
    gates.clear();
    gates["resources"] = false;
    gates["terrain"] = false;
    gates["collision"] = false;
    gates["spawn"] = false;
    gates["settings"] = false;
    gates["online"] = !online;
    gates["overlay"] = !online;
    const int64_t token = generation;
    emit_signal("movement_gate_changed", true);
    if (generation != token || phase != ACQUIRE) return token;
    if (restart_required) fail(token, "restart_required_after_mount_failure");
    else if (String(target.get("world_id", "")).strip_edges().is_empty()) fail(token, "destination_missing_world_id");
    else publish();
    return token;
}

bool OVLoadingLifecycle::is_current(int64_t token) const {
    if (!on_scene_thread() || token != generation) return false;
    return phase == STARTUP || phase == ACQUIRE || phase == VERIFY ||
            phase == MOUNT || phase == PREPARE || phase == ACTIVATE;
}

bool OVLoadingLifecycle::delivery_progress(int64_t token, const Dictionary &progress) {
    if (!is_current(token) || (phase != ACQUIRE && phase != VERIFY && phase != MOUNT)) return false;
    const String stage = progress.get("stage", "");
    if (stage == "acquire") phase = ACQUIRE;
    else if (stage == "verify") phase = VERIFY;
    else if (stage == "mount") phase = MOUNT;
    else return false;
    detail = progress.duplicate(true);
    publish();
    return true;
}

bool OVLoadingLifecycle::resources_mounted(int64_t token, const Dictionary &world) {
    if (!is_current(token) || (phase != ACQUIRE && phase != VERIFY && phase != MOUNT)) return false;
    gates["resources"] = true;
    phase = PREPARE;
    detail.clear();
    publish();
    if (!is_current(token) || phase != PREPARE) return false;
    emit_signal("preparation_requested", token, world.duplicate(true), destination.duplicate(true));
    return true;
}

bool OVLoadingLifecycle::release_world(int64_t token, Node *world_root) {
    if (!is_current(token) || phase != PREPARE || world_root == nullptr || !world_root->is_inside_tree()) return false;
    Array children = world_root->get_children();
    for (int64_t i = 0; i < children.size(); ++i) {
        Node *child = Object::cast_to<Node>(children[i]);
        if (child == nullptr || child->get_parent() != world_root) continue;
        world_root->remove_child(child);
        child->call("free");
        if (!is_current(token) || phase != PREPARE) return false;
    }
    return true;
}

bool OVLoadingLifecycle::all_gates_ready() const {
    Array values = gates.values();
    for (int64_t i = 0; i < values.size(); ++i) if (!bool(values[i])) return false;
    return true;
}

bool OVLoadingLifecycle::report(int64_t token, const StringName &gate, bool ready) {
    if (!is_current(token)) return false;
    if (gate == StringName("frame")) {
        if (phase != ACTIVATE) return false;
        if (!ready) fail(token, "first_usable_frame_failed");
        else {
            phase = READY;
            movement_blocked = false;
            emit_signal("movement_gate_changed", false);
            if (generation != token || phase != READY) return true;
            publish();
            if (generation == token && phase == READY)
                emit_signal("completed", token, destination.duplicate(true));
        }
        return true;
    }
    if ((phase != STARTUP && phase != PREPARE) || !gates.has(gate)) return false;
    if (phase == PREPARE && gate == StringName("resources")) return false;
    if (!ready) { fail(token, String(gate) + "_not_ready"); return true; }
    gates[gate] = true;
    publish();
    if (!is_current(token) || (phase != STARTUP && phase != PREPARE)) return false;
    if (!all_gates_ready()) return true;
    if (phase == STARTUP) {
        phase = READY;
        publish();
        if (generation == token && phase == READY) emit_signal("startup_completed", token);
    } else {
        phase = ACTIVATE;
        publish();
        if (is_current(token) && phase == ACTIVATE) emit_signal("activation_requested", token);
    }
    return true;
}

bool OVLoadingLifecycle::fail(int64_t token, const String &reason, bool requires_restart) {
    if (token != generation || phase == IDLE || phase == FAILED || phase == CANCELLED) return false;
    restart_required = restart_required || requires_restart;
    phase = FAILED;
    detail.clear();
    detail["reason"] = reason;
    movement_blocked = true;
    emit_signal("movement_gate_changed", true);
    if (generation != token || phase != FAILED) return true;
    publish();
    if (generation == token && phase == FAILED) emit_signal("recovery_requested", token, reason);
    return true;
}

void OVLoadingLifecycle::cancel() {
    if (!on_scene_thread() || phase == IDLE || phase == CANCELLED) return;
    phase = CANCELLED;
    detail.clear();
    detail["reason"] = "cancelled";
    movement_blocked = true;
    const int64_t token = generation;
    emit_signal("movement_gate_changed", true);
    if (generation != token || phase != CANCELLED) return;
    publish();
    if (generation == token && phase == CANCELLED) emit_signal("recovery_requested", token, "cancelled");
}

int64_t OVLoadingLifecycle::retry() {
    if (!on_scene_thread() || (phase != FAILED && phase != CANCELLED) || restart_required) return -1;
    return begin_destination(destination, online);
}

Dictionary OVLoadingLifecycle::make_snapshot() const {
    static const char *names[] = {"idle", "startup", "acquire", "verify", "mount", "prepare", "activate", "ready", "failed", "cancelled"};
    Dictionary result;
    result["token"] = generation;
    result["stage"] = String(names[phase]);
    result["destination"] = destination.duplicate(true);
    result["gates"] = gates.duplicate();
    result["movement_blocked"] = movement_blocked;
    result["restart_required"] = restart_required;
    result["detail"] = detail.duplicate(true);
    return result;
}

Dictionary OVLoadingLifecycle::snapshot() const { return make_snapshot(); }
void OVLoadingLifecycle::publish() { emit_signal("changed", make_snapshot()); }

} // namespace godot
