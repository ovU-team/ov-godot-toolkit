#pragma once

#include "native_core/ordered_workers.hpp"

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>

#include <memory>

namespace godot {

class OVOrderedWorkers : public RefCounted {
    GDCLASS(OVOrderedWorkers, RefCounted)

    std::unique_ptr<native_core::OrderedWorkers> pool;
    int64_t last_group_count = 0;

protected:
    static void _bind_methods();

public:
    OVOrderedWorkers();
    ~OVOrderedWorkers() override;

    bool configure(int64_t worker_count);
    int64_t get_worker_count() const;
    int64_t get_last_group_count() const;
    Array step_interaction_groups(const Array &actors, double seconds);
};

} // namespace godot
