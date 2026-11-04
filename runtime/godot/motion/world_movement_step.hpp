#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/dictionary.hpp>

namespace godot {

/** Sequential source-derived movement primitives over caller-owned queries. */
class OVWorldMovementStep : public RefCounted {
    GDCLASS(OVWorldMovementStep, RefCounted)
protected:
    static void _bind_methods();
public:
    static Dictionary advance(const Dictionary &states, const Dictionary &commands,
                              const Dictionary &queries, double seconds,
                              const Dictionary &prepared, int64_t event_limit = -1);
};

} // namespace godot
