#include "runtime.hpp"
#include <godot_cpp/classes/base_button.hpp>
#include <godot_cpp/classes/button.hpp>
#include <godot_cpp/classes/control.hpp>
#include <godot_cpp/classes/font.hpp>
#include <godot_cpp/classes/input_event_key.hpp>
#include <godot_cpp/classes/input_event_mouse_button.hpp>
#include <godot_cpp/classes/input_event_mouse_motion.hpp>
#include <godot_cpp/classes/label.hpp>
#include <godot_cpp/classes/line_edit.hpp>
#include <godot_cpp/classes/resource_loader.hpp>
#include <godot_cpp/classes/viewport.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/utility_functions.hpp>
namespace godot {
void OVGuiRuntime::_bind_methods() {
  ClassDB::bind_method(D_METHOD("refresh_commands"),
                       &OVGuiRuntime::refresh_commands);
  ClassDB::bind_method(D_METHOD("attach_child", "parent_name", "child_name"),
                       &OVGuiRuntime::attach_child);
  ClassDB::bind_method(D_METHOD("set_control_visible", "control_name", "value"),
                       &OVGuiRuntime::set_control_visible);
  ClassDB::bind_method(D_METHOD("set_control_text", "control_name", "value"),
                       &OVGuiRuntime::set_control_text);
  ClassDB::bind_method(
      D_METHOD("set_control_selected", "control_name", "value"),
      &OVGuiRuntime::set_control_selected);
  ClassDB::bind_method(D_METHOD("show_control", "control_name"),
                       &OVGuiRuntime::show_control);
  ClassDB::bind_method(D_METHOD("hide_control", "control_name"),
                       &OVGuiRuntime::hide_control);
  ClassDB::bind_method(D_METHOD("attach_source_scene", "scene_path"),
                       &OVGuiRuntime::attach_source_scene);
  ClassDB::bind_method(D_METHOD("_prepare_resize", "parent_control"),
                       &OVGuiRuntime::prepare_resize);
  ClassDB::bind_method(D_METHOD("_auto_size_text", "label"),
                       &OVGuiRuntime::auto_size_text);
  ClassDB::bind_method(D_METHOD("_resize_children", "parent_control"),
                       &OVGuiRuntime::resize_children);
  ClassDB::bind_method(D_METHOD("_resize_axis", "offset", "extent", "previous",
                                "next", "mode", "near_mode", "stretch_mode"),
                       &OVGuiRuntime::resize_axis);
  ClassDB::bind_method(D_METHOD("_source_color", "raw"),
                       &OVGuiRuntime::source_color);
  ClassDB::bind_method(D_METHOD("_find_control", "control_name"),
                       &OVGuiRuntime::find_control);
  ClassDB::bind_method(D_METHOD("_on_focus_changed", "control"),
                       &OVGuiRuntime::focus_changed);
  ClassDB::bind_method(D_METHOD("_close_window", "window_name"),
                       &OVGuiRuntime::close_window);
  ClassDB::bind_method(D_METHOD("_store_history", "text", "edit"),
                       &OVGuiRuntime::store_history);
  ClassDB::bind_method(D_METHOD("_history_input", "event", "edit"),
                       &OVGuiRuntime::history_input);
  ClassDB::bind_method(D_METHOD("_on_resize_input", "event", "window"),
                       &OVGuiRuntime::resize_input);
  ClassDB::bind_method(D_METHOD("_on_title_input", "event", "window"),
                       &OVGuiRuntime::title_input);
  ClassDB::bind_method(D_METHOD("_invoke_command", "registry", "key"),
                       &OVGuiRuntime::invoke_command);
  ClassDB::bind_method(D_METHOD("_fit_rich_text", "candidate"),
                       &OVGuiRuntime::fit_rich_text);
  ClassDB::bind_method(D_METHOD("_fit_rich_text_deferred", "candidate"),
                       &OVGuiRuntime::fit_rich_text_deferred);
  ClassDB::bind_method(D_METHOD("_on_rich_client_rect_changed", "rect", "rich"),
                       &OVGuiRuntime::rich_client_rect_changed);
  ClassDB::bind_method(D_METHOD("_on_rich_resized", "rich"),
                       &OVGuiRuntime::rich_resized);
  ADD_SIGNAL(MethodInfo("window_close_requested",
                        PropertyInfo(Variant::STRING, "window_name")));
}
void OVGuiRuntime::_ready() {
  Node *parent = get_parent();
  Control *root = Object::cast_to<Control>(parent);
  if (!root)
    return;
  Node *registry = parent->get_node_or_null("ConvertedGuiCommands");
  if (registry && registry->has_signal("handler_registered"))
    registry->connect(
        "handler_registered",
        callable_mp(this, &OVGuiRuntime::refresh_commands).unbind(1));
  prepare_resize(root);
  resize_children(root);
  Array controls = parent->find_children("*", "Control", true, false);
  for (int i = 0; i < controls.size(); i++) {
    Control *c = Object::cast_to<Control>(controls[i]);
    if (!c)
      continue;
    if (Object::cast_to<Label>(c) && (c->has_meta("torque_auto_size_width") ||
                                      c->has_meta("torque_auto_size_height")))
      auto_size_text(Object::cast_to<Label>(c));
    String drag = c->get_meta("torque_drag_window", "");
    if (!drag.is_empty())
      c->connect("gui_input", callable_mp(this, &OVGuiRuntime::title_input)
                                  .bind(find_control(drag)));
    String resize = c->get_meta("torque_resize_window", "");
    if (!resize.is_empty())
      c->connect("gui_input", callable_mp(this, &OVGuiRuntime::resize_input)
                                  .bind(find_control(resize)));
    if (auto *edit = Object::cast_to<LineEdit>(c);
        edit && c->has_meta("torque_history_size")) {
      edit->connect("text_submitted",
                    callable_mp(this, &OVGuiRuntime::store_history).bind(edit));
      edit->connect("gui_input",
                    callable_mp(this, &OVGuiRuntime::history_input).bind(edit));
    }
    if (auto *b = Object::cast_to<BaseButton>(c);
        b && c->has_meta("torque_window_close"))
      b->connect("pressed",
                 callable_mp(this, &OVGuiRuntime::close_window)
                     .bind(String(c->get_meta("torque_window_close"))));
    if (c->has_meta("torque_fill_color") && !c->has_method("refresh_tabs") &&
        !c->has_method("refresh_scroll")) {
      Object *object = ClassDB::instantiate("ColorRect");
      Control *backdrop = Object::cast_to<Control>(object);
      if (backdrop) {
        backdrop->set("color", source_color(c->get_meta("torque_fill_color")));
        backdrop->set_mouse_filter(Control::MOUSE_FILTER_IGNORE);
        backdrop->set_meta("torque_auxiliary", true);
        c->add_child(backdrop);
        c->move_child(backdrop, 0);
        backdrop->set_anchors_and_offsets_preset(Control::PRESET_FULL_RECT);
      }
    }
    if (c->get_class() == "OptionButton" &&
        c->has_meta("torque_max_popup_height")) {
      Variant popup = c->call("get_popup");
      Object *popup_object = popup;
      if (popup_object)
        popup_object->set(
            "max_size",
            Vector2i(0, int(c->get_meta("torque_max_popup_height"))));
    }
    bool is_rich =
        c->get_class() == "RichTextLabel" || c->get_class() == "OVGuiMLText";
    Control *container = Object::cast_to<Control>(c->get_parent());
    if (is_rich && container && container->has_method("get_client_rect")) {
      rich_text_controls.push_back(c);
      if (c->get_class() == "RichTextLabel")
        c->set("autowrap_mode", TextServer::AUTOWRAP_WORD_SMART);
      Callable fit = callable_mp(this, &OVGuiRuntime::fit_rich_text).bind(c);
      if (c->has_signal("finished") && !c->is_connected("finished", fit))
        c->connect("finished", fit);
      Callable client =
          callable_mp(this, &OVGuiRuntime::rich_client_rect_changed).bind(c);
      if (container->has_signal("client_rect_changed") &&
          !container->is_connected("client_rect_changed", client))
        container->connect("client_rect_changed", client);
      Callable resized = callable_mp(this, &OVGuiRuntime::rich_resized).bind(c);
      if (!c->is_connected("resized", resized))
        c->connect("resized", resized);
      call_deferred("_fit_rich_text_deferred", c);
    }
    if (c->has_method("refresh_tabs"))
      c->call("refresh_tabs");
  }
  get_viewport()->connect("gui_focus_changed",
                          callable_mp(this, &OVGuiRuntime::focus_changed));
  refresh_commands();
}
void OVGuiRuntime::prepare_resize(Control *p) {
  if (!p)
    return;
  parent_extents[p->get_instance_id()] =
      p->get_meta("torque_source_extent", p->get_size());
  Callable resized = callable_mp(this, &OVGuiRuntime::resize_children).bind(p);
  if (!p->is_connected("resized", resized))
    p->connect("resized", resized);
  for (int i = 0; i < p->get_child_count(); i++)
    if (auto *c = Object::cast_to<Control>(p->get_child(i));
        c && c->has_meta("torque_source_extent"))
      prepare_resize(c);
}
void OVGuiRuntime::auto_size_text(Label *l) {
  if (!l)
    return;
  Ref<Font> font = l->get_theme_font("font");
  int fs = l->get_theme_font_size("font_size");
  Vector2 size = l->get_size();
  if (bool(l->get_meta("torque_auto_size_width", false)))
    size.x = Math::ceil(
        font->get_string_size(l->get_text(), HORIZONTAL_ALIGNMENT_LEFT, -1, fs)
            .x);
  if (bool(l->get_meta("torque_auto_size_height", false)))
    size.y = Math::ceil(font->get_height(fs)) + 4;
  l->set_size(size);
}
void OVGuiRuntime::focus_changed(Control *c) {
  Array frames = get_parent()->find_children("*_Frame", "Control", true, false);
  for (int i = 0; i < frames.size(); i++) {
    Control *f = Object::cast_to<Control>(frames[i]);
    if (f && f->get_class() == "OVGuiWindowFrame") {
      Node *w = f->get_parent();
      f->set("active", w == c || w->is_ancestor_of(c));
    }
  }
}
void OVGuiRuntime::_unhandled_key_input(const Ref<InputEvent> &ev) {
  auto *k = Object::cast_to<InputEventKey>(ev.ptr());
  if (!k || !k->is_pressed() || k->is_echo() || k->get_keycode() != KEY_ESCAPE)
    return;
  Array buttons = get_parent()->find_children("*", "BaseButton", true, false);
  for (int i = 0; i < buttons.size(); i++) {
    BaseButton *b = Object::cast_to<BaseButton>(buttons[i]);
    if (b && b->is_visible_in_tree() && !b->is_disabled() &&
        String(b->get_meta("torque_accelerator", "")).to_lower() == "escape") {
      b->emit_signal("pressed");
      get_viewport()->set_input_as_handled();
      return;
    }
  }
}

Control *OVGuiRuntime::find_control(const String &name) const {
  Node *root = get_parent();
  if (!root)
    return nullptr;
  if (root->get_name() == name)
    return Object::cast_to<Control>(root);
  return Object::cast_to<Control>(root->find_child(name, true, false));
}
bool OVGuiRuntime::attach_child(const String &pname, const String &cname) {
  Node *root = get_parent();
  if (!root)
    return false;
  Node *p = pname.is_empty() || root->get_name() == pname
                ? root
                : root->find_child(pname, true, false);
  Node *c = root->find_child(cname, true, false);
  if (!p || !c || p == c || c->is_ancestor_of(p))
    return false;
  if (c->get_parent() != p)
    c->reparent(p, false);
  return true;
}
bool OVGuiRuntime::set_control_visible(const String &n, bool v) {
  Control *c = find_control(n);
  if (!c) {
    UtilityFunctions::push_error(
        "Converted GUI callback target not found or not a Control: " + n);
    return false;
  }
  c->set_visible(v);
  return true;
}
bool OVGuiRuntime::set_control_text(const String &n, const String &v) {
  Node *t = find_control(n);
  if (auto *l = Object::cast_to<Label>(t)) {
    l->set_text(v);
    return true;
  }
  if (auto *b = Object::cast_to<Button>(t)) {
    b->set_text(v);
    return true;
  }
  if (auto *e = Object::cast_to<LineEdit>(t)) {
    e->set_text(v);
    return true;
  }
  UtilityFunctions::push_error(
      "Converted GUI text target not found or not text-capable: " + n);
  return false;
}
bool OVGuiRuntime::set_control_selected(const String &n, bool v) {
  Node *t = find_control(n);
  if (auto *b = Object::cast_to<BaseButton>(t)) {
    b->set_pressed(v);
    return true;
  }
  UtilityFunctions::push_error(
      "Converted GUI selection target not found or not button-capable: " + n);
  return false;
}
bool OVGuiRuntime::show_control(const String &n) {
  return set_control_visible(n, true);
}
bool OVGuiRuntime::hide_control(const String &n) {
  return set_control_visible(n, false);
}
bool OVGuiRuntime::attach_source_scene(const String &path) {
  Ref<Resource> scene = ResourceLoader::get_singleton()->load(path);
  if (scene.is_null())
    return false;
  Control *instance = Object::cast_to<Control>(scene->call("instantiate"));
  if (!instance)
    return false;
  get_parent()->add_child(instance);
  instance->set_anchors_and_offsets_preset(Control::PRESET_FULL_RECT);
  return true;
}
void OVGuiRuntime::close_window(const String &name) {
  Control *w = find_control(name);
  if (!w)
    return;
  Node *r = get_parent()->get_node_or_null("ConvertedGuiCommands");
  String key = w->get_meta("torque_closecommand_key", "");
  if (r && !key.is_empty() && r->call("has_handler", key))
    r->call("invoke", key);
  else
    w->set_visible(false);
  emit_signal("window_close_requested", name);
}
void OVGuiRuntime::refresh_commands() {
  Node *root = get_parent();
  if (!root)
    return;
  Node *registry = root->get_node_or_null("ConvertedGuiCommands");
  Array nodes = root->find_children("*", "BaseButton", true, false);
  for (int i = 0; i < nodes.size(); i++) {
    BaseButton *b = Object::cast_to<BaseButton>(nodes[i]);
    if (!b || b->has_meta("torque_disabled_feature"))
      continue;
    String key = b->get_meta("torque_command_key", "");
    if (key.is_empty()) {
      if (!String(b->get_meta("torque_command", "")).is_empty()) {
        b->set_disabled(true);
        b->set_tooltip_text("Unsupported source command");
      }
      continue;
    }
    bool available = registry && registry->call("has_handler", key);
    Callable cb =
        callable_mp(this, &OVGuiRuntime::invoke_command).bind(registry, key);
    if (available) {
      b->set_disabled(false);
      if (b->has_meta("torque_original_tooltip"))
        b->set_tooltip_text(b->get_meta("torque_original_tooltip"));
      if (!b->is_connected("pressed", cb))
        b->connect("pressed", cb);
    } else {
      if (!b->has_meta("torque_original_tooltip"))
        b->set_meta("torque_original_tooltip", b->get_tooltip_text());
      b->set_disabled(true);
      b->set_tooltip_text("Unavailable in this build");
    }
  }
}
void OVGuiRuntime::invoke_command(Node *r, const String &key) {
  if (r)
    r->call("invoke", key);
}
Color OVGuiRuntime::source_color(const String &raw) const {
  PackedStringArray values = raw.split(" ", false);
  if (values.size() < 3)
    return Color(0, 0, 0, 0);
  return Color(values[0].to_float() / 255.0, values[1].to_float() / 255.0,
               values[2].to_float() / 255.0,
               values.size() > 3 ? values[3].to_float() / 255.0 : 1.0);
}
void OVGuiRuntime::fit_rich_text(Control *rich) {
  if (!rich || !rich->is_inside_tree())
    return;
  int64_t id = rich->get_instance_id();
  if (bool(fitting_rich_text.get(id, false)))
    return;
  fitting_rich_text[id] = true;
  Control *client = Object::cast_to<Control>(rich->get_parent());
  Vector2 source_extent = rich->get_meta("torque_source_extent", Vector2());
  double min_height = source_extent.y;
  for (int iteration = 0; iteration < 3; ++iteration) {
    if (client && client->has_method("get_client_rect")) {
      Rect2 usable = client->call("get_client_rect");
      if (usable.size.x > 0)
        rich->set_size(Vector2(usable.size.x, rich->get_size().y));
    }
    double content_height = rich->has_method("get_content_height")
                                ? double(rich->call("get_content_height"))
                                : rich->get_size().y;
    rich->set_size(
        Vector2(rich->get_size().x, MAX(min_height, content_height)));
    if (!client || !client->has_method("refresh_scroll"))
      break;
    client->call("refresh_scroll");
    Rect2 next = client->call("get_client_rect");
    if (next.size.x <= 0 ||
        Math::is_equal_approx(next.size.x, rich->get_size().x))
      break;
  }
  fitting_rich_text.erase(id);
}
void OVGuiRuntime::fit_rich_text_deferred(Control *rich) {
  fit_rich_text(rich);
}
void OVGuiRuntime::rich_client_rect_changed(const Rect2 &, Control *rich) {
  if (rich && !bool(fitting_rich_text.get(rich->get_instance_id(), false)))
    fit_rich_text(rich);
}
void OVGuiRuntime::rich_resized(Control *rich) {
  if (rich && !bool(fitting_rich_text.get(rich->get_instance_id(), false)))
    fit_rich_text(rich);
}
void OVGuiRuntime::set_window_close_requested(const String &n) {

  emit_signal("window_close_requested", n);
}
void OVGuiRuntime::resize_children(Control *p) {
  if (!p)
    return;
  int64_t id = p->get_instance_id();
  Vector2 prev = parent_extents.get(id, p->get_size()), next = p->get_size();
  if (prev == next)
    return;
  parent_extents[id] = next;
  for (int i = 0; i < p->get_child_count(); i++) {
    Control *c = Object::cast_to<Control>(p->get_child(i));
    if (!c || !c->has_meta("torque_source_extent"))
      continue;
    Rect2 r = c->get_rect();
    String h = String(c->get_meta("torque_horizsizing", "right")).to_lower(),
           v = String(c->get_meta("torque_vertsizing", "bottom")).to_lower();
    Vector2 hr = resize_axis(r.position.x, r.size.x, prev.x, next.x, h, "left",
                             "width"),
            vr = resize_axis(r.position.y, r.size.y, prev.y, next.y, v, "top",
                             "height");
    Vector2 min = c->get_meta("torque_minimum_extent", Vector2());
    c->set_position(Vector2(hr.x, vr.x));
    c->set_size(Vector2(hr.y, vr.y).max(min));
  }
}
Vector2 OVGuiRuntime::resize_axis(double o, double e, double prev, double next,
                                  const String &m, const String &near,
                                  const String &stretch) const {
  if (m == "center" || m == "middle")
    o = Math::floor((next - e) * .5);
  else if (m == near)
    o += next - prev;
  else if (m == stretch)
    e += next - prev;
  else if (m == "relative" && prev != 0) {
    o = Math::round(o / prev * next);
    e = Math::round(e / prev * next);
  }
  return Vector2(o, MAX(0.0, e));
}
void OVGuiRuntime::store_history(const String &t, LineEdit *edit) {
  if (!edit)
    return;
  int64_t id = edit->get_instance_id();
  Array a = history.get(id, Array());
  if (!t.is_empty() && (a.is_empty() || a[a.size() - 1] != t)) {
    a.push_back(t);
    while (a.size() > int(edit->get_meta("torque_history_size", 10)))
      a.remove_at(0);
  }
  history[id] = a;
  history_cursor[id] = a.size();
}
void OVGuiRuntime::history_input(const Ref<InputEvent> &ev, LineEdit *edit) {
  auto *e = Object::cast_to<InputEventKey>(ev.ptr());
  if (!e || !e->is_pressed() ||
      (e->get_keycode() != KEY_UP && e->get_keycode() != KEY_DOWN) || !edit)
    return;
  int64_t id = edit->get_instance_id();
  Array a = history.get(id, Array());
  int cursor = history_cursor.get(id, a.size());
  cursor = CLAMP(cursor + (e->get_keycode() == KEY_UP ? -1 : 1), 0, a.size());
  history_cursor[id] = cursor;
  edit->set_text(cursor < a.size() ? String(a[cursor]) : String());
  edit->set_caret_column(edit->get_text().length());
  edit->accept_event();
}
void OVGuiRuntime::title_input(const Ref<InputEvent> &ev, Control *w) {
  if (!w)
    return;
  if (auto *b = Object::cast_to<InputEventMouseButton>(ev.ptr());
      b && b->get_button_index() == MOUSE_BUTTON_LEFT) {
    int64_t id = w->get_instance_id();
    if (b->is_pressed()) {
      w->move_to_front();
      drag_origin[id] =
          Array::make(b->get_global_position(), w->get_position());
    } else
      drag_origin.erase(id);
  } else if (auto *m = Object::cast_to<InputEventMouseMotion>(ev.ptr());
             m && drag_origin.has(w->get_instance_id())) {
    Array s = drag_origin[w->get_instance_id()];
    w->set_position(static_cast<Vector2>(s[1]) + m->get_global_position() -
                    static_cast<Vector2>(s[0]));
  }
}
void OVGuiRuntime::resize_input(const Ref<InputEvent> &ev, Control *w) {
  if (!w)
    return;
  if (auto *b = Object::cast_to<InputEventMouseButton>(ev.ptr());
      b && b->get_button_index() == MOUSE_BUTTON_LEFT) {
    int64_t id = w->get_instance_id();
    if (b->is_pressed())
      resize_origin[id] = Array::make(b->get_global_position(), w->get_size());
    else
      resize_origin.erase(id);
  } else if (auto *m = Object::cast_to<InputEventMouseMotion>(ev.ptr());
             m && resize_origin.has(w->get_instance_id())) {
    Array s = resize_origin[w->get_instance_id()];
    Vector2 min = w->get_meta("torque_minimum_extent", Vector2(50, 50)),
            size = s[1];
    size.y = MAX(min.y, size.y + m->get_global_position().y -
                            static_cast<Vector2>(s[0]).y);
    w->set_size(size);
  }
}
} // namespace godot
