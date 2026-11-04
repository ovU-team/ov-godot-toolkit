#include "text_list.hpp"
#include <godot_cpp/classes/font.hpp>
#include <godot_cpp/classes/input_event_mouse_button.hpp>
#include <godot_cpp/classes/item_list.hpp>
#include <godot_cpp/core/class_db.hpp>
namespace godot {
void OVGuiTextList::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_fit_parent"), &OVGuiTextList::fit_parent);
  ClassDB::bind_method(D_METHOD("add_item", "text", "icon", "selectable"),
                       &OVGuiTextList::add_item, DEFVAL(Ref<Texture2D>()),
                       DEFVAL(true));
  ClassDB::bind_method(D_METHOD("clear"), &OVGuiTextList::clear);
  ClassDB::bind_method(D_METHOD("get_item_count"),
                       &OVGuiTextList::get_item_count);
  ClassDB::bind_method(D_METHOD("get_item_text", "index"),
                       &OVGuiTextList::get_item_text);
  ClassDB::bind_method(D_METHOD("set_item_text", "index", "text"),
                       &OVGuiTextList::set_item_text);
  ClassDB::bind_method(D_METHOD("select", "index", "single"),
                       &OVGuiTextList::select, DEFVAL(true));
  ClassDB::bind_method(D_METHOD("get_selected_items"),
                       &OVGuiTextList::get_selected_items);
  ClassDB::bind_method(D_METHOD("get_row_height"),
                       &OVGuiTextList::get_row_height);
  ClassDB::bind_method(D_METHOD("set_column_offsets", "value"),
                       &OVGuiTextList::set_column_offsets);
  ClassDB::bind_method(D_METHOD("get_column_offsets"),
                       &OVGuiTextList::get_column_offsets);
  ADD_PROPERTY(PropertyInfo(Variant::PACKED_INT32_ARRAY, "column_offsets"),
               "set_column_offsets", "get_column_offsets");
  ClassDB::bind_method(D_METHOD("set_fit_parent_width", "value"),
                       &OVGuiTextList::set_fit_parent_width);
  ClassDB::bind_method(D_METHOD("is_fit_parent_width"),
                       &OVGuiTextList::is_fit_parent_width);
  ADD_PROPERTY(PropertyInfo(Variant::BOOL, "fit_parent_width"),
               "set_fit_parent_width", "is_fit_parent_width");
  ClassDB::bind_method(D_METHOD("set_resize_cell", "value"),
                       &OVGuiTextList::set_resize_cell);
  ClassDB::bind_method(D_METHOD("is_resize_cell"),
                       &OVGuiTextList::is_resize_cell);
  ADD_PROPERTY(PropertyInfo(Variant::BOOL, "resize_cell"), "set_resize_cell",
               "is_resize_cell");
  ADD_SIGNAL(MethodInfo("item_selected", PropertyInfo(Variant::INT, "index")));
  ADD_SIGNAL(MethodInfo("item_activated", PropertyInfo(Variant::INT, "index")));
}
void OVGuiTextList::_ready() {
  set_clip_contents(true);
  set_mouse_filter(MOUSE_FILTER_STOP);
  if (fit_parent_width)
    if (Control *p = Object::cast_to<Control>(get_parent()))
      p->connect("resized", callable_mp(this, &OVGuiTextList::fit_parent));
}
void OVGuiTextList::fit_parent() {
  if (Control *p = Object::cast_to<Control>(get_parent())) {
    set_size(Vector2(p->get_size().x, get_size().y));
    queue_redraw();
  }
}
int32_t OVGuiTextList::add_item(const String &s, const Ref<Texture2D> &, bool) {
  items.push_back(s);
  if (fit_parent_width)
    fit_parent();
  if (resize_cell)
    set_size(Vector2(get_size().x, items.size() * get_row_height()));
  queue_redraw();
  return items.size() - 1;
}
void OVGuiTextList::clear() {
  items.clear();
  selected = -1;
  queue_redraw();
}
int32_t OVGuiTextList::get_item_count() const { return items.size(); }
String OVGuiTextList::get_item_text(int32_t i) const {
  return i >= 0 && i < items.size() ? static_cast<String>(items[i]) : String();
}
void OVGuiTextList::set_item_text(int32_t i, const String &s) {
  if (i >= 0 && i < items.size()) {
    items[i] = s;
    queue_redraw();
  }
}
void OVGuiTextList::select(int32_t i, bool) {
  if (i >= 0 && i < items.size()) {
    selected = i;
    queue_redraw();
  }
}
PackedInt32Array OVGuiTextList::get_selected_items() const {
  return selected >= 0 ? PackedInt32Array({selected}) : PackedInt32Array();
}
double OVGuiTextList::get_row_height() const {
  return get_theme_font("font", "Label")
             ->get_height(get_theme_font_size("font_size", "Label")) +
         2;
}
void OVGuiTextList::_gui_input(const Ref<InputEvent> &e) {
  auto *b = Object::cast_to<InputEventMouseButton>(e.ptr());
  if (b && b->get_button_index() == MOUSE_BUTTON_LEFT && b->is_pressed()) {
    int i = int(b->get_position().y / get_row_height());
    if (i >= 0 && i < items.size()) {
      select(i);
      emit_signal("item_selected", i);
      if (b->is_double_click())
        emit_signal("item_activated", i);
      accept_event();
    }
  }
}
void OVGuiTextList::_draw() {
  Ref<Font> font = get_theme_font("font", "Label");
  int fs = get_theme_font_size("font_size", "Label");
  double h = get_row_height();
  for (int row = 0; row < items.size(); row++) {
    if (row == selected)
      draw_style_box(get_theme_stylebox("selected", "ItemList"),
                     Rect2(Vector2(0, row * h), Vector2(get_size().x, h)));
    PackedStringArray cells = static_cast<String>(items[row]).split("\t");
    for (int c = 0; c < MIN(cells.size(), column_offsets.size()); c++)
      draw_string(font,
                  Vector2(column_offsets[c], row * h + font->get_ascent(fs)),
                  cells[c], HORIZONTAL_ALIGNMENT_LEFT, -1, fs,
                  get_theme_color("font_color", "Label"));
  }
}
void OVGuiTextList::set_column_offsets(const PackedInt32Array &v) {
  column_offsets = v;
  queue_redraw();
}
PackedInt32Array OVGuiTextList::get_column_offsets() const {
  return column_offsets;
}
void OVGuiTextList::set_fit_parent_width(bool v) { fit_parent_width = v; }
bool OVGuiTextList::is_fit_parent_width() const { return fit_parent_width; }
void OVGuiTextList::set_resize_cell(bool v) { resize_cell = v; }
bool OVGuiTextList::is_resize_cell() const { return resize_cell; }
} // namespace godot
