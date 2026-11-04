#pragma once
#include <godot_cpp/classes/control.hpp>
#include <godot_cpp/variant/packed_int32_array.hpp>
namespace godot {
class OVGuiTextList : public Control {
  GDCLASS(OVGuiTextList, Control)
protected:
  static void _bind_methods();

public:
  void _ready() override;
  void _draw() override;
  void _gui_input(const Ref<InputEvent> &) override;
  int32_t add_item(const String &,
                   const Ref<Texture2D> &icon = Ref<Texture2D>(),
                   bool selectable = true);
  void clear();
  int32_t get_item_count() const;
  String get_item_text(int32_t) const;
  void set_item_text(int32_t, const String &);
  void select(int32_t, bool single = true);
  PackedInt32Array get_selected_items() const;
  double get_row_height() const;

private:
  PackedInt32Array column_offsets = PackedInt32Array({0});
  bool fit_parent_width = false, resize_cell = true;
  Array items;
  int32_t selected = -1;
  void fit_parent();
  void set_column_offsets(const PackedInt32Array &);
  PackedInt32Array get_column_offsets() const;
  void set_fit_parent_width(bool);
  bool is_fit_parent_width() const;
  void set_resize_cell(bool);
  bool is_resize_cell() const;
};
} // namespace godot
