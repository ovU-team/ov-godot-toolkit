#include "tabs.hpp"
#include <godot_cpp/classes/font.hpp>
#include <godot_cpp/classes/input_event_mouse_button.hpp>
#include <godot_cpp/classes/input_event_mouse_motion.hpp>
#include <godot_cpp/core/class_db.hpp>
namespace godot {
void OVGuiTabs::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_apply_selection"),
                       &OVGuiTabs::apply_selection);
  ClassDB::bind_method(D_METHOD("_tab_at", "point"), &OVGuiTabs::tab_at);
  ClassDB::bind_method(D_METHOD("_clear_hover"), &OVGuiTabs::clear_hover);
  ClassDB::bind_method(D_METHOD("refresh_tabs"), &OVGuiTabs::refresh_tabs);
  ClassDB::bind_method(D_METHOD("get_tab_count"), &OVGuiTabs::get_tab_count);
  ClassDB::bind_method(D_METHOD("get_tab_control", "index"),
                       &OVGuiTabs::get_tab_control);
  ClassDB::bind_method(D_METHOD("get_current_tab_control"),
                       &OVGuiTabs::get_current_tab_control);
  ClassDB::bind_method(D_METHOD("set_tab_title", "index", "title"),
                       &OVGuiTabs::set_tab_title);
  ClassDB::bind_method(D_METHOD("get_tab_title", "index"),
                       &OVGuiTabs::get_tab_title);
  ClassDB::bind_method(D_METHOD("set_tab_disabled", "index", "disabled"),
                       &OVGuiTabs::set_tab_disabled);
  ClassDB::bind_method(D_METHOD("is_tab_disabled", "index"),
                       &OVGuiTabs::is_tab_disabled);
  ClassDB::bind_method(D_METHOD("get_tab_rect", "index"),
                       &OVGuiTabs::get_tab_rect);
  ClassDB::bind_method(D_METHOD("set_tab_alert", "index", "alert"),
                       &OVGuiTabs::set_tab_alert);
