#pragma once

#include <godot_cpp/classes/node.hpp>
#include <godot_cpp/variant/callable.hpp>
#include <godot_cpp/variant/dictionary.hpp>

namespace godot {

/// Registry for named GUI commands. Invalid or absent handlers fail without
/// invocation.
class OVGuiCommands : public Node {
  GDCLASS(OVGuiCommands, Node)

protected:
  static void _bind_methods();

private:
  Dictionary handlers;

public:
  void register_handler(const String &key, const Callable &handler);
  bool has_handler(const String &key) const;
  bool invoke(const String &key);
};

} // namespace godot
