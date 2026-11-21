#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace native_core {

/**
 * @brief Source-grid terrain height sampling without any Godot types.
 *
 * Coordinates are source metres on the x/z ground plane; a world point (x, z)
 * maps to grid (x - origin_x) / spacing and (-z - origin_y) / spacing. Heights
 * are row-major, `width * height` samples; flags are per square,
 * `(width - 1) * (height - 1)` bytes of SPLIT45 and EMPTY. Tiled grids repeat
 * with period (dimension - 1) * spacing (TerrainBlock::getHeight, Mac 0.7.3
 * 0x227ebc-0x227f28). Heights are float32 as in the source; interpolation is double.
 * Cost: height_at is O(1); prepare_terrain_grid is O(S + E) in source samples S
 * and empty squares E.
 */
constexpr uint8_t TERRAIN_SPLIT45 = 1;
constexpr uint8_t TERRAIN_EMPTY = 2;
constexpr int64_t TERRAIN_MAX_CANVAS_SAMPLES = 16 * 1024 * 1024;

/** @brief Result of extracting a source grid from a canvas; `error` is empty when `ok`. */
struct TerrainGrid {
    bool ok = false;
    std::string error;
    std::vector<float> heights;
    std::vector<uint8_t> flags;
    double minimum = 0.0;
    double maximum = 0.0;
};

/**
 * @brief Extract a source grid from a little-endian float32 canvas and build its level-0 flags.
 *
 * `first_x`/`first_y` is the canvas sample copied to source (0, 0); `row_step` advances
 * the canvas row per source row. Error classes: invalid_frame,
 * terrain_heightfield_size_mismatch, terrain_heightfield_non_finite,
 * terrain_empty_squares_invalid. `empty_well_formed` is false when the caller's empty-square
 * list was not an array of finite coordinate pairs; coordinates truncate toward zero.
 */
TerrainGrid prepare_terrain_grid(const uint8_t *bytes, int64_t byte_count,
                                 int64_t canvas_width, int64_t canvas_height,
                                 int64_t source_width, int64_t source_height,
                                 int64_t first_x, int64_t first_y, int64_t row_step,
                                 bool empty_well_formed,
                                 const std::vector<std::array<double, 2>> &empty_squares);

/** @brief Bound, immutable height grid; see file comment for the coordinate frame. */
class TerrainSamples {
public:
    /** @brief Copy a grid in. False (and unchanged) if already bound or any argument is invalid. */
    bool bind(const std::vector<float> &heights, int64_t width, int64_t height,
              double origin_x, double origin_y, double spacing,
              const std::vector<uint8_t> &flags, bool tiled);
    /** @brief Height at world (x, z), or NaN with no floor (outside, empty square, unbound). */
    double height_at(double x, double z) const;
    /** @brief Why height_at is NaN: terrain_frame_unbound, terrain_no_floor or terrain_footprint_exceeded. */
    std::string missing_floor_error(double x, double z) const;
    bool is_bound() const { return bound_; }
    bool is_tiled() const { return tiled_; }
    int64_t width() const { return width_; }
    int64_t height() const { return height_; }
    double origin_x() const { return origin_x_; }
    double origin_y() const { return origin_y_; }
    double spacing() const { return spacing_; }
    const std::vector<uint8_t> &flags() const { return flags_; }

private:
    bool grid_position(double x, double z, double &xp, double &yp) const;
    std::vector<float> heights_;
    std::vector<uint8_t> flags_;
    int64_t width_ = 0, height_ = 0;
    double origin_x_ = 0.0, origin_y_ = 0.0, spacing_ = 0.0;
    bool bound_ = false, tiled_ = false;
};

} // namespace native_core
