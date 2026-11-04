#pragma once

#include <godot_cpp/classes/check_box.hpp>

namespace godot {

/// CheckBox that selects the converted GUI atlas icons for checked and held
/// states.
class OVGuiCheckbox : public CheckBox {
  GDCLASS(OVGuiCheckbox, CheckBox)

protected:
  static void _bind_methods();

public:
  void _ready() override;

private:
  bool held = false;
  void _set_held(bool value);
  void _on_toggled(bool value);
  void _refresh_icons();
};

} // namespace godot
