#include "source_terrain_samples.hpp"

#include "native_core/terrain_samples.hpp"

#include <array>
#include <cstring>
#include <vector>
#include <godot_cpp/core/class_db.hpp>
#include <cmath>
#include <limits>
#include <algorithm>
#include <cstdint>

namespace godot {
namespace {
Dictionary prepare_result(bool ok, const String &error,
                          const PackedFloat32Array &heights = PackedFloat32Array(),
                          const PackedByteArray &flags = PackedByteArray(),
                          double minimum = 0.0, double maximum = 0.0) {
    Dictionary result;
    result["ok"] = ok;
    result["error"] = error;
    result["heights"] = heights;
    result["flags"] = flags;
    result["minimum"] = minimum;
    result["maximum"] = maximum;
    return result;
}

bool is_finite_number(const Variant &value) {
    if (value.get_type() == Variant::INT) return true;
    return value.get_type() == Variant::FLOAT && std::isfinite(static_cast<double>(value));
}
}

void OVSourceTerrainSamples::_bind_methods() {
    BIND_CONSTANT(SPLIT45);
    BIND_CONSTANT(EMPTY);
    BIND_CONSTANT(MAX_CANVAS_SAMPLES);
    ClassDB::bind_static_method("OVSourceTerrainSamples",
            D_METHOD("prepare_canvas", "bytes", "canvas_dimensions", "source_dimensions", "first_sample", "row_step", "empty_squares"),
            &OVSourceTerrainSamples::prepare_canvas);
    ClassDB::bind_method(D_METHOD("bind", "heights", "dimensions", "origin", "spacing", "flags", "tiled"),
            &OVSourceTerrainSamples::bind, DEFVAL(PackedByteArray()), DEFVAL(false));
    ClassDB::bind_method(D_METHOD("is_tiled"), &OVSourceTerrainSamples::is_tiled);
    ClassDB::bind_method(D_METHOD("height_at", "x", "z"), &OVSourceTerrainSamples::height_at);
    ClassDB::bind_method(D_METHOD("missing_floor_error", "x", "z"), &OVSourceTerrainSamples::missing_floor_error);
    ClassDB::bind_method(D_METHOD("is_bound"), &OVSourceTerrainSamples::is_bound);
    ClassDB::bind_method(D_METHOD("get_dimensions"), &OVSourceTerrainSamples::get_dimensions);
    ClassDB::bind_method(D_METHOD("get_origin"), &OVSourceTerrainSamples::get_origin);
    ClassDB::bind_method(D_METHOD("get_spacing"), &OVSourceTerrainSamples::get_spacing);
    ClassDB::bind_method(D_METHOD("get_flags"), &OVSourceTerrainSamples::get_flags);

    ADD_PROPERTY(PropertyInfo(Variant::BOOL, "bound"), "", "is_bound");
    ADD_PROPERTY(PropertyInfo(Variant::VECTOR2I, "dimensions"), "", "get_dimensions");
    ADD_PROPERTY(PropertyInfo(Variant::VECTOR2, "origin"), "", "get_origin");
    ADD_PROPERTY(PropertyInfo(Variant::FLOAT, "spacing"), "", "get_spacing");
    ADD_PROPERTY(PropertyInfo(Variant::PACKED_BYTE_ARRAY, "flags"), "", "get_flags");
}

Dictionary OVSourceTerrainSamples::prepare_canvas(const PackedByteArray &bytes,
        const Vector2i &canvas_dimensions, const Vector2i &source_dimensions,
        const Vector2i &first_sample, int64_t row_step, const Variant &empty_squares) {
    bool well_formed = empty_squares.get_type() == Variant::ARRAY;
    std::vector<std::array<double, 2>> empties;
    if (well_formed) {
        const Array empty_array = empty_squares;
        for (int64_t index = 0; index < empty_array.size() && well_formed; ++index) {
            const Variant raw_square = empty_array[index];
            if (raw_square.get_type() != Variant::ARRAY) { well_formed = false; break; }
            const Array coordinates = raw_square;
            if (coordinates.size() != 2 || !is_finite_number(coordinates[0]) || !is_finite_number(coordinates[1])) {
                well_formed = false;
                break;
            }
            empties.push_back({static_cast<double>(coordinates[0]), static_cast<double>(coordinates[1])});
        }
    }
    const native_core::TerrainGrid grid = native_core::prepare_terrain_grid(bytes.ptr(), bytes.size(),
            canvas_dimensions.x, canvas_dimensions.y, source_dimensions.x, source_dimensions.y,
            first_sample.x, first_sample.y, row_step, well_formed, empties);
    if (!grid.ok) return prepare_result(false, String(grid.error.c_str()));
    PackedFloat32Array heights;
    heights.resize(grid.heights.size());
    if (!grid.heights.empty()) memcpy(heights.ptrw(), grid.heights.data(), grid.heights.size() * sizeof(float));
    PackedByteArray flags;
    flags.resize(grid.flags.size());
    if (!grid.flags.empty()) memcpy(flags.ptrw(), grid.flags.data(), grid.flags.size());
    return prepare_result(true, "", heights, flags, grid.minimum, grid.maximum);
}

bool OVSourceTerrainSamples::bind(const PackedFloat32Array &p_heights, const Vector2i &p_dimensions,
                                  const Vector2 &p_origin, double p_spacing, const PackedByteArray &p_flags, bool p_tiled) {
    if (core.is_bound() || !p_origin.is_finite()) return false;
    std::vector<float> h(p_heights.ptr(), p_heights.ptr() + p_heights.size());
    std::vector<uint8_t> f(p_flags.ptr(), p_flags.ptr() + p_flags.size());
    if (!core.bind(h, p_dimensions.x, p_dimensions.y, p_origin.x, p_origin.y, p_spacing, f, p_tiled)) return false;
    heights = p_heights.duplicate();
    flags = p_flags.duplicate();
    dimensions = p_dimensions;
    origin = p_origin;
    spacing = p_spacing;
    tiled = p_tiled;
    bound = true;
    return true;
}

double OVSourceTerrainSamples::height_at(double x, double z) const { return core.height_at(x, z); }

String OVSourceTerrainSamples::missing_floor_error(double x, double z) const {
    return String(core.missing_floor_error(x, z).c_str());
}

} // namespace godot
