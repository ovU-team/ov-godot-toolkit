#include "json_line_journal.hpp"

#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/json.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>

namespace godot {

void OVJsonLineJournal::_bind_methods() {
    ClassDB::bind_static_method("OVJsonLineJournal", D_METHOD("load_journal", "path", "apply_callback"), &OVJsonLineJournal::load_journal);
    ClassDB::bind_static_method("OVJsonLineJournal", D_METHOD("append_line", "path", "event"), &OVJsonLineJournal::append_line);
    ClassDB::bind_static_method("OVJsonLineJournal", D_METHOD("events_window", "raw_events", "after_seq", "byte_budget", "head_seq"), &OVJsonLineJournal::events_window);
}

String OVJsonLineJournal::load_journal(const String &path, const Callable &apply_callback) {
    if (!FileAccess::file_exists(path)) {
        return "";
    }
    const String content = FileAccess::get_file_as_string(path);
    if (content.is_empty() && FileAccess::get_open_error() != OK) {
        return "overlay_journal_unreadable";
    }
    const PackedStringArray lines = content.split("\n");
    for (int64_t i = 0; i < lines.size(); ++i) {
        const String line = lines[i].strip_edges();
        if (line.is_empty()) {
            continue;
        }
        Ref<JSON> parser;
        parser.instantiate();
        if (parser.is_null() || parser->parse(line) != OK) {
            return "overlay_journal_corrupt";
        }
        const Variant parsed = parser->get_data();
        Array items;
        if (parsed.get_type() == Variant::DICTIONARY) {
            items.append(parsed);
        } else if (parsed.get_type() == Variant::ARRAY) {
            items = parsed;
        } else {
            return "overlay_journal_corrupt";
        }
        for (int64_t j = 0; j < items.size(); ++j) {
            const Variant item_var = items[j];
            if (item_var.get_type() != Variant::DICTIONARY) {
                return "overlay_journal_corrupt";
            }
            const Dictionary event = item_var;
            if (apply_callback.is_valid()) {
                const Variant res = apply_callback.call(event);
                if (res.get_type() == Variant::BOOL) {
                    if (!bool(res)) {
                        return "overlay_journal_corrupt";
                    }
                } else if (res.get_type() == Variant::STRING) {
                    if (!String(res).is_empty()) {
                        return "overlay_journal_corrupt";
                    }
                }
            }
        }
    }
    return "";
}

bool OVJsonLineJournal::append_line(const String &path, const Dictionary &event) {
    if (path.is_empty()) {
        return false;
    }
    Ref<FileAccess> handle = FileAccess::open(path, FileAccess::READ_WRITE);
    if (handle.is_null()) {
        handle = FileAccess::open(path, FileAccess::WRITE);
    }
    if (handle.is_null()) {
        return false;
    }
    handle->seek_end();
    handle->store_line(JSON::stringify(event));
    handle->flush();
    const bool ok = (handle->get_error() == OK);
    handle->close();
    return ok;
}

Dictionary OVJsonLineJournal::events_window(const Array &raw_events, int64_t after_seq, int64_t byte_budget, int64_t head_seq) {
    Array events;
    int64_t through = after_seq;
    int64_t used = 0;
    bool complete = true;
    for (int64_t i = 0; i < raw_events.size(); ++i) {
        const Variant item_var = raw_events[i];
        if (item_var.get_type() != Variant::DICTIONARY) {
            continue;
        }
        const Dictionary item = item_var;
        const int64_t seq = int64_t(item.get("seq", 0));
        if (seq <= after_seq) {
            continue;
        }
        const int64_t size = int64_t(JSON::stringify(item).to_utf8_buffer().size()) + 1;
        if (!events.is_empty() && (used + size > byte_budget)) {
            complete = false;
            break;
        }
        events.append(item.duplicate(true));
        used += size;
        through = int64_t(item.get("seq", through));
    }
    Dictionary result;
    result["events"] = events;
    result["after_seq"] = after_seq;
    result["through_seq"] = through;
    result["head_seq"] = head_seq;
    result["complete"] = complete;
    return result;
}

} // namespace godot
