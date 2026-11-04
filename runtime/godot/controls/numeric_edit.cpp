#include "numeric_edit.hpp"

#include <godot_cpp/core/class_db.hpp>

namespace godot {
void OVGuiNumericEdit::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_filter_digits", "value"),
                       &OVGuiNumericEdit::_filter_digits);
}

void OVGuiNumericEdit::_ready() {
  connect("text_changed", callable_mp(this, &OVGuiNumericEdit::_filter_digits));
  _filter_digits(get_text());
}

void OVGuiNumericEdit::_filter_digits(const String &value) {
  String filtered;
  int32_t caret_before = 0;
  const int32_t caret = get_caret_column();
  for (int32_t index = 0; index < value.length(); ++index) {
    const char32_t code = value[index];
    if (code >= '0' && code <= '9') {
      filtered += value.substr(index, 1);
      if (index < caret) {
        ++caret_before;
      }
    }
  }
  if (filtered != value) {
    set_text(filtered);
    set_caret_column(caret_before);
  }
}
} // namespace godot
