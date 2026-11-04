#pragma once

#include <godot_cpp/classes/control.hpp>
#include <godot_cpp/variant/array.hpp>
#include <godot_cpp/variant/packed_int32_array.hpp>

namespace godot {

/// Draws a resizable nine slice window frame from converted GUI atlas
/// rectangles.
class OVGuiWindowFrame : public Control {
  GDCLASS(OVGuiWindowFrame, Control)

protected:
  static void _bind_methods();

public:
  void _ready() override;
  void _draw() override;
  void _queue_redraw();

private:
  Ref<Texture2D> atlas_texture;
  Array rectangles;
  PackedColorArray fill_colors = PackedColorArray();
  PackedInt32Array active_title;
  PackedInt32Array inactive_title;
  PackedInt32Array borders;
  int32_t expected_rectangles = 0;
  bool active = true;
  void _piece(int32_t index, const Rect2 &destination,
              const Vector2 &inset = Vector2());

public:
  OVGuiWindowFrame();
  void set_atlas_texture(const Ref<Texture2D> &value);
  Ref<Texture2D> get_atlas_texture() const;
  void set_rectangles(const Array &value);
  Array get_rectangles() const;
  void set_fill_colors(const PackedColorArray &value);
  PackedColorArray get_fill_colors() const;
  void set_active_title(const PackedInt32Array &value);
  PackedInt32Array get_active_title() const;
  void set_inactive_title(const PackedInt32Array &value);
  PackedInt32Array get_inactive_title() const;
  void set_borders(const PackedInt32Array &value);
  PackedInt32Array get_borders() const;
  void set_expected_rectangles(int32_t value);
  int32_t get_expected_rectangles() const;
  void set_active(bool value);
  bool is_active() const;
};

} // namespace godot
