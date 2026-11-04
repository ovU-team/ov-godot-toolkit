#include "console_command_parser.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>

namespace godot {

void OVConsoleCommandParser::_bind_methods() {
  ClassDB::bind_static_method(
      "OVConsoleCommandParser",
      D_METHOD("find_poi", "pois", "poi_query"),
      &OVConsoleCommandParser::find_poi);
  ClassDB::bind_static_method(
      "OVConsoleCommandParser",
      D_METHOD("get_autocomplete_candidates", "line", "command_names", "worlds", "pois"),
      &OVConsoleCommandParser::get_autocomplete_candidates);
  ClassDB::bind_static_method(
      "OVConsoleCommandParser",
      D_METHOD("parse_command_tokens", "line"),
      &OVConsoleCommandParser::parse_command_tokens);
  ClassDB::bind_static_method(
      "OVConsoleCommandParser",
      D_METHOD("tokenize_command", "line"),
      &OVConsoleCommandParser::parse_command_tokens);
}

Dictionary OVConsoleCommandParser::find_poi(const Dictionary &pois, const String &poi_query) {
  String q = poi_query.strip_edges().to_lower();
  if (q.is_empty()) {
    Dictionary res;
    res["ok"] = false;
    res["error"] = "empty_poi_query";
    return res;
  }

  Array keys = pois.keys();

  // Pass 1: exact case-insensitive match
  for (int64_t i = 0; i < keys.size(); ++i) {
    Variant key = keys[i];
    String name = String(key);
    if (name.to_lower() == q) {
      Dictionary res;
      res["ok"] = true;
      res["name"] = name;
      res["position"] = pois[key];
      return res;
    }
  }

  // Pass 2: prefix match
  for (int64_t i = 0; i < keys.size(); ++i) {
    Variant key = keys[i];
    String name = String(key);
    if (name.to_lower().begins_with(q)) {
      Dictionary res;
      res["ok"] = true;
      res["name"] = name;
      res["position"] = pois[key];
      return res;
    }
  }

  // Pass 3: substring match
  for (int64_t i = 0; i < keys.size(); ++i) {
    Variant key = keys[i];
    String name = String(key);
    if (name.to_lower().contains(q)) {
      Dictionary res;
      res["ok"] = true;
      res["name"] = name;
      res["position"] = pois[key];
      return res;
    }
  }

  Dictionary res;
  res["ok"] = false;
  res["error"] = "poi_not_found";
  return res;
}

Dictionary OVConsoleCommandParser::get_autocomplete_candidates(const String &line,
                                                               const Array &command_names,
                                                               const Array &worlds,
                                                               const Dictionary &pois) {
  String stripped = line.strip_edges(true, false);
  bool trailing_space = line.ends_with(" ");
  PackedStringArray raw_parts = stripped.split(" ", false);
  Array parts;
  for (int64_t i = 0; i < raw_parts.size(); ++i) {
    String p = raw_parts[i];
    if (!p.is_empty()) {
      parts.append(p);
    }
  }

  if (parts.is_empty()) {
    Dictionary res;
    res["token_index"] = int64_t(0);
    res["prefix"] = String("");
    res["candidates"] = command_names.duplicate();
    res["completed_prefix"] = String("");
    return res;
  }

  if (parts.size() == 1 && !trailing_space) {
    String prefix = String(parts[0]).to_lower();
    Array matches;
    for (int64_t i = 0; i < command_names.size(); ++i) {
      String cmd = String(command_names[i]);
      if (cmd.begins_with(prefix)) {
        matches.append(cmd);
      }
    }
    Dictionary res;
    res["token_index"] = int64_t(0);
    res["prefix"] = prefix;
    res["candidates"] = matches;
    res["completed_prefix"] = String("");
    return res;
  }

  String cmd = String(parts[0]).to_lower();
  int64_t arg_index = trailing_space ? parts.size() : (parts.size() - 1);
  String arg_prefix = trailing_space ? String("") : String(parts[parts.size() - 1]).to_lower();
  String base_prefix;
  if (trailing_space) {
    base_prefix = line;
  } else {
    int64_t last_space_idx = line.rfind(" ");
    base_prefix = line.substr(0, last_space_idx + 1);
  }

  Array candidates;
  if (cmd == "tp") {
    if (arg_index == 1) {
      Array poi_keys = pois.keys();
      for (int64_t i = 0; i < poi_keys.size(); ++i) {
        String p_name = String(poi_keys[i]);
        if (arg_prefix.is_empty() || p_name.to_lower().begins_with(arg_prefix)) {
          candidates.append(p_name);
        }
      }
    }
  } else if (cmd == "world") {
    if (arg_index == 1) {
      for (int64_t i = 0; i < worlds.size(); ++i) {
        String w = String(worlds[i]);
        if (arg_prefix.is_empty() || w.to_lower().begins_with(arg_prefix)) {
          candidates.append(w);
        }
      }
    }
  } else if (cmd == "noclip" || cmd == "perf") {
    if (arg_index == 1) {
      Array options;
      options.append("on");
      options.append("off");
      for (int64_t i = 0; i < options.size(); ++i) {
        String opt = String(options[i]);
        if (arg_prefix.is_empty() || opt.begins_with(arg_prefix)) {
          candidates.append(opt);
        }
      }
    }
  } else if (cmd == "help") {
    if (arg_index == 1) {
      for (int64_t i = 0; i < command_names.size(); ++i) {
        String c = String(command_names[i]);
        if (arg_prefix.is_empty() || c.begins_with(arg_prefix)) {
          candidates.append(c);
        }
      }
    }
  }

  Dictionary res;
  res["token_index"] = arg_index;
  res["prefix"] = arg_prefix;
  res["candidates"] = candidates;
  res["completed_prefix"] = base_prefix;
  return res;
}

Array OVConsoleCommandParser::parse_command_tokens(const String &line) {
  String raw = line.strip_edges();
  if (raw.is_empty()) {
    return Array();
  }

  PackedStringArray split_tokens = raw.split(" ", false);
  Array tokens;
  for (int64_t i = 0; i < split_tokens.size(); ++i) {
    String t = split_tokens[i];
    if (!t.is_empty()) {
      tokens.append(t);
    }
  }
  return tokens;
}

} // namespace godot
