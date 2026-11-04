#include "checkbox.hpp"

#include <godot_cpp/classes/theme.hpp>
#include <godot_cpp/core/class_db.hpp>

namespace godot {
void OVGuiCheckbox::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_set_held", "value"),
                       &OVGuiCheckbox::_set_held);
  ClassDB::bind_method(D_METHOD("_refresh_icons"),
                       &OVGuiCheckbox::_refresh_icons);
}

void OVGuiCheckbox::_ready() {
  connect("button_down",
          callable_mp(this, &OVGuiCheckbox::_set_held).bind(true));
  connect("button_up",
          callable_mp(this, &OVGuiCheckbox::_set_held).bind(false));
  connect("toggled", callable_mp(this, &OVGuiCheckbox::_on_toggled));
  _refresh_icons();
}

void OVGuiCheckbox::_set_held(bool value) {
  held = value;
  _refresh_icons();
}

void OVGuiCheckbox::_on_toggled(bool) { _refresh_icons(); }

void OVGuiCheckbox::_refresh_icons() {
  Ref<Theme> current_theme = get_theme();
  if (current_theme.is_null()) {
    return;
  }
  const StringName states[] = {"unchecked", "checked"};
  for (const StringName &state : states) {
    const StringName source = String(held ? "held_" : "") + String(state);
    Ref<Texture2D> texture = current_theme->get_icon(source, "CheckBox");
    add_theme_icon_override(state, texture);
    add_theme_icon_override(StringName("radio_") + state, texture);
  }
}
} // namespace godot
