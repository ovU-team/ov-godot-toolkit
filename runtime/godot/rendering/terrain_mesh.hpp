#pragma once
#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/classes/image.hpp>
#include <godot_cpp/classes/image_texture.hpp>
#include <godot_cpp/classes/mesh_instance3d.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/typed_array.hpp>

namespace godot {
/** Source-grid mesh preparation in metres; Godot Z is negative source Y.
 * prepare() creates isolated CPU arrays. build() and alpha_textures() install
 * resources only on the main engine thread and reject worker calls visibly.
 * Array ownership is transferred through fresh return values; no input mutates.
 */
class OVTerrainMesh : public RefCounted {
    GDCLASS(OVTerrainMesh, RefCounted)
protected:
    static void _bind_methods();
public:
    static bool is_split45(int64_t x, int64_t y);
    static TypedArray<Vector2i> square_triangles(int64_t x, int64_t y);
    static PackedFloat32Array source_heights(const Ref<Image> &image, int64_t width, int64_t depth);
    static Dictionary prepare(const PackedFloat32Array &heights, int64_t width, int64_t depth, Vector2 origin, double spacing, const PackedByteArray &empty_flags = PackedByteArray(), Vector2i uv_extent = Vector2i());
    static Dictionary build(const PackedFloat32Array &heights, int64_t width, int64_t depth, Vector2 origin, double spacing, const PackedByteArray &empty_flags = PackedByteArray(), Vector2i uv_extent = Vector2i());
    static double height_at(const PackedFloat32Array &heights, int64_t width, int64_t depth, Vector2 origin, double spacing, double x, double z);
    static TypedArray<ImageTexture> alpha_textures(const PackedByteArray &bytes, int64_t width, int64_t depth);
    static TypedArray<ImageTexture> blend_textures(const PackedByteArray &bytes, int64_t width, int64_t depth);
};

/** Discrete prepared UV meshes. Updates run on the scene thread; elapsed time
 * affects presentation only and has no shared authoritative random state.
 */
class OVUVAnimation : public MeshInstance3D {
    GDCLASS(OVUVAnimation, MeshInstance3D)
    TypedArray<Mesh> frames;
    double duration = 0.0;
    bool cyclic = true;
    double elapsed = 0.0;
protected:
    static void _bind_methods();
public:
    void set_animation_frames(const TypedArray<Mesh> &value) { frames = value; }
    TypedArray<Mesh> get_animation_frames() const { return frames; }
    void set_animation_duration(double value) { duration = value; }
    double get_animation_duration() const { return duration; }
    void set_animation_cyclic(bool value) { cyclic = value; }
    bool get_animation_cyclic() const { return cyclic; }
    void _ready() override;
    void _process(double delta) override;
};
}
void register_rendering();
