#pragma once

#include <godot_cpp/classes/line_edit.hpp>

namespace godot {

/// LineEdit constrained to ASCII decimal digits while retaining native editing
/// signals.
class OVGuiNumericEdit : public LineEdit {
  GDCLASS(OVGuiNumericEdit, LineEdit)

protected:
  static void _bind_methods();

public:
  void _ready() override;

private:
  void _filter_digits(const String &value);
};

} // namespace godot
