#include "terrain_mesh.hpp"
#include "terrain_runtime.hpp"
#include <godot_cpp/classes/array_mesh.hpp>
#include <godot_cpp/classes/thread.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/variant/utility_functions.hpp>
#include <algorithm>
#include <cmath>
#include <limits>

namespace godot {
namespace {
bool dimensions_ok(int64_t width, int64_t depth) {
    return width >= 2 && depth >= 2 && width <= 16384 && depth <= 16384;
}
Dictionary rejected(const char *reason) {
    Dictionary result; result["ok"] = false; result["error"] = reason; return result;
}
}
void OVTerrainMesh::_bind_methods() {
    ClassDB::bind_static_method("OVTerrainMesh", D_METHOD("is_split45", "source_x", "source_y"), &OVTerrainMesh::is_split45);
    ClassDB::bind_static_method("OVTerrainMesh", D_METHOD("square_triangles", "source_x", "source_y"), &OVTerrainMesh::square_triangles);
    ClassDB::bind_static_method("OVTerrainMesh", D_METHOD("source_heights", "height_image", "width", "depth"), &OVTerrainMesh::source_heights);
    ClassDB::bind_static_method("OVTerrainMesh", D_METHOD("prepare", "heights", "width", "depth", "origin", "spacing"), &OVTerrainMesh::prepare);
    ClassDB::bind_static_method("OVTerrainMesh", D_METHOD("build", "heights", "width", "depth", "origin", "spacing"), &OVTerrainMesh::build);
    ClassDB::bind_static_method("OVTerrainMesh", D_METHOD("height_at", "heights", "width", "depth", "origin", "spacing", "world_x", "world_z"), &OVTerrainMesh::height_at);
    ClassDB::bind_static_method("OVTerrainMesh", D_METHOD("alpha_textures", "alpha_bytes", "width", "depth"), &OVTerrainMesh::alpha_textures);
}
bool OVTerrainMesh::is_split45(int64_t x, int64_t y) { return ((x ^ y) & 1) == 0; }
TypedArray<Vector2i> OVTerrainMesh::square_triangles(int64_t x, int64_t y) {
    TypedArray<Vector2i> result;
    if (is_split45(x, y)) {
        for (Vector2i v : {Vector2i(0,0), Vector2i(1,1), Vector2i(1,0), Vector2i(0,0), Vector2i(0,1), Vector2i(1,1)}) result.push_back(v);
    } else {
        for (Vector2i v : {Vector2i(0,0), Vector2i(0,1), Vector2i(1,0), Vector2i(1,0), Vector2i(0,1), Vector2i(1,1)}) result.push_back(v);
    }
    return result;
}
PackedFloat32Array OVTerrainMesh::source_heights(const Ref<Image> &image, int64_t width, int64_t depth) {
    PackedFloat32Array result;
    if (image.is_null() || !dimensions_ok(width, depth) || 128 + width > image->get_width() || depth > 385 || image->get_height() <= 384) return result;
    result.resize(width * depth);
    for (int64_t y = 0; y < depth; ++y)
        for (int64_t x = 0; x < width; ++x) result.set(y * width + x, image->get_pixel(128 + x, 384 - y).r);
    return result;
}
Dictionary OVTerrainMesh::prepare(const PackedFloat32Array &heights, int64_t width, int64_t depth, Vector2 origin, double spacing) {
    if (!dimensions_ok(width, depth) || heights.size() != width * depth || !origin.is_finite() || !std::isfinite(spacing) || spacing <= 0.0) return rejected("terrain_mesh_frame_invalid");
    for (int64_t i = 0; i < heights.size(); ++i) if (!std::isfinite(heights[i])) return rejected("terrain_mesh_height_invalid");
    PackedVector3Array vertices, normals, faces; PackedVector2Array uvs; PackedInt32Array indices;
    vertices.resize(width * depth); normals.resize(width * depth); uvs.resize(width * depth);
    for (int64_t y = 0; y < depth; ++y) {
        int64_t yl = std::max<int64_t>(y - 1, 0), yh = std::min(y + 1, depth - 1);
        for (int64_t x = 0; x < width; ++x) {
            int64_t index = y * width + x, xl = std::max<int64_t>(x - 1, 0), xh = std::min(x + 1, width - 1);
            vertices.set(index, Vector3(origin.x + x * spacing, heights[index], -(origin.y + y * spacing)));
            uvs.set(index, Vector2((x + 0.5) / double(width), (y + 0.5) / double(depth)));
            double sx = (double(heights[y * width + xh]) - heights[y * width + xl]) / (double(xh - xl) * spacing);
            double sy = (double(heights[yh * width + x]) - heights[yl * width + x]) / (double(yh - yl) * spacing);
            normals.set(index, Vector3(-sx, 1.0, sy).normalized());
        }
    }
    int64_t count = (width - 1) * (depth - 1) * 6; indices.resize(count); faces.resize(count); int64_t cursor = 0;
    for (int64_t y = 0; y < depth - 1; ++y) for (int64_t x = 0; x < width - 1; ++x) {
        auto corners = square_triangles(x, y);
        for (int i = 0; i < corners.size(); ++i) {
            Vector2i corner = corners[i]; int64_t index = (y + corner.y) * width + x + corner.x;
            indices.set(cursor, index); faces.set(cursor, vertices[index]); ++cursor;
        }
    }
    Array arrays; arrays.resize(Mesh::ARRAY_MAX);
    arrays[Mesh::ARRAY_VERTEX] = vertices; arrays[Mesh::ARRAY_NORMAL] = normals;
    arrays[Mesh::ARRAY_TEX_UV] = uvs; arrays[Mesh::ARRAY_INDEX] = indices;
    Dictionary result; result["ok"] = true; result["arrays"] = arrays; result["faces"] = faces;
    result["triangle_count"] = double(count) / 3.0; result["vertex_count"] = vertices.size(); return result;
}
Dictionary OVTerrainMesh::build(const PackedFloat32Array &heights, int64_t width, int64_t depth, Vector2 origin, double spacing) {
    if (!Thread::is_main_thread()) return rejected("terrain_resource_thread_invalid");
    Dictionary prepared = prepare(heights, width, depth, origin, spacing);
    if (!bool(prepared.get("ok", false))) return prepared;
    Ref<ArrayMesh> mesh; mesh.instantiate(); mesh->add_surface_from_arrays(Mesh::PRIMITIVE_TRIANGLES, prepared["arrays"]);
    Dictionary result; result["mesh"] = mesh; result["faces"] = prepared["faces"];
    result["triangle_count"] = prepared["triangle_count"]; result["vertex_count"] = prepared["vertex_count"]; return result;
}
double OVTerrainMesh::height_at(const PackedFloat32Array &h, int64_t width, int64_t depth, Vector2 origin, double spacing, double wx, double wz) {
    if (!dimensions_ok(width, depth) || h.size() != width * depth || !std::isfinite(wx) || !std::isfinite(wz) || !origin.is_finite() || !std::isfinite(spacing) || spacing <= 0.0) return std::numeric_limits<double>::quiet_NaN();
    double xp = (wx - origin.x) / spacing, yp = (-wz - origin.y) / spacing;
    if (xp < 0.0 || yp < 0.0 || xp >= width - 1 || yp >= depth - 1) return std::numeric_limits<double>::quiet_NaN();
    int64_t x = std::floor(xp), y = std::floor(yp); double fx = xp - x, fy = yp - y;
    double bl = h[y * width + x], br = h[y * width + x + 1], tl = h[(y + 1) * width + x], tr = h[(y + 1) * width + x + 1];
    if (is_split45(x,y)) return fx > fy ? bl + fx * (br - bl) + fy * (tr - br) : bl + fx * (tr - tl) + fy * (tl - bl);
    return 1.0 - fx > fy ? bl + fx * (br - bl) + fy * (tl - bl) : tr + (1.0 - fx) * (tl - tr) + (1.0 - fy) * (br - tr);
}
TypedArray<ImageTexture> OVTerrainMesh::alpha_textures(const PackedByteArray &bytes, int64_t width, int64_t depth) {
    TypedArray<ImageTexture> result;
    if (!Thread::is_main_thread() || !dimensions_ok(width, depth) || bytes.size() != width * depth * 8) return result;
    int64_t pixels = width * depth;
    for (int group = 0; group < 2; ++group) {
        PackedByteArray packed; packed.resize(pixels * 4);
        for (int channel = 0; channel < 4; ++channel) for (int64_t i = 0; i < pixels; ++i) packed.set(i * 4 + channel, bytes[(group * 4 + channel) * pixels + i]);
        result.push_back(ImageTexture::create_from_image(Image::create_from_data(width, depth, false, Image::FORMAT_RGBA8, packed)));
    }
    return result;
}
void OVUVAnimation::_bind_methods() {
    ClassDB::bind_method(D_METHOD("set_animation_frames", "value"), &OVUVAnimation::set_animation_frames);
    ClassDB::bind_method(D_METHOD("get_animation_frames"), &OVUVAnimation::get_animation_frames);
    ClassDB::bind_method(D_METHOD("set_animation_duration", "value"), &OVUVAnimation::set_animation_duration);
    ClassDB::bind_method(D_METHOD("get_animation_duration"), &OVUVAnimation::get_animation_duration);
    ClassDB::bind_method(D_METHOD("set_animation_cyclic", "value"), &OVUVAnimation::set_animation_cyclic);
    ClassDB::bind_method(D_METHOD("get_animation_cyclic"), &OVUVAnimation::get_animation_cyclic);
    ADD_PROPERTY(PropertyInfo(Variant::ARRAY, "animation_frames", PROPERTY_HINT_ARRAY_TYPE, "Mesh"), "set_animation_frames", "get_animation_frames");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "animation_duration"), "set_animation_duration", "get_animation_duration");
    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "animation_cyclic"), "set_animation_cyclic", "get_animation_cyclic");
}
void OVUVAnimation::_ready() { if (!frames.is_empty()) set_mesh(frames[0]); }
void OVUVAnimation::_process(double delta) {
    if (frames.size() < 2 || duration <= 0.0) return;
    elapsed = cyclic ? std::fmod(elapsed + delta, duration) : std::min(elapsed + delta, duration);
    int64_t index = std::min<int64_t>(std::floor(elapsed / duration * frames.size()), frames.size() - 1);
    if (index >= 0 && Ref<Mesh>(frames[index]) != get_mesh()) set_mesh(frames[index]);
}
}
void register_rendering() {
    godot::ClassDB::register_class<godot::OVTerrainMesh>();
    godot::ClassDB::register_class<godot::OVUVAnimation>();
    godot::ClassDB::register_class<godot::OVTerrainRuntime>();
}
