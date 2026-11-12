#include "source_terrain_samples.hpp"

#include <godot_cpp/core/class_db.hpp>
#include <cmath>
#include <limits>
#include <algorithm>
#include <cstdint>

namespace godot {
namespace {
constexpr double INVALID_HEIGHT = std::numeric_limits<double>::quiet_NaN();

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

bool source_square_coordinate(const Variant &value, int64_t limit, int64_t &coordinate) {
    if (!is_finite_number(value)) return false;
    if (value.get_type() == Variant::INT) {
        const int64_t integer = static_cast<int64_t>(value);
        if (integer < 0 || integer >= limit) return false;
        coordinate = integer;
        return true;
    }
    const double number = static_cast<double>(value);
    // int() in the source provider truncates toward zero, so (-1, 0) maps to zero.
    // Bound before conversion to keep even very large finite floats well-defined.
    if (number <= -1.0 || number >= static_cast<double>(limit)) return false;
    coordinate = static_cast<int64_t>(number);
    return coordinate >= 0 && coordinate < limit;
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
    const int64_t canvas_width = canvas_dimensions.x;
    const int64_t canvas_height = canvas_dimensions.y;
    const int64_t source_width = source_dimensions.x;
    const int64_t source_height = source_dimensions.y;
    if (canvas_width < 2 || canvas_height < 2 || source_width < 2 || source_height < 2 ||
        row_step == 0 || row_step < -(canvas_height - 1) || row_step > canvas_height - 1) {
        return prepare_result(false, "invalid_frame");
    }

    const int64_t canvas_samples = canvas_width * canvas_height;
    const int64_t source_samples = source_width * source_height;
    const int64_t squares_width = source_width - 1;
    const int64_t squares_height = source_height - 1;
    const int64_t square_count = squares_width * squares_height;
    if (canvas_samples > MAX_CANVAS_SAMPLES || source_samples > MAX_CANVAS_SAMPLES || square_count > MAX_CANVAS_SAMPLES) {
        return prepare_result(false, "invalid_frame");
    }
    if (bytes.size() != canvas_samples * static_cast<int64_t>(sizeof(float))) {
        return prepare_result(false, "terrain_heightfield_size_mismatch");
    }

    const int64_t first_x = first_sample.x;
    const int64_t first_y = first_sample.y;
    const int64_t last_y = first_y + (source_height - 1) * row_step;
    if (first_x < 0 || first_x + source_width > canvas_width ||
        std::min(first_y, last_y) < 0 || std::max(first_y, last_y) >= canvas_height) {
        return prepare_result(false, "invalid_frame");
    }

    const PackedFloat32Array canvas = bytes.to_float32_array();
    if (canvas.size() != canvas_samples) return prepare_result(false, "terrain_heightfield_size_mismatch");
    PackedFloat32Array heights;
    heights.resize(source_samples);
    double minimum = std::numeric_limits<double>::infinity();
    double maximum = -std::numeric_limits<double>::infinity();
    for (int64_t source_y = 0; source_y < source_height; ++source_y) {
        const int64_t canvas_y = first_y + source_y * row_step;
        const int64_t canvas_row = canvas_y * canvas_width + first_x;
        const int64_t source_row = source_y * source_width;
        for (int64_t source_x = 0; source_x < source_width; ++source_x) {
            const float height = canvas[canvas_row + source_x];
            if (!std::isfinite(height)) return prepare_result(false, "terrain_heightfield_non_finite");
            heights[source_row + source_x] = height;
            minimum = std::min(minimum, static_cast<double>(height));
            maximum = std::max(maximum, static_cast<double>(height));
        }
    }

    PackedByteArray flags;
    flags.resize(square_count);
    for (int64_t source_y = 0; source_y < squares_height; ++source_y) {
        const int64_t row = source_y * squares_width;
        for (int64_t source_x = 0; source_x < squares_width; ++source_x) {
            flags[row + source_x] = ((source_x ^ source_y) & 1) == 0 ? SPLIT45 : 0;
        }
    }
    if (empty_squares.get_type() != Variant::ARRAY) {
        return prepare_result(false, "terrain_empty_squares_invalid");
    }
    const Array empty_array = empty_squares;
    for (int64_t index = 0; index < empty_array.size(); ++index) {
        const Variant raw_square = empty_array[index];
        if (raw_square.get_type() != Variant::ARRAY) return prepare_result(false, "terrain_empty_squares_invalid");
        const Array coordinates = raw_square;
        if (coordinates.size() != 2) return prepare_result(false, "terrain_empty_squares_invalid");
        int64_t x = 0;
        int64_t y = 0;
        if (!source_square_coordinate(coordinates[0], squares_width, x) ||
            !source_square_coordinate(coordinates[1], squares_height, y)) {
            return prepare_result(false, "terrain_empty_squares_invalid");
        }
        const int64_t flag_index = y * squares_width + x;
        flags[flag_index] = flags[flag_index] | EMPTY;
    }
    return prepare_result(true, "", heights, flags, minimum, maximum);
}

bool OVSourceTerrainSamples::bind(const PackedFloat32Array &p_heights, const Vector2i &p_dimensions,
                                  const Vector2 &p_origin, double p_spacing, const PackedByteArray &p_flags, bool p_tiled) {
    if (bound || p_dimensions.x < 2 || p_dimensions.y < 2 || !p_origin.is_finite() ||
        !std::isfinite(p_spacing) || p_spacing <= 0.0 ||
        static_cast<int64_t>(p_heights.size()) != static_cast<int64_t>(p_dimensions.x) * p_dimensions.y ||
        (!p_flags.is_empty() && static_cast<int64_t>(p_flags.size()) != static_cast<int64_t>(p_dimensions.x - 1) * (p_dimensions.y - 1))) return false;
    for (int64_t i = 0; i < p_heights.size(); ++i) if (!std::isfinite(p_heights[i])) return false;
    for (int64_t i = 0; i < p_flags.size(); ++i) if ((p_flags[i] & ~(SPLIT45 | EMPTY)) != 0) return false;
    heights = p_heights.duplicate();
    flags = p_flags.duplicate();
    dimensions = p_dimensions;
    origin = p_origin;
    spacing = p_spacing;
    tiled = p_tiled;
    bound = true;
    return true;
}

double OVSourceTerrainSamples::height_at(double x, double z) const {
    if (!bound || !std::isfinite(x) || !std::isfinite(z)) return INVALID_HEIGHT;
    double xp = (x - origin.x) / spacing;
    double yp = (-z - origin.y) / spacing;
    if (tiled && std::isfinite(xp) && std::isfinite(yp)) {
        // tile = 1: the block repeats (TerrainBlock::getHeight masks the square index with 0xff; Mac 0.7.3 0x227ebc-0x227f28).
        const double span_x = static_cast<double>(dimensions.x - 1), span_y = static_cast<double>(dimensions.y - 1);
        xp -= span_x * std::floor(xp / span_x);
        yp -= span_y * std::floor(yp / span_y);
    }
    if (!std::isfinite(xp) || !std::isfinite(yp) || xp < 0.0 || yp < 0.0 ||
        xp >= dimensions.x - 1 || yp >= dimensions.y - 1) return INVALID_HEIGHT;
    const int64_t sx = static_cast<int64_t>(std::floor(xp));
    const int64_t sy = static_cast<int64_t>(std::floor(yp));
    const int64_t index = sy * (dimensions.x - 1) + sx;
    const uint8_t square = flags.is_empty() ? ((((sx ^ sy) & 1) == 0) ? SPLIT45 : 0) : flags[index];
    if ((square & EMPTY) != 0) return INVALID_HEIGHT;
    const double fx = xp - static_cast<double>(sx);
    const double fy = yp - static_cast<double>(sy);
    const double bl = heights[sy * dimensions.x + sx];
    const double br = heights[sy * dimensions.x + sx + 1];
    const double tl = heights[(sy + 1) * dimensions.x + sx];
    const double tr = heights[(sy + 1) * dimensions.x + sx + 1];
    if ((square & SPLIT45) != 0) {
        if (fx > fy) return bl + fx * (br - bl) + fy * (tr - br);
        return bl + fx * (tr - tl) + fy * (tl - bl);
    }
    if (1.0 - fx > fy) return bl + fx * (br - bl) + fy * (tl - bl);
    return tr + (1.0 - fx) * (tl - tr) + (1.0 - fy) * (br - tr);
}

String OVSourceTerrainSamples::missing_floor_error(double x, double z) const {
    if (!bound) return "terrain_frame_unbound";
    double xp = (x - origin.x) / spacing;
    double yp = (-z - origin.y) / spacing;
    if (tiled && std::isfinite(xp) && std::isfinite(yp)) {
        // tile = 1: the block repeats (TerrainBlock::getHeight masks the square index with 0xff; Mac 0.7.3 0x227ebc-0x227f28).
        const double span_x = static_cast<double>(dimensions.x - 1), span_y = static_cast<double>(dimensions.y - 1);
        xp -= span_x * std::floor(xp / span_x);
        yp -= span_y * std::floor(yp / span_y);
    }
    if (std::isfinite(xp) && std::isfinite(yp) && xp >= 0.0 && yp >= 0.0 &&
        std::floor(xp) < dimensions.x - 1 && std::floor(yp) < dimensions.y - 1) return "terrain_no_floor";
    return "terrain_footprint_exceeded";
}

} // namespace godot
