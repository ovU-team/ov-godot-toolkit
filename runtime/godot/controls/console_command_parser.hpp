#pragma once

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/string.hpp>

namespace godot {

/// Parser and autocomplete candidate generator for developer console commands.
class OVConsoleCommandParser : public RefCounted {
  GDCLASS(OVConsoleCommandParser, RefCounted)

protected:
  static void _bind_methods();

public:
  static Dictionary find_poi(const Dictionary &pois, const String &poi_query);
  static Dictionary get_autocomplete_candidates(const String &line,
                                                const Array &command_names,
                                                const Array &worlds,
                                                const Dictionary &pois);
  static Array parse_command_tokens(const String &line);
};

} // namespace godot
