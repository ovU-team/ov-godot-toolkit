#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/callable.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/**
 * Reusable JSON-line journal helper for replay loading, appending, and
 * byte-budgeted event windowing.
 */
class OVJsonLineJournal : public RefCounted {
    GDCLASS(OVJsonLineJournal, RefCounted)

protected:
    static void _bind_methods();

public:
    static String load_journal(const String &path, const Callable &apply_callback);
    static bool append_line(const String &path, const Dictionary &event);
    static Dictionary events_window(const Array &raw_events, int64_t after_seq, int64_t byte_budget, int64_t head_seq);
};

} // namespace godot
