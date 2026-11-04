#include "commands.hpp"

#include <godot_cpp/core/class_db.hpp>

namespace godot {
void OVGuiCommands::_bind_methods() {
  ClassDB::bind_method(D_METHOD("register_handler", "key", "handler"),
                       &OVGuiCommands::register_handler);
  ClassDB::bind_method(D_METHOD("has_handler", "key"),
                       &OVGuiCommands::has_handler);
  ClassDB::bind_method(D_METHOD("invoke", "key"), &OVGuiCommands::invoke);
  ADD_SIGNAL(
      MethodInfo("handler_registered", PropertyInfo(Variant::STRING, "key")));
}

void OVGuiCommands::register_handler(const String &key,
                                     const Callable &handler) {
  if (key.is_empty() || !handler.is_valid()) {
    return;
  }
  handlers[key] = handler;
  emit_signal("handler_registered", key);
}

bool OVGuiCommands::has_handler(const String &key) const {
  if (!handlers.has(key)) {
    return false;
  }
  return static_cast<Callable>(handlers[key]).is_valid();
}

bool OVGuiCommands::invoke(const String &key) {
  if (!has_handler(key)) {
    return false;
  }
  static_cast<Callable>(handlers[key]).call();
  return true;
}
} // namespace godot
