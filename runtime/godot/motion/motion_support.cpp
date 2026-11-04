#include "motion_support.hpp"

namespace godot {

Dictionary motion_error(const String &code) {
    Dictionary result;
    result["ok"] = false;
    result["error"] = code;
    return result;
}

} // namespace godot
