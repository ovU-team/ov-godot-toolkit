#pragma once
#include <godot_cpp/classes/control.hpp>
#include <godot_cpp/classes/input_event.hpp>
#include <godot_cpp/classes/label.hpp>
#include <godot_cpp/classes/line_edit.hpp>
#include <godot_cpp/classes/node.hpp>
#include <godot_cpp/variant/dictionary.hpp>
namespace godot {
class OVGuiRuntime : public Node {
  GDCLASS(OVGuiRuntime, Node)
protected:
  static void _bind_methods();

public:
  void _ready() override;
  void _unhandled_key_input(const Ref<InputEvent> &) override;
  void refresh_commands();
  bool attach_child(const String &, const String &);
  bool set_control_visible(const String &, bool);
  bool set_control_text(const String &, const String &);
  bool set_control_selected(const String &, bool);
  bool show_control(const String &);
  bool hide_control(const String &);
  bool attach_source_scene(const String &);
  void close_window(const String &);
  void resize_children(Control *);
  void prepare_resize(Control *);
  void auto_size_text(Label *);
  Vector2 resize_axis(double, double, double, double, const String &,
                      const String &, const String &) const;
  void store_history(const String &, LineEdit *);
  void history_input(const Ref<InputEvent> &, LineEdit *);
  void title_input(const Ref<InputEvent> &, Control *);
  void resize_input(const Ref<InputEvent> &, Control *);

private:
  Dictionary drag_origin, resize_origin, history, history_cursor,
      parent_extents, fitting_rich_text;
  Array rich_text_controls;
  Control *find_control(const String &) const;
  void invoke_command(Node *, const String &);
  void set_window_close_requested(const String &);
  Color source_color(const String &) const;
  void fit_rich_text(Control *);
  void fit_rich_text_deferred(Control *);
  void rich_client_rect_changed(const Rect2 &, Control *);
  void rich_resized(Control *);
  void focus_changed(Control *);
};
} // namespace godot
