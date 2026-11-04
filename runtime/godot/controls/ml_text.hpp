#pragma once
#include <godot_cpp/classes/control.hpp>
namespace godot {
class OVGuiMLText : public Control {
  GDCLASS(OVGuiMLText, Control)
protected:
  static void _bind_methods();

public:
  void _ready() override;
  void refresh_text();
  int32_t get_content_height() const;
  Array get_line_offsets() const;

private:
  Array paragraphs, labels;
  bool laying_out = false;
  int32_t content_height = 0;
  void layout();
  void set_paragraphs(const Array &);
  Array get_paragraphs() const;
};
} // namespace godot
