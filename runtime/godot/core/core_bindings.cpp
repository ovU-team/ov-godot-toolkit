#include "core_bindings.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/vector3.hpp>

#include <cmath>

namespace godot {
namespace {

native_core::Vec3 to_native_vec(const Vector3 &v) {
    return {v.x, v.y, v.z};
}

Vector3 to_godot_vec(const native_core::Vec3 &v) {
    return Vector3(v.x, v.y, v.z);
}

} // namespace

void OVOrderedWorkers::_bind_methods() {
    ClassDB::bind_method(D_METHOD("configure", "worker_count"), &OVOrderedWorkers::configure);
    ClassDB::bind_method(D_METHOD("get_worker_count"), &OVOrderedWorkers::get_worker_count);
    ClassDB::bind_method(D_METHOD("get_last_group_count"), &OVOrderedWorkers::get_last_group_count);
    ClassDB::bind_method(D_METHOD("step_interaction_groups", "actors", "seconds"), &OVOrderedWorkers::step_interaction_groups);
}

OVOrderedWorkers::OVOrderedWorkers() {
    pool = std::make_unique<native_core::OrderedWorkers>(1);
}

OVOrderedWorkers::~OVOrderedWorkers() = default;

bool OVOrderedWorkers::configure(int64_t worker_count) {
    if (worker_count < 1 || worker_count > static_cast<int64_t>(native_core::OrderedWorkers::maximum_worker_count)) {
        return false;
    }
    try {
        pool = std::make_unique<native_core::OrderedWorkers>(static_cast<std::size_t>(worker_count));
        return true;
    } catch (...) {
        return false;
    }
}

int64_t OVOrderedWorkers::get_worker_count() const {
    return pool ? static_cast<int64_t>(pool->worker_count()) : 0;
}

int64_t OVOrderedWorkers::get_last_group_count() const {
    return last_group_count;
}

Array OVOrderedWorkers::step_interaction_groups(const Array &actors, double seconds) {
    Array output;
    if (!pool || !(seconds > 0.0) || !std::isfinite(seconds)) {
        return output;
    }

    const int64_t count = actors.size();
    std::vector<native_core::InteractionActorInput> inputs;
    inputs.reserve(count);

    for (int64_t i = 0; i < count; ++i) {
        const Dictionary dict = actors[i];
        native_core::InteractionActorInput in;
        in.actor.id = String(dict.get("id", "")).utf8().get_data();

        in.actor.state.position = to_native_vec(dict.get("position", Vector3()));
        in.actor.state.velocity = to_native_vec(dict.get("velocity", Vector3()));
        in.actor.state.vertical_velocity = double(dict.get("vertical_velocity", 0.0));
        in.actor.state.grounded = bool(dict.get("grounded", false));
        in.actor.state.static_grounded = bool(dict.get("static_grounded", false));
        in.actor.state.player_grounded = bool(dict.get("player_grounded", false));
        in.actor.state.ceiling = bool(dict.get("ceiling", false));

        in.actor.intent = to_native_vec(dict.get("intent", Vector3()));
        in.actor.jump = bool(dict.get("jump", false));
        in.rooted = bool(dict.get("rooted", true));
        in.static_grounded = bool(dict.get("static_grounded", in.actor.state.grounded));

        inputs.push_back(in);
    }

    const auto groups = native_core::partition_interaction_groups(inputs, seconds);
    last_group_count = static_cast<int64_t>(groups.size());

    const auto step_results = native_core::advance_interaction_groups_ordered(inputs, seconds, *pool);

    for (int64_t i = 0; i < count; ++i) {
        Dictionary orig = actors[i];
        Dictionary out = orig.duplicate(true);
        const auto &res = step_results[i];
        out["ok"] = res.ok;
        if (!res.ok) {
            out["error"] = String(res.error.c_str());
        } else {
            out["position"] = to_godot_vec(res.state.position);
            out["velocity"] = to_godot_vec(res.state.velocity);
            out["vertical_velocity"] = res.state.vertical_velocity;
            out["grounded"] = res.state.grounded;
            out["static_grounded"] = res.state.static_grounded;
            out["player_grounded"] = res.state.player_grounded;
            out["ceiling"] = res.state.ceiling;
        }
        output.push_back(out);
    }

    return output;
}

} // namespace godot
