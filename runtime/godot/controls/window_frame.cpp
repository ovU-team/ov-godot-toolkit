#include "window_frame.hpp"

#include <godot_cpp/core/class_db.hpp>

namespace godot {
OVGuiWindowFrame::OVGuiWindowFrame() {
  fill_colors.push_back(Color(0, 0, 0, 0));
}

void OVGuiWindowFrame::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_piece", "index", "destination", "inset"),
                       &OVGuiWindowFrame::_piece, DEFVAL(Vector2()));
  ClassDB::bind_method(D_METHOD("set_atlas_texture", "value"),
                       &OVGuiWindowFrame::set_atlas_texture);
  ClassDB::bind_method(D_METHOD("get_atlas_texture"),
                       &OVGuiWindowFrame::get_atlas_texture);
  ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "atlas_texture",
                            PROPERTY_HINT_RESOURCE_TYPE, "Texture2D"),
               "set_atlas_texture", "get_atlas_texture");
  ClassDB::bind_method(D_METHOD("set_rectangles", "value"),
                       &OVGuiWindowFrame::set_rectangles);
  ClassDB::bind_method(D_METHOD("get_rectangles"),
                       &OVGuiWindowFrame::get_rectangles);
  ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "rectangles",
                            PROPERTY_HINT_ARRAY_TYPE, "Rect2"),
               "set_rectangles", "get_rectangles");
