#include "scroll.hpp"
#include <godot_cpp/classes/input_event_mouse_button.hpp>
#include <godot_cpp/core/class_db.hpp>
namespace godot {
void OVGuiScroll::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_content_extent"),
                       &OVGuiScroll::content_extent);
  ClassDB::bind_method(D_METHOD("_apply_scroll"), &OVGuiScroll::apply_scroll);
#define BIND(p, t)                                                             \
  ClassDB::bind_method(D_METHOD("set_" #p, "value"), &OVGuiScroll::set_##p);   \
  ClassDB::bind_method(D_METHOD("get_" #p), &OVGuiScroll::get_##p);            \
  ADD_PROPERTY(PropertyInfo(t, #p), "set_" #p, "get_" #p)
  BIND(atlas_texture, Variant::OBJECT);
  BIND(rectangles, Variant::ARRAY);
  BIND(vertical_roles, Variant::PACKED_INT32_ARRAY);
  BIND(horizontal_roles, Variant::PACKED_INT32_ARRAY);
  BIND(child_margin, Variant::VECTOR2);
  BIND(horizontal_mode, Variant::INT);
  BIND(vertical_mode, Variant::INT);
  BIND(vertical_thickness, Variant::FLOAT);
  BIND(horizontal_thickness, Variant::FLOAT);
  BIND(scroll_vertical, Variant::INT);
  BIND(scroll_horizontal, Variant::INT);
#define BIND_BOOL(p)                                                           \
  ClassDB::bind_method(D_METHOD("set_" #p, "value"), &OVGuiScroll::set_##p);   \
  ClassDB::bind_method(D_METHOD("is_" #p), &OVGuiScroll::is_##p);              \
  ADD_PROPERTY(PropertyInfo(Variant::BOOL, #p), "set_" #p, "is_" #p)
  BIND_BOOL(left_scroll);
  BIND_BOOL(stick_bottom);
  BIND_BOOL(auto_bottom);
  BIND_BOOL(will_first_respond);
#undef BIND_BOOL
#undef BIND
  ClassDB::bind_method(D_METHOD("refresh_scroll"),
                       &OVGuiScroll::refresh_scroll);
  ClassDB::bind_method(D_METHOD("get_client_rect"),
                       &OVGuiScroll::get_client_rect);
  ClassDB::bind_method(D_METHOD("get_v_scroll_bar"),
                       &OVGuiScroll::get_v_scroll_bar);
  ClassDB::bind_method(D_METHOD("get_h_scroll_bar"),
                       &OVGuiScroll::get_h_scroll_bar);
  ClassDB::bind_method(D_METHOD("set_content_origin", "control", "origin"),
                       &OVGuiScroll::set_content_origin);
  ADD_SIGNAL(
      MethodInfo("client_rect_changed", PropertyInfo(Variant::RECT2, "rect")));
}
void OVGuiScroll::_ready() {
  set_clip_contents(true);
  set_focus_mode(will_first_respond ? FOCUS_ALL : FOCUS_NONE);
  if (vertical_roles.size() == 6 && horizontal_roles.size() == 6 &&
      vertical_roles[2] >= 0 && vertical_roles[2] < rectangles.size() &&
      horizontal_roles[2] >= 0 && horizontal_roles[2] < rectangles.size()) {
    vertical_thickness =
        static_cast<Rect2>(rectangles[vertical_roles[2]]).size.x;
    horizontal_thickness =
        static_cast<Rect2>(rectangles[horizontal_roles[2]]).size.y;
  }
  vertical = memnew(OVGuiScrollbar);
  vertical->set_vertical(true);
  vertical->set_roles(vertical_roles);
  horizontal = memnew(OVGuiScrollbar);
  horizontal->set_vertical(false);
  horizontal->set_roles(horizontal_roles);
  for (OVGuiScrollbar *s : {vertical, horizontal}) {
    s->set_atlas_texture(atlas_texture);
    s->set_rectangles(rectangles);
    s->set_step(1);
    s->set_meta("torque_auxiliary", true);
    s->set_theme(get_theme());
    add_child(s);
  }
  vertical->connect("value_changed",
                    callable_mp(this, &OVGuiScroll::on_vertical));
  horizontal->connect("value_changed",
                      callable_mp(this, &OVGuiScroll::on_horizontal));
  connect("resized", callable_mp(this, &OVGuiScroll::resized_update));
  refresh_scroll();
}
void OVGuiScroll::_process(double) {
  if (content_extent() != last_extent)
    refresh_scroll();
}
Vector2 OVGuiScroll::content_extent() {
  Vector2 out;
  for (int i = 0; i < get_child_count(); ++i) {
    Node *n = get_child(i);
    Control *c = Object::cast_to<Control>(n);
    if (c && !c->has_meta("torque_auxiliary")) {
      int64_t id = c->get_instance_id();
      if (!origins.has(id))
        origins[id] = c->get_position();
      out = out.max(static_cast<Vector2>(origins[id]) - child_margin +
                    c->get_size().max(c->get_custom_minimum_size()));
    }
  }
  return out;
}
void OVGuiScroll::refresh_scroll() {
  if (!vertical || !horizontal)
    return;
  Vector2 extent = content_extent();
  bool at_bottom = Math::is_equal_approx(
      vertical->get_value(),
      MAX(0.0, vertical->get_max() - vertical->get_page()));
  Vector2 outer = (get_size() - child_margin * 2).max(Vector2());
  bool vs = vertical_mode == 2, hs = horizontal_mode == 2;
  for (int i = 0; i < 3; i++) {
    Vector2 avail = outer - Vector2(vs ? vertical_thickness : 0,
                                    hs ? horizontal_thickness : 0);
    vs = vertical_mode == 2 || (vertical_mode == 1 && extent.y > avail.y + 0.5);
    hs = horizontal_mode == 2 ||
         (horizontal_mode == 1 && extent.x > avail.x + 0.5);
  }
  Vector2 client = (outer - Vector2(vs ? vertical_thickness : 0,
                                    hs ? horizontal_thickness : 0))
                       .max(Vector2());
  vertical->set_visible(vs);
  horizontal->set_visible(hs);
  vertical->set_position(
      Vector2(left_scroll ? 0 : get_size().x - vertical_thickness, 0));
  vertical->set_size(
      Vector2(vertical_thickness,
              MAX(0.0, get_size().y - (hs ? horizontal_thickness : 0))));
  horizontal->set_position(Vector2(left_scroll && vs ? vertical_thickness : 0,
                                   get_size().y - horizontal_thickness));
  horizontal->set_size(
      Vector2(MAX(0.0, get_size().x - (vs ? vertical_thickness : 0)),
              horizontal_thickness));
  Rect2 next(child_margin +
                 Vector2(vs && left_scroll ? vertical_thickness : 0, 0),
             client);
  if (next != client_rect) {
    client_rect = next;
    emit_signal("client_rect_changed", client_rect);
  }
  vertical->set_max(MAX(client.y, extent.y));
  vertical->set_page(MAX(0.0, client.y));
  horizontal->set_max(MAX(client.x, extent.x));
  horizontal->set_page(MAX(0.0, client.x));
  if (extent.y > last_extent.y && (auto_bottom || (stick_bottom && at_bottom)))
    vertical->set_value(vertical->get_max() - vertical->get_page());
  last_extent = extent;
  apply_scroll();
  vertical->move_to_front();
  horizontal->move_to_front();
}
void OVGuiScroll::apply_scroll() {
  for (int i = 0; i < get_child_count(); i++) {
    Control *c = Object::cast_to<Control>(get_child(i));
    if (c && !c->has_meta("torque_auxiliary") &&
        origins.has(c->get_instance_id()))
      c->set_position(static_cast<Vector2>(origins[c->get_instance_id()]) -
                      Vector2(get_scroll_horizontal(), get_scroll_vertical()));
  }
}
void OVGuiScroll::on_vertical(double v) { set_scroll_vertical(int(v)); }
void OVGuiScroll::on_horizontal(double v) { set_scroll_horizontal(int(v)); }
void OVGuiScroll::resized_update() { refresh_scroll(); }
void OVGuiScroll::_gui_input(const Ref<InputEvent> &e) {
  auto *b = Object::cast_to<InputEventMouseButton>(e.ptr());
  if (b && b->is_pressed()) {
    if (will_first_respond)
      grab_focus();
    if (b->get_button_index() == MOUSE_BUTTON_WHEEL_DOWN) {
      vertical->set_value(vertical->get_value() + 24 * b->get_factor());
      accept_event();
    } else if (b->get_button_index() == MOUSE_BUTTON_WHEEL_UP) {
      vertical->set_value(vertical->get_value() - 24 * b->get_factor());
      accept_event();
    }
  }
}
Range *OVGuiScroll::get_v_scroll_bar() const { return vertical; }
Range *OVGuiScroll::get_h_scroll_bar() const { return horizontal; }
Rect2 OVGuiScroll::get_client_rect() const { return client_rect; }
void OVGuiScroll::set_content_origin(Control *c, const Vector2 &o) {
  if (c) {
    origins[c->get_instance_id()] = o;
    apply_scroll();
  }
}
#define ACCESS(type, name)                                                     \
  void OVGuiScroll::set_##name(const type &v) {                                \
    name = v;                                                                  \
    if (is_inside_tree())                                                      \
      refresh_scroll();                                                        \
  }                                                                            \
  type OVGuiScroll::get_##name() const { return name; }
ACCESS(Ref<Texture2D>, atlas_texture)
ACCESS(Array, rectangles)
ACCESS(PackedInt32Array, vertical_roles)
ACCESS(PackedInt32Array, horizontal_roles)
ACCESS(Vector2, child_margin)
#undef ACCESS
#define INTACC(name)                                                           \
  void OVGuiScroll::set_##name(int32_t v) {                                    \
    name = v;                                                                  \
    refresh_scroll();                                                          \
  }                                                                            \
  int32_t OVGuiScroll::get_##name() const { return name; }
INTACC(horizontal_mode)
INTACC(vertical_mode)
#undef INTACC
#define BOOLACC(name)                                                          \
  void OVGuiScroll::set_##name(bool v) {                                       \
    name = v;                                                                  \
    refresh_scroll();                                                          \
  }                                                                            \
  bool OVGuiScroll::is_##name() const { return name; }
    BOOLACC(left_scroll) BOOLACC(stick_bottom) BOOLACC(auto_bottom)
        BOOLACC(will_first_respond)
#undef BOOLACC
            void OVGuiScroll::set_vertical_thickness(double v) {
  vertical_thickness = v;
  refresh_scroll();
}
double OVGuiScroll::get_vertical_thickness() const {
  return vertical_thickness;
}
void OVGuiScroll::set_horizontal_thickness(double v) {
  horizontal_thickness = v;
  refresh_scroll();
}
double OVGuiScroll::get_horizontal_thickness() const {
  return horizontal_thickness;
}
int32_t OVGuiScroll::get_scroll_vertical() const {
  return vertical ? int(vertical->get_value()) : 0;
}
int32_t OVGuiScroll::get_scroll_horizontal() const {
  return horizontal ? int(horizontal->get_value()) : 0;
}
void OVGuiScroll::set_scroll_vertical(int32_t v) {
  if (vertical)
    vertical->set_value(MAX(0, v));
  apply_scroll();
}
void OVGuiScroll::set_scroll_horizontal(int32_t v) {
  if (horizontal)
    horizontal->set_value(MAX(0, v));
  apply_scroll();
}
} // namespace godot
