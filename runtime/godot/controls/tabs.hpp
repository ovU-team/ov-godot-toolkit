#pragma once
#include <godot_cpp/classes/control.hpp>
#include <godot_cpp/classes/input_event.hpp>
#include <godot_cpp/variant/array.hpp>
namespace godot {
class OVGuiTabs : public Control {
  GDCLASS(OVGuiTabs, Control)
protected:
  static void _bind_methods();

public:
  void _ready() override;
  void _draw() override;
  void _gui_input(const Ref<InputEvent> &) override;
  void refresh_tabs();
  int32_t get_tab_count() const;
  Control *get_tab_control(int32_t) const;
  Control *get_current_tab_control() const;
  void set_tab_title(int32_t, const String &);
  String get_tab_title(int32_t) const;
  void set_tab_disabled(int32_t, bool);
  bool is_tab_disabled(int32_t) const;
  Rect2 get_tab_rect(int32_t) const;
  void set_tab_alert(int32_t, bool);

private:
  Vector2 tab_size = Vector2(64, 20), margins, selected_offset, selected_space,
          label_offset, icon_size;
  bool bottom_tabs = false;
  int32_t bevel = 1, current_tab = 0, hovered = -1, pressed = -1;
  Ref<Texture2D> atlas_texture;
  Array rectangles;
  Color fill_color = Color(0, 0, 0, 0), border_color = Color(0, 0, 0, 0);
  Array pages, titles;
  Dictionary disabled;
  void apply_selection();
  int32_t tab_at(const Vector2 &) const;
  void clear_hover();
  void resized_update();
  void set_current_tab(int32_t);
  int32_t get_current_tab() const { return current_tab; }
#define DECL_VEC(n)                                                            \
  void set_##n(const Vector2 &);                                               \
  Vector2 get_##n() const
  DECL_VEC(tab_size);
  DECL_VEC(margins);
  DECL_VEC(selected_offset);
  DECL_VEC(selected_space);
  DECL_VEC(label_offset);
  DECL_VEC(icon_size);
#undef DECL_VEC
#define DECL_SIMPLE(T, n)                                                      \
  void set_##n(T);                                                             \
  T get_##n() const
  DECL_SIMPLE(bool, bottom_tabs);
  DECL_SIMPLE(int32_t, bevel);
  DECL_SIMPLE(Ref<Texture2D>, atlas_texture);
  DECL_SIMPLE(Array, rectangles);
  DECL_SIMPLE(Color, fill_color);
  DECL_SIMPLE(Color, border_color);
#undef DECL_SIMPLE
};
} // namespace godot
