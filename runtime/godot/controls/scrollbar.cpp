#include "scrollbar.hpp"
#include <godot_cpp/classes/control.hpp>
#include <godot_cpp/classes/input_event_mouse_button.hpp>
#include <godot_cpp/classes/input_event_mouse_motion.hpp>
#include <godot_cpp/core/class_db.hpp>
namespace godot {
void OVGuiScrollbar::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_length"), &OVGuiScrollbar::length);
  ClassDB::bind_method(D_METHOD("_axis", "point"), &OVGuiScrollbar::axis);
  ClassDB::bind_method(D_METHOD("_piece_length", "index"),
                       &OVGuiScrollbar::piece_length);
  ClassDB::bind_method(D_METHOD("_enabled"), &OVGuiScrollbar::enabled);
  ClassDB::bind_method(D_METHOD("_geometry"), &OVGuiScrollbar::geometry);
  ClassDB::bind_method(D_METHOD("_rect", "start", "length"),
                       &OVGuiScrollbar::axis_rect);
  ClassDB::bind_method(D_METHOD("_paint", "base", "state", "target"),
                       &OVGuiScrollbar::paint);
  ClassDB::bind_method(D_METHOD("set_vertical", "value"),
                       &OVGuiScrollbar::set_vertical);
  ClassDB::bind_method(D_METHOD("is_vertical"), &OVGuiScrollbar::is_vertical);
  ADD_PROPERTY(PropertyInfo(Variant::BOOL, "vertical"), "set_vertical",
               "is_vertical");
  ClassDB::bind_method(D_METHOD("set_atlas_texture", "value"),
                       &OVGuiScrollbar::set_atlas_texture);
  ClassDB::bind_method(D_METHOD("get_atlas_texture"),
                       &OVGuiScrollbar::get_atlas_texture);
  ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "atlas_texture",
                            PROPERTY_HINT_RESOURCE_TYPE, "Texture2D"),
               "set_atlas_texture", "get_atlas_texture");
  ClassDB::bind_method(D_METHOD("set_rectangles", "value"),
                       &OVGuiScrollbar::set_rectangles);
  ClassDB::bind_method(D_METHOD("get_rectangles"),
                       &OVGuiScrollbar::get_rectangles);
  ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "rectangles",
                            PROPERTY_HINT_ARRAY_TYPE, "Rect2"),
               "set_rectangles", "get_rectangles");
  ClassDB::bind_method(D_METHOD("set_roles", "value"),
                       &OVGuiScrollbar::set_roles);
  ClassDB::bind_method(D_METHOD("get_roles"), &OVGuiScrollbar::get_roles);
  ADD_PROPERTY(PropertyInfo(Variant::PACKED_INT32_ARRAY, "roles"), "set_roles",
               "get_roles");
  ADD_SIGNAL(MethodInfo("scroll_input"));
}
void OVGuiScrollbar::_ready() {
  set_mouse_filter(Control::MOUSE_FILTER_STOP);
  set_focus_mode(Control::FOCUS_NONE);
  connect("value_changed", callable_mp(this, &OVGuiScrollbar::changed));
  connect("resized", callable_mp(this, &OVGuiScrollbar::resized_update));
  connect("mouse_exited", callable_mp(this, &OVGuiScrollbar::clear_hover));
}
double OVGuiScrollbar::length() const {
  return vertical ? get_size().y : get_size().x;
}
double OVGuiScrollbar::axis(const Vector2 &p) const {
  return vertical ? p.y : p.x;
}
double OVGuiScrollbar::piece_length(int32_t i) const {
  if (i < 0 || i >= rectangles.size())
    return 0;
  Rect2 r = rectangles[i];
  return vertical ? r.size.y : r.size.x;
}
bool OVGuiScrollbar::enabled() const {
  return get_max() - get_min() > get_page();
}
Vector4 OVGuiScrollbar::geometry() const {
  if (roles.size() != 6 || rectangles.is_empty())
    return Vector4();
  double first = piece_length(roles[0]), last = piece_length(roles[1]),
         track = MAX(0.0, length() - first - last),
         caps = piece_length(roles[3]) + piece_length(roles[5]);
  double thumb = MIN(
      track, MAX(caps, Math::round(track * get_page() /
                                   MAX(get_page(), get_max() - get_min()))));
  double offset = Math::round((track - thumb) * (get_value() - get_min()) /
                              MAX(1.0, get_max() - get_min() - get_page()));
  return Vector4(first, track, first + offset, thumb);
}
Rect2 OVGuiScrollbar::axis_rect(double start, double extent) const {
  return vertical ? Rect2(0, start, get_size().x, extent)
                  : Rect2(start, 0, extent, get_size().y);
}
void OVGuiScrollbar::paint(int32_t base, int32_t state, const Rect2 &target) {
  int32_t i = base + state;
  if (atlas_texture.is_valid() && i >= 0 && i < rectangles.size() &&
      target.has_area())
    draw_texture_rect_region(atlas_texture, target, rectangles[i]);
}
void OVGuiScrollbar::_draw() {
  if (roles.size() != 6 || rectangles.is_empty())
    return;
  Vector4 g = geometry();
  int state = enabled() ? 0 : 2;
  paint(roles[0], pressed != 0 ? state : 1, axis_rect(0, g.x));
  paint(roles[1], pressed != 1 ? state : 1,
        axis_rect(g.x + g.y, length() - g.x - g.y));
  if (!enabled()) {
    paint(roles[2], state, axis_rect(g.x, g.y));
    return;
  }
  paint(roles[2], state, axis_rect(g.x, g.z - g.x));
  paint(roles[2], state, axis_rect(g.z + g.w, g.x + g.y - g.z - g.w));
  int ts = (pressed == 2 || hover == 2) ? 1 : 0;
  double a = piece_length(roles[3]), b = piece_length(roles[5]);
  paint(roles[3], ts, axis_rect(g.z, a));
  paint(roles[4], ts, axis_rect(g.z + a, MAX(0.0, g.w - a - b)));
  paint(roles[5], ts, axis_rect(g.z + g.w - b, b));
}
void OVGuiScrollbar::_gui_input(const Ref<InputEvent> &e) {
  Vector4 g = geometry();
  auto *m = Object::cast_to<InputEventMouseMotion>(e.ptr());
  if (m) {
    double p = axis(m->get_position());
    hover = p >= g.z && p < g.z + g.w ? 2 : -1;
    if (drag_offset >= 0 && enabled()) {
      set_value(get_min() + (p - drag_offset - g.x) *
                                (get_max() - get_min() - get_page()) /
                                MAX(1.0, g.y - g.w));
      emit_signal("scroll_input");
    }
    queue_redraw();
    return;
  }
  auto *b = Object::cast_to<InputEventMouseButton>(e.ptr());
  if (!b)
    return;
  int button = b->get_button_index();
  if ((button == MOUSE_BUTTON_WHEEL_UP || button == MOUSE_BUTTON_WHEEL_DOWN) &&
      b->is_pressed()) {
    set_value(get_value() +
              (button == MOUSE_BUTTON_WHEEL_UP ? -24 : 24) * b->get_factor());
    emit_signal("scroll_input");
    accept_event();
  } else if (button == MOUSE_BUTTON_LEFT) {
    if (b->is_pressed() && enabled()) {
      double p = axis(b->get_position());
      if (p < g.x) {
        pressed = 0;
        set_value(get_value() - MAX(1.0, get_step()));
      } else if (p >= g.x + g.y) {
        pressed = 1;
        set_value(get_value() + MAX(1.0, get_step()));
      } else if (p >= g.z && p < g.z + g.w) {
        pressed = 2;
        drag_offset = p - g.z;
      } else
        set_value(get_value() + (p < g.z ? -get_page() : get_page()));
      emit_signal("scroll_input");
    } else {
      pressed = -1;
      drag_offset = -1;
    }
    queue_redraw();
    accept_event();
  }
}
void OVGuiScrollbar::changed(double) { queue_redraw(); }
void OVGuiScrollbar::resized_update() { queue_redraw(); }
void OVGuiScrollbar::clear_hover() {
  hover = -1;
  queue_redraw();
}
void OVGuiScrollbar::set_vertical(bool v) {
  vertical = v;
  queue_redraw();
}
bool OVGuiScrollbar::is_vertical() const { return vertical; }
void OVGuiScrollbar::set_atlas_texture(const Ref<Texture2D> &v) {
  atlas_texture = v;
  queue_redraw();
}
Ref<Texture2D> OVGuiScrollbar::get_atlas_texture() const {
  return atlas_texture;
}
void OVGuiScrollbar::set_rectangles(const Array &v) {
  rectangles = v;
  queue_redraw();
}
Array OVGuiScrollbar::get_rectangles() const { return rectangles; }
void OVGuiScrollbar::set_roles(const PackedInt32Array &v) {
  roles = v;
  queue_redraw();
}
PackedInt32Array OVGuiScrollbar::get_roles() const { return roles; }
} // namespace godot
