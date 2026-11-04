#include "register_core.hpp"
#include "core_adapters.hpp"
#include "core_bindings.hpp"
#include <godot_cpp/core/class_db.hpp>
void register_core() {
    godot::ClassDB::register_class<godot::OVTimingScheduler>();
    godot::ClassDB::register_class<godot::OVSequentialMotion>();
    godot::ClassDB::register_class<godot::OVOrderedWorkers>();
}
