#pragma once

#include <godot_cpp/classes/h_slider.hpp>
#include <godot_cpp/variant/array.hpp>

namespace godot {

/// HSlider that keeps Range input behavior while drawing the converted atlas
/// pieces.
class OVGuiSlider : public HSlider {
  GDCLASS(OVGuiSlider, HSlider)

protected:
  static void _bind_methods();

public:
  void _ready() override;
  void _draw() override;
  void _queue_redraw();

private:
  Ref<Texture2D> atlas_texture;
  Array rectangles;
  bool hovered = false;
  void _queue_value(double value);
  void _set_hovered(bool value);

public:
  void set_atlas_texture(const Ref<Texture2D> &value);
  Ref<Texture2D> get_atlas_texture() const;
  void set_rectangles(const Array &value);
  Array get_rectangles() const;
};

} // namespace godot
