#pragma once
#include <godot_cpp/classes/node3d.hpp>
#include <godot_cpp/classes/static_body3d.hpp>
#include <godot_cpp/classes/mesh_instance3d.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/packed_float32_array.hpp>

namespace godot {
class OVSourceTerrainSamples;
class Image;
class Texture2D;
class ShaderMaterial;
/** Native SLI-007 scene adapter. It reads only the caller-selected manifest and
 * files, builds source mesh/collision resources on the main thread, and owns a
 * terrain sampler for runtime height queries. */
class OVTerrainRuntime : public Node3D {
    GDCLASS(OVTerrainRuntime, Node3D)
    String world_id;
    String terrain_resource_path;
    String world_root_path;
    String render_surface = "source_mesh";
    String terrain3d_class_name = "Terrain3D";
    Node3D *terrain = nullptr;
    StaticBody3D *collision_adapter = nullptr;
    MeshInstance3D *source_surface = nullptr;
    Dictionary load_report;
    int64_t source_width = 0;
    int64_t source_depth = 0;
    double source_spacing = 8.0;
    Ref<OVSourceTerrainSamples> source_samples;
    static void _bind_methods();
    void load_terrain();
    bool load_terrain3d(const Dictionary &metadata, const Ref<Image> &height_image, const Ref<Image> &control_image,
                        const TypedArray<Texture2D> &textures, double layer_uv_scale, int64_t region_size,
                        bool show_native, Dictionary &native_report);
    Ref<ShaderMaterial> build_source_material(const Dictionary &metadata, const TypedArray<Texture2D> &textures, double layer_uv_scale, String &status);
    Node3D *find_camera() const;
    static PackedByteArray read_bytes(const String &path);
    static Array region_ranges(Object *data);
public:
    void _ready() override;
    String get_world_id() const { return world_id; }
    void set_world_id(const String &v) { world_id = v; }
    String get_terrain_resource_path() const { return terrain_resource_path; }
    void set_terrain_resource_path(const String &v) { terrain_resource_path = v; }
    String get_world_root_path() const { return world_root_path; }
    void set_world_root_path(const String &v) { world_root_path = v; }
    String get_render_surface() const { return render_surface; }
    void set_render_surface(const String &v) { render_surface = v; }
    String get_terrain3d_class_name() const { return terrain3d_class_name; }
    void set_terrain3d_class_name(const String &v) { terrain3d_class_name = v; }
    Dictionary get_load_report() const { return load_report; }
    /// Retained sampler reference; the legacy property remains available to migration bindings.
    Ref<OVSourceTerrainSamples> get_source_samples() const;
    bool terrain3d_available();
    double get_surface_height(const Vector3 &world_position) const;
    void load_now() { load_terrain(); }
    Node3D *get_terrain() const { return terrain; }
    StaticBody3D *get_collision_adapter() const { return collision_adapter; }
    MeshInstance3D *get_source_surface() const { return source_surface; }
};
}