#define BIND_SIMPLE(type, prop, setter, getter)                                \
  ClassDB::bind_method(D_METHOD(#setter, "value"), &OVGuiWindowFrame::setter); \
  ClassDB::bind_method(D_METHOD(#getter), &OVGuiWindowFrame::getter);          \
  ADD_PROPERTY(PropertyInfo(type, prop), #setter, #getter)
  BIND_SIMPLE(Variant::PACKED_COLOR_ARRAY, "fill_colors", set_fill_colors,
              get_fill_colors);
  BIND_SIMPLE(Variant::PACKED_INT32_ARRAY, "active_title", set_active_title,
              get_active_title);
  BIND_SIMPLE(Variant::PACKED_INT32_ARRAY, "inactive_title", set_inactive_title,
              get_inactive_title);
  BIND_SIMPLE(Variant::PACKED_INT32_ARRAY, "borders", set_borders, get_borders);
  BIND_SIMPLE(Variant::INT, "expected_rectangles", set_expected_rectangles,
              get_expected_rectangles);
  BIND_SIMPLE(Variant::BOOL, "active", set_active, is_active);
#undef BIND_SIMPLE
}

void OVGuiWindowFrame::_queue_redraw() { queue_redraw(); }

void OVGuiWindowFrame::_ready() {
  set_mouse_filter(MOUSE_FILTER_IGNORE);
  connect("resized", callable_mp(this, &OVGuiWindowFrame::_queue_redraw));
}

void OVGuiWindowFrame::_draw() {
  if (atlas_texture.is_null() || rectangles.size() != expected_rectangles ||
      active_title.size() != 3 || inactive_title.size() != 3 ||
      borders.size() != 5)
    return;
  const PackedInt32Array title = active ? active_title : inactive_title;
  const int32_t indices[] = {title[0],   title[1],   title[2],   borders[0],
                             borders[1], borders[2], borders[3], borders[4]};
  for (int32_t index : indices) {
    if (index < 0 || index >= rectangles.size())
      return;
  }
  const int32_t top = title[0];
  const double left_width = static_cast<Rect2>(rectangles[borders[0]]).size.x;
  const double right_width = static_cast<Rect2>(rectangles[borders[1]]).size.x;
  const double top_height = static_cast<Rect2>(rectangles[title[2]]).size.y;
  const double bottom_height =
      static_cast<Rect2>(rectangles[borders[3]]).size.y;
  const Rect2 center(
      Vector2(left_width, top_height),
      Vector2(MAX(0.0, get_size().x - left_width - right_width),
              MAX(0.0, get_size().y - top_height - bottom_height)));
  if (fill_colors.size() == 4) {
    PackedVector2Array points;
    points.push_back(center.position);
    points.push_back(center.position + Vector2(center.size.x, 0));
    points.push_back(center.get_end());
    points.push_back(center.position + Vector2(0, center.size.y));
    draw_polygon(points, fill_colors);
  } else if (!fill_colors.is_empty()) {
    draw_rect(center, fill_colors[0]);
  }
  const Rect2 top_rect = rectangles[top];
  const Rect2 title_right = rectangles[title[1]];
  const Rect2 bottom_left = rectangles[borders[2]];
  const Rect2 bottom_right = rectangles[borders[4]];
  _piece(top, Rect2(Vector2(), top_rect.size));
  _piece(title[1], Rect2(Vector2(get_size().x - title_right.size.x, 0),
                         title_right.size));
  _piece(title[2],
         Rect2(Vector2(top_rect.size.x, 0),
               Vector2(MAX(0.0,
                           get_size().x - top_rect.size.x - title_right.size.x),
                       top_height)),
         Vector2(1, 0));
  _piece(borders[0],
         Rect2(Vector2(0, top_rect.size.y),
               Vector2(
                   left_width,
                   MAX(0.0,
                       get_size().y - top_rect.size.y -
                           static_cast<Rect2>(rectangles[borders[2]]).size.y))),
         Vector2(0, 1));
  _piece(borders[1],
         Rect2(Vector2(get_size().x - right_width, title_right.size.y),
               Vector2(right_width, MAX(0.0, get_size().y - title_right.size.y -
                                                 bottom_right.size.y))),
         Vector2(0, 1));
  _piece(borders[2], Rect2(Vector2(0, get_size().y - bottom_left.size.y),
                           bottom_left.size));
  _piece(borders[4], Rect2(get_size() - bottom_right.size, bottom_right.size));
  _piece(borders[3],
         Rect2(Vector2(bottom_left.size.x, get_size().y - bottom_height),
               Vector2(MAX(0.0, get_size().x - bottom_left.size.x -
                                    bottom_right.size.x),
                       bottom_height)),
         Vector2(1, 0));
}

void OVGuiWindowFrame::_piece(int32_t index, const Rect2 &destination,
                              const Vector2 &inset) {
  if (index < 0 || index >= rectangles.size())
    return;
  Rect2 source = rectangles[index];
  source.position += inset;
  source.size -= inset * 2.0;
  if (source.size.x > 0 && source.size.y > 0 && destination.size.x > 0 &&
      destination.size.y > 0)
    draw_texture_rect_region(atlas_texture, destination, source);
}

#define ACCESSORS(type, prop, setter, getter)                                  \
  void OVGuiWindowFrame::setter(const type &value) {                           \
    prop = value;                                                              \
    queue_redraw();                                                            \
  }                                                                            \
  type OVGuiWindowFrame::getter() const { return prop; }
ACCESSORS(Ref<Texture2D>, atlas_texture, set_atlas_texture, get_atlas_texture)
ACCESSORS(Array, rectangles, set_rectangles, get_rectangles)
ACCESSORS(PackedColorArray, fill_colors, set_fill_colors, get_fill_colors)
ACCESSORS(PackedInt32Array, active_title, set_active_title, get_active_title)
ACCESSORS(PackedInt32Array, inactive_title, set_inactive_title,
          get_inactive_title)
ACCESSORS(PackedInt32Array, borders, set_borders, get_borders)
#undef ACCESSORS
void OVGuiWindowFrame::set_expected_rectangles(int32_t value) {
  expected_rectangles = value;
  queue_redraw();
}
int32_t OVGuiWindowFrame::get_expected_rectangles() const {
  return expected_rectangles;
}
void OVGuiWindowFrame::set_active(bool value) {
  active = value;
  queue_redraw();
}
bool OVGuiWindowFrame::is_active() const { return active; }
} // namespace godot
