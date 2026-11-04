#pragma once
#include "scrollbar.hpp"
#include <godot_cpp/classes/control.hpp>
#include <godot_cpp/classes/input_event.hpp>
#include <godot_cpp/variant/dictionary.hpp>
namespace godot {
class OVGuiScroll : public Control {
  GDCLASS(OVGuiScroll, Control)
protected:
  static void _bind_methods();

public:
  void _ready() override;
  void _process(double) override;
  void _gui_input(const Ref<InputEvent> &) override;

private:
  Ref<Texture2D> atlas_texture;
  Array rectangles;
  PackedInt32Array vertical_roles, horizontal_roles;
  Vector2 child_margin;
  int32_t horizontal_mode = 1, vertical_mode = 1;
  bool left_scroll = false, stick_bottom = false, auto_bottom = false,
       will_first_respond = false;
  double vertical_thickness = 18, horizontal_thickness = 18;
  OVGuiScrollbar *vertical = nullptr, *horizontal = nullptr;
  Rect2 client_rect;
  Dictionary origins;
  Vector2 last_extent;
  Vector2 content_extent();
  void apply_scroll();
  void on_vertical(double);
  void on_horizontal(double);
  void resized_update();

public:
  void refresh_scroll();
  Range *get_v_scroll_bar() const;
  Range *get_h_scroll_bar() const;
  Rect2 get_client_rect() const;
  void set_content_origin(Control *, const Vector2 &);
#define DECL(type, name, cap)                                                  \
  void set_##name(const type &);                                               \
  type get_##name() const
  DECL(Ref<Texture2D>, atlas_texture, AtlasTexture);
  DECL(Array, rectangles, Rectangles);
  DECL(PackedInt32Array, vertical_roles, VerticalRoles);
  DECL(PackedInt32Array, horizontal_roles, HorizontalRoles);
  DECL(Vector2, child_margin, ChildMargin);
#undef DECL
  void set_horizontal_mode(int32_t);
  int32_t get_horizontal_mode() const;
  void set_vertical_mode(int32_t);
  int32_t get_vertical_mode() const;
#define BOOL_PROP(name)                                                        \
  void set_##name(bool);                                                       \
  bool is_##name() const
  BOOL_PROP(left_scroll);
  BOOL_PROP(stick_bottom);
  BOOL_PROP(auto_bottom);
  BOOL_PROP(will_first_respond);
#undef BOOL_PROP
  void set_vertical_thickness(double);
  double get_vertical_thickness() const;
  void set_horizontal_thickness(double);
  double get_horizontal_thickness() const;
  int32_t get_scroll_vertical() const;
  int32_t get_scroll_horizontal() const;
  void set_scroll_vertical(int32_t);
  void set_scroll_horizontal(int32_t);
};
} // namespace godot
