#pragma once
#include <godot_cpp/classes/input_event.hpp>
#include <godot_cpp/classes/range.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/packed_int32_array.hpp>
namespace godot {
class OVGuiScrollbar : public Range {
  GDCLASS(OVGuiScrollbar, Range)
protected:
  static void _bind_methods();

public:
  void _ready() override;
  void _draw() override;
  void _gui_input(const Ref<InputEvent> &event) override;

private:
  bool vertical = true;
  Ref<Texture2D> atlas_texture;
  Array rectangles;
  PackedInt32Array roles;
  int hover = -1, pressed = -1;
  double drag_offset = -1;
  double length() const;
  double axis(const Vector2 &) const;
  double piece_length(int32_t) const;
  bool enabled() const;
  Vector4 geometry() const;
  Rect2 axis_rect(double, double) const;
  void paint(int32_t, int32_t, const Rect2 &);
  void changed(double);
  void clear_hover();
  void resized_update();

public:
  void set_vertical(bool);
  bool is_vertical() const;
  void set_atlas_texture(const Ref<Texture2D> &);
  Ref<Texture2D> get_atlas_texture() const;
  void set_rectangles(const Array &);
  Array get_rectangles() const;
  void set_roles(const PackedInt32Array &);
  PackedInt32Array get_roles() const;
};
} // namespace godot