#define PROP(n, t)                                                             \
  ClassDB::bind_method(D_METHOD("set_" #n, "value"), &OVGuiTabs::set_##n);     \
  ClassDB::bind_method(D_METHOD("get_" #n), &OVGuiTabs::get_##n);              \
  ADD_PROPERTY(PropertyInfo(t, #n), "set_" #n, "get_" #n)
  PROP(tab_size, Variant::VECTOR2);
  PROP(margins, Variant::VECTOR2);
  PROP(selected_offset, Variant::VECTOR2);
  PROP(selected_space, Variant::VECTOR2);
  PROP(label_offset, Variant::VECTOR2);
  PROP(icon_size, Variant::VECTOR2);
  PROP(bottom_tabs, Variant::BOOL);
  PROP(bevel, Variant::INT);
  PROP(atlas_texture, Variant::OBJECT);
  PROP(rectangles, Variant::ARRAY);
  PROP(fill_color, Variant::COLOR);
  PROP(border_color, Variant::COLOR);
#undef PROP
  ClassDB::bind_method(D_METHOD("set_current_tab", "value"),
                       &OVGuiTabs::set_current_tab);
  ClassDB::bind_method(D_METHOD("get_current_tab"),
                       &OVGuiTabs::get_current_tab);
  ADD_PROPERTY(PropertyInfo(Variant::INT, "current_tab"), "set_current_tab",
               "get_current_tab");
  ADD_SIGNAL(MethodInfo("tab_changed", PropertyInfo(Variant::INT, "index")));
}
void OVGuiTabs::_ready() {
  connect("mouse_exited", callable_mp(this, &OVGuiTabs::clear_hover));
  connect("resized", callable_mp(this, &OVGuiTabs::resized_update));
  refresh_tabs();
}
void OVGuiTabs::refresh_tabs() {
  pages.clear();
  titles.clear();
  for (int i = 0; i < get_child_count(); i++) {
    Control *c = Object::cast_to<Control>(get_child(i));
    if (c && !c->has_meta("torque_auxiliary")) {
      pages.push_back(c);
      titles.push_back(c->has_meta("torque_tab_label")
                           ? String(c->get_meta("torque_tab_label"))
                       : c->has_meta("torque_tab_icon")
                           ? String("")
                           : String(c->get_name()));
    }
  }
  apply_selection();
}
void OVGuiTabs::apply_selection() {
  for (int i = 0; i < pages.size(); i++)
    Object::cast_to<Control>(pages[i])->set_visible(i == current_tab);
  queue_redraw();
  if (is_inside_tree())
    emit_signal("tab_changed", current_tab);
}
void OVGuiTabs::set_current_tab(int32_t v) {
  current_tab = v;
  apply_selection();
}
int32_t OVGuiTabs::get_tab_count() const { return pages.size(); }
Control *OVGuiTabs::get_tab_control(int32_t i) const {
  return i >= 0 && i < pages.size() ? Object::cast_to<Control>(pages[i])
                                    : nullptr;
}
Control *OVGuiTabs::get_current_tab_control() const {
  return get_tab_control(current_tab);
}
void OVGuiTabs::set_tab_title(int32_t i, const String &s) {
  if (i >= 0 && i < titles.size()) {
    titles[i] = s;
    queue_redraw();
  }
}
String OVGuiTabs::get_tab_title(int32_t i) const {
  return i >= 0 && i < titles.size() ? static_cast<String>(titles[i])
                                     : String();
}
void OVGuiTabs::set_tab_disabled(int32_t i, bool v) {
  disabled[i] = v;
  queue_redraw();
}
bool OVGuiTabs::is_tab_disabled(int32_t i) const {
  return bool(disabled.get(i, false));
}
void OVGuiTabs::set_tab_alert(int32_t i, bool v) {
  Control *c = get_tab_control(i);
  if (c) {
    c->set_meta("torque_tab_alert", v);
    queue_redraw();
  }
}
Rect2 OVGuiTabs::get_tab_rect(int32_t i) const {
  double l = margins.x > 0 && margins.x < 1
                 ? Math::round(margins.x * get_size().x)
                 : margins.x,
         r = margins.y > 0 && margins.y < 1
                 ? Math::round(margins.y * get_size().x)
                 : margins.y,
         w = tab_size.x;
  if (Math::is_zero_approx(w))
    w = (get_size().x - l - r) / MAX(1, pages.size());
  Vector2 pos(l + i * w, bottom_tabs ? get_size().y - tab_size.y : 0);
  if (i == current_tab)
    pos += selected_offset + selected_space;
  else if (i > current_tab)
    pos += selected_space * 2;
  return Rect2(pos, Vector2(w, tab_size.y));
}
int32_t OVGuiTabs::tab_at(const Vector2 &p) const {
  for (int i = 0; i < pages.size(); i++)
    if (get_tab_rect(i).has_point(p))
      return i;
  return -1;
}
void OVGuiTabs::clear_hover() {
  hovered = -1;
  queue_redraw();
}
void OVGuiTabs::resized_update() { queue_redraw(); }
void OVGuiTabs::_gui_input(const Ref<InputEvent> &e) {
  if (auto *m = Object::cast_to<InputEventMouseMotion>(e.ptr())) {
    hovered = tab_at(m->get_position());
    queue_redraw();
    return;
  }
  auto *b = Object::cast_to<InputEventMouseButton>(e.ptr());
  if (b && b->get_button_index() == MOUSE_BUTTON_LEFT) {
    if (b->is_pressed())
      pressed = tab_at(b->get_position());
    else if (pressed >= 0 && pressed == tab_at(b->get_position()) &&
             !is_tab_disabled(pressed)) {
      current_tab = pressed;
      pressed = -1;
      apply_selection();
    }
    queue_redraw();
  }
}
void OVGuiTabs::_draw() {
  Rect2 content(Vector2(0, bottom_tabs ? 0 : tab_size.y),
                Vector2(get_size().x, MAX(0.0, get_size().y - tab_size.y)));
  draw_rect(content, fill_color);
  if (bevel > 0)
    draw_rect(content, border_color, false, bevel);
  Ref<Font> font = get_theme_font("font", "Label");
  int fs = get_theme_font_size("font_size", "Label");
  for (int i = 0; i < pages.size(); i++) {
    Rect2 r = get_tab_rect(i);
    if (atlas_texture.is_valid() && !rectangles.is_empty()) {
      int state = (i == current_tab && rectangles.size() > 1) ? 1 : 0;
      if (i == hovered && state + 2 < rectangles.size())
        state += 2;
      if (i == pressed && state + 2 < rectangles.size())
        state += 2;
      if (state < rectangles.size())
        draw_texture_rect_region(atlas_texture, r, rectangles[state]);
    }
    Control *p = Object::cast_to<Control>(pages[i]);
    Ref<Texture2D> icon;
    if (p->has_meta("torque_tab_icon"))
      icon = p->get_meta("torque_tab_icon");
    if (p->has_meta("torque_tab_alert") &&
        bool(p->get_meta("torque_tab_alert")) &&
        p->has_meta("torque_tab_alert_icon"))
      icon = p->get_meta("torque_tab_alert_icon");
    Rect2 lr = r;
    if (icon.is_valid() && icon_size.x > 0 && icon_size.y > 0) {
      draw_texture_rect(icon,
                        Rect2(r.position + label_offset +
                                  Vector2((r.size.x - icon_size.x) / 2,
                                          (r.size.y - icon_size.y) / 2),
                              icon_size),
                        false);
      lr.position.x += icon_size.x;
      lr.size.x -= icon_size.x;
    }
    double baseline =
        (lr.size.y - font->get_height(fs)) / 2 + font->get_ascent(fs);
    draw_string(font, lr.position + label_offset + Vector2(0, baseline),
                static_cast<String>(titles[i]), HORIZONTAL_ALIGNMENT_CENTER,
                lr.size.x, fs, get_theme_color("font_color", "Label"));
  }
}
#define V2(n)                                                                  \
  void OVGuiTabs::set_##n(const Vector2 &v) {                                  \
    n = v;                                                                     \
    queue_redraw();                                                            \
  }                                                                            \
  Vector2 OVGuiTabs::get_##n() const { return n; }
V2(tab_size)
V2(margins)
V2(selected_offset)
V2(selected_space)
V2(label_offset) V2(icon_size)
#undef V2
#define SIMPLE(T, n)                                                           \
  void OVGuiTabs::set_##n(T v) {                                               \
    n = v;                                                                     \
    queue_redraw();                                                            \
  }                                                                            \
  T OVGuiTabs::get_##n() const { return n; }
    SIMPLE(bool, bottom_tabs) SIMPLE(int32_t, bevel)
        SIMPLE(Ref<Texture2D>, atlas_texture) SIMPLE(Array, rectangles)
            SIMPLE(Color, fill_color) SIMPLE(Color, border_color)
#undef SIMPLE
} // namespace godot
