#pragma once

#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/variant.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/** Failure result shared by the motion adapters: {"ok": false, "error": code}. */
Dictionary motion_error(const String &code);

} // namespace godot
