#include "slider.hpp"

#include <godot_cpp/classes/image.hpp>
#include <godot_cpp/classes/image_texture.hpp>
#include <godot_cpp/core/class_db.hpp>

namespace godot {
void OVGuiSlider::_bind_methods() {
  ClassDB::bind_method(D_METHOD("_queue_value", "value"),
                       &OVGuiSlider::_queue_value);
  ClassDB::bind_method(D_METHOD("_set_hover", "value"),
                       &OVGuiSlider::_set_hovered);
  ClassDB::bind_method(D_METHOD("set_atlas_texture", "value"),
                       &OVGuiSlider::set_atlas_texture);
  ClassDB::bind_method(D_METHOD("get_atlas_texture"),
                       &OVGuiSlider::get_atlas_texture);
  ClassDB::bind_method(D_METHOD("set_rectangles", "value"),
                       &OVGuiSlider::set_rectangles);
  ClassDB::bind_method(D_METHOD("get_rectangles"),
                       &OVGuiSlider::get_rectangles);
  ADD_PROPERTY(PropertyInfo(Variant::OBJECT, "atlas_texture",
                            PROPERTY_HINT_RESOURCE_TYPE, "Texture2D"),
               "set_atlas_texture", "get_atlas_texture");
  ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "rectangles",
                            PROPERTY_HINT_ARRAY_TYPE, "Rect2"),
               "set_rectangles", "get_rectangles");
}

void OVGuiSlider::_ready() {
  if (rectangles.size() == 5) {
    const Rect2 track = rectangles[3];
    Ref<Image> blank = Image::create(static_cast<int32_t>(track.get_size().x),
                                     1, false, Image::FORMAT_RGBA8);
    blank->fill(Color(0, 0, 0, 0));
    Ref<ImageTexture> hit_width = ImageTexture::create_from_image(blank);
    add_theme_icon_override("grabber", hit_width);
    add_theme_icon_override("grabber_highlight", hit_width);
    add_theme_icon_override("grabber_disabled", hit_width);
  }
  connect("value_changed", callable_mp(this, &OVGuiSlider::_queue_value));
  connect("mouse_entered",
          callable_mp(this, &OVGuiSlider::_set_hovered).bind(true));
  connect("mouse_exited",
          callable_mp(this, &OVGuiSlider::_set_hovered).bind(false));
  connect("resized", callable_mp(this, &OVGuiSlider::_queue_redraw));
}

void OVGuiSlider::_queue_value(double) { queue_redraw(); }
void OVGuiSlider::_queue_redraw() { queue_redraw(); }
void OVGuiSlider::_set_hovered(bool value) {
  hovered = value;
  queue_redraw();
}

void OVGuiSlider::_draw() {
  if (atlas_texture.is_null() || rectangles.size() != 5)
    return;
  const Rect2 left = rectangles[0];
  Rect2 center = rectangles[1];
  const Rect2 right = rectangles[2];
  const double y = Math::floor((get_size().y - left.get_size().y) / 2.0);
  draw_texture_rect_region(atlas_texture, Rect2(Vector2(0, y), left.get_size()),
                           left);
  draw_texture_rect_region(
      atlas_texture,
      Rect2(Vector2(get_size().x - right.get_size().x, y), right.get_size()),
      right);
  center.position.x += 1;
  center.size.x -= 2;
  draw_texture_rect_region(
      atlas_texture,
      Rect2(Vector2(left.get_size().x, y),
            Vector2(
                MAX(0.0, get_size().x - left.get_size().x - right.get_size().x),
                center.get_size().y)),
      center);
  const Rect2 thumb = rectangles[hovered ? 4 : 3];
  const double x = (get_size().x - thumb.get_size().x) * get_as_ratio();
  draw_texture_rect_region(
      atlas_texture,
      Rect2(Vector2(x, Math::floor((get_size().y - thumb.get_size().y) / 2.0)),
            thumb.get_size()),
      thumb);
}

void OVGuiSlider::set_atlas_texture(const Ref<Texture2D> &value) {
  atlas_texture = value;
  queue_redraw();
}
Ref<Texture2D> OVGuiSlider::get_atlas_texture() const { return atlas_texture; }
void OVGuiSlider::set_rectangles(const Array &value) {
  rectangles = value;
  queue_redraw();
}
Array OVGuiSlider::get_rectangles() const { return rectangles; }
} // namespace godot
