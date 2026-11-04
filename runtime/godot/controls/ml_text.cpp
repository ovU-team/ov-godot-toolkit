#include "ml_text.hpp"
#include <godot_cpp/classes/rich_text_label.hpp>
#include <godot_cpp/core/class_db.hpp>
namespace godot {
void OVGuiMLText::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_layout"), &OVGuiMLText::layout);
  ClassDB::bind_method(D_METHOD("set_paragraphs", "value"),
                       &OVGuiMLText::set_paragraphs);
  ClassDB::bind_method(D_METHOD("get_paragraphs"),
                       &OVGuiMLText::get_paragraphs);
  ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "paragraphs",
                            PROPERTY_HINT_ARRAY_TYPE, "Dictionary"),
               "set_paragraphs", "get_paragraphs");
  ClassDB::bind_method(D_METHOD("refresh_text"), &OVGuiMLText::refresh_text);
  ClassDB::bind_method(D_METHOD("get_content_height"),
                       &OVGuiMLText::get_content_height);
  ClassDB::bind_method(D_METHOD("get_line_offsets"),
                       &OVGuiMLText::get_line_offsets);
  ADD_SIGNAL(MethodInfo("finished"));
}
void OVGuiMLText::_ready() {
  connect("resized", callable_mp(this, &OVGuiMLText::layout));
  connect("theme_changed", callable_mp(this, &OVGuiMLText::layout),
          CONNECT_DEFERRED);
  refresh_text();
}
void OVGuiMLText::refresh_text() {
  if (!is_node_ready() || laying_out)
    return;
  for (int i = 0; i < labels.size(); i++) {
    Node *n = Object::cast_to<Node>(labels[i]);
    if (n)
      n->queue_free();
  }
  labels.clear();
  for (int i = 0; i < paragraphs.size(); i++) {
    Dictionary p = paragraphs[i];
    auto *l = memnew(RichTextLabel);
    l->set_use_bbcode(true);
    l->set_scroll_active(false);
    l->set_autowrap_mode(TextServer::AUTOWRAP_WORD_SMART);
    l->set_mouse_filter(MOUSE_FILTER_IGNORE);
    l->add_theme_constant_override(
        "line_separation",
        get_theme_constant("line_separation", "RichTextLabel"));
    Array offset = p["shadow_offset"];
    Color shadow = Color(String(p["shadow_color"]));
    if (int(offset[0]) == 0 && int(offset[1]) == 0)
      shadow.a = 0;
    l->add_theme_color_override("font_shadow_color", shadow);
    l->add_theme_constant_override("shadow_offset_x", int(offset[0]));
    l->add_theme_constant_override("shadow_offset_y", int(offset[1]));
    l->add_theme_constant_override("shadow_outline_size", 0);
    String content = p["text"];
    l->set_text(content.is_empty() ? String::utf8("\xe2\x80\x8b") : content);
    add_child(l);
    labels.push_back(l);
  }
  layout();
}
void OVGuiMLText::layout() {
  if (laying_out || !is_node_ready())
    return;
  laying_out = true;
  double y = 0;
  int sep = get_theme_constant("line_separation", "RichTextLabel");
  for (int i = 0; i < labels.size(); i++) {
    auto *l = Object::cast_to<RichTextLabel>(labels[i]);
    if (!l)
      continue;
    l->set_position(Vector2(0, y));
    l->set_size(Vector2(MAX(1.0, get_size().x), l->get_size().y));
    l->set_size(Vector2(l->get_size().x, l->get_content_height()));
    y += l->get_size().y + sep;
  }
  content_height = labels.is_empty() ? 0 : int(y) - sep;
  laying_out = false;
  emit_signal("finished");
}
int32_t OVGuiMLText::get_content_height() const { return content_height; }
Array OVGuiMLText::get_line_offsets() const {
  Array out;
  for (int i = 0; i < labels.size(); i++) {
    auto *l = Object::cast_to<RichTextLabel>(labels[i]);
    if (l)
      for (int n = 0; n < l->get_line_count(); n++)
        out.push_back(l->get_position().y + l->get_line_offset(n));
  }
  return out;
}
void OVGuiMLText::set_paragraphs(const Array &v) {
  paragraphs = v;
  if (is_node_ready())
    refresh_text();
}
Array OVGuiMLText::get_paragraphs() const { return paragraphs; }
} // namespace godot
