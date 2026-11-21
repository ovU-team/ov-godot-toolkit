#pragma once

#include "native_core/terrain_samples.hpp"

#include <godot_cpp/classes/ref_counted.hpp>
#include <godot_cpp/variant/packed_byte_array.hpp>
#include <godot_cpp/variant/packed_float32_array.hpp>
#include <godot_cpp/variant/dictionary.hpp>
#include <godot_cpp/variant/variant.hpp>
#include <godot_cpp/variant/vector2.hpp>
#include <godot_cpp/variant/vector2i.hpp>

namespace godot {

/** Immutable source-grid height frame. Heights and flags are copied at bind time;
 * coordinates use source metres and Godot's x/z ground plane. */
class OVSourceTerrainSamples : public RefCounted {
    GDCLASS(OVSourceTerrainSamples, RefCounted)

    PackedFloat32Array heights;
    PackedByteArray flags;
    Vector2i dimensions;
    Vector2 origin;
    double spacing = 0.0;
    bool bound = false;
    bool tiled = false;
    native_core::TerrainSamples core;

protected:
    static void _bind_methods();

public:
    static constexpr int64_t SPLIT45 = native_core::TERRAIN_SPLIT45;
    static constexpr int64_t EMPTY = native_core::TERRAIN_EMPTY;
    static constexpr int64_t MAX_CANVAS_SAMPLES = native_core::TERRAIN_MAX_CANVAS_SAMPLES;

    /** Extract a source grid from a byte-encoded float32 canvas and prepare its level-0 flags.
     *
     * `first_sample` is the canvas coordinate copied to source (0, 0); `row_step`
     * advances the canvas row for each source row, preserving source orientation.
     * Only selected height samples must be finite. Empty-square coordinates accept
     * finite numeric values and truncate toward zero, matching the source provider.
     * Returns the legacy heightfield size, non-finite-sample, or empty-square error
     * class, and `invalid_frame` for dimensions or mapping that cannot be represented.
     * The canvas and derived arrays are capped at `MAX_CANVAS_SAMPLES` to bound allocation.
     */
    static Dictionary prepare_canvas(const PackedByteArray &bytes,
                                     const Vector2i &canvas_dimensions,
                                     const Vector2i &source_dimensions,
                                     const Vector2i &first_sample,
                                     int64_t row_step,
                                     const Variant &empty_squares);

    bool bind(const PackedFloat32Array &p_heights, const Vector2i &p_dimensions,
              const Vector2 &p_origin, double p_spacing, const PackedByteArray &p_flags = PackedByteArray(), bool p_tiled = false);
    double height_at(double x, double z) const;
    String missing_floor_error(double x, double z) const;
    bool is_bound() const { return bound; }
    /** True when the mission's TerrainBlock has tile = 1: heights repeat with period (dimensions - 1) * spacing. */
    bool is_tiled() const { return tiled; }
    Vector2i get_dimensions() const { return dimensions; }
    Vector2 get_origin() const { return origin; }
    double get_spacing() const { return spacing; }
    PackedByteArray get_flags() const { return flags; }
};

} // namespace godot
