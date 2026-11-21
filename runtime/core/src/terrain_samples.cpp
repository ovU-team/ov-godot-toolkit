#include "native_core/terrain_samples.hpp"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <limits>

namespace native_core {
namespace {
constexpr double INVALID_HEIGHT = std::numeric_limits<double>::quiet_NaN();

TerrainGrid failure(const char *error) {
    TerrainGrid grid;
    grid.error = error;
    return grid;
}

// int() in the source provider truncates toward zero, so (-1, 0) maps to zero.
bool square_coordinate(double number, int64_t limit, int64_t &coordinate) {
    if (!std::isfinite(number) || number <= -1.0 || number >= static_cast<double>(limit)) return false;
    coordinate = static_cast<int64_t>(number);
    return coordinate >= 0 && coordinate < limit;
}
}

TerrainGrid prepare_terrain_grid(const uint8_t *bytes, int64_t byte_count,
                                 int64_t canvas_width, int64_t canvas_height,
                                 int64_t source_width, int64_t source_height,
                                 int64_t first_x, int64_t first_y, int64_t row_step,
                                 bool empty_well_formed,
                                 const std::vector<std::array<double, 2>> &empty_squares) {
    if (canvas_width < 2 || canvas_height < 2 || source_width < 2 || source_height < 2 ||
        row_step == 0 || row_step < -(canvas_height - 1) || row_step > canvas_height - 1) {
        return failure("invalid_frame");
    }
    const int64_t canvas_samples = canvas_width * canvas_height;
    const int64_t source_samples = source_width * source_height;
    const int64_t squares_width = source_width - 1;
    const int64_t squares_height = source_height - 1;
    const int64_t square_count = squares_width * squares_height;
    if (canvas_samples > TERRAIN_MAX_CANVAS_SAMPLES || source_samples > TERRAIN_MAX_CANVAS_SAMPLES ||
        square_count > TERRAIN_MAX_CANVAS_SAMPLES) return failure("invalid_frame");
    if (byte_count != canvas_samples * static_cast<int64_t>(sizeof(float))) {
        return failure("terrain_heightfield_size_mismatch");
    }
    const int64_t last_y = first_y + (source_height - 1) * row_step;
    if (first_x < 0 || first_x + source_width > canvas_width ||
        std::min(first_y, last_y) < 0 || std::max(first_y, last_y) >= canvas_height) {
        return failure("invalid_frame");
    }

    TerrainGrid grid;
    grid.heights.resize(source_samples);
    double minimum = std::numeric_limits<double>::infinity();
    double maximum = -std::numeric_limits<double>::infinity();
    for (int64_t sy = 0; sy < source_height; ++sy) {
        const int64_t canvas_row = (first_y + sy * row_step) * canvas_width + first_x;
        for (int64_t sx = 0; sx < source_width; ++sx) {
            float height;
            std::memcpy(&height, bytes + (canvas_row + sx) * sizeof(float), sizeof(float));
            if (!std::isfinite(height)) return failure("terrain_heightfield_non_finite");
            grid.heights[sy * source_width + sx] = height;
            minimum = std::min(minimum, static_cast<double>(height));
            maximum = std::max(maximum, static_cast<double>(height));
        }
    }
    grid.flags.resize(square_count);
    for (int64_t sy = 0; sy < squares_height; ++sy) {
        for (int64_t sx = 0; sx < squares_width; ++sx) {
            grid.flags[sy * squares_width + sx] = ((sx ^ sy) & 1) == 0 ? TERRAIN_SPLIT45 : 0;
        }
    }
    if (!empty_well_formed) return failure("terrain_empty_squares_invalid");
    for (const auto &square : empty_squares) {
        int64_t x = 0, y = 0;
        if (!square_coordinate(square[0], squares_width, x) || !square_coordinate(square[1], squares_height, y)) {
            return failure("terrain_empty_squares_invalid");
        }
        grid.flags[y * squares_width + x] |= TERRAIN_EMPTY;
    }
    grid.ok = true;
    grid.minimum = minimum;
    grid.maximum = maximum;
    return grid;
}

bool TerrainSamples::bind(const std::vector<float> &heights, int64_t width, int64_t height,
                          double origin_x, double origin_y, double spacing,
                          const std::vector<uint8_t> &flags, bool tiled) {
    if (bound_ || width < 2 || height < 2 || !std::isfinite(origin_x) || !std::isfinite(origin_y) ||
        !std::isfinite(spacing) || spacing <= 0.0 ||
        static_cast<int64_t>(heights.size()) != width * height ||
        (!flags.empty() && static_cast<int64_t>(flags.size()) != (width - 1) * (height - 1))) return false;
    for (float value : heights) if (!std::isfinite(value)) return false;
    for (uint8_t flag : flags) if ((flag & ~(TERRAIN_SPLIT45 | TERRAIN_EMPTY)) != 0) return false;
    heights_ = heights;
    flags_ = flags;
    width_ = width;
    height_ = height;
    origin_x_ = origin_x;
    origin_y_ = origin_y;
    spacing_ = spacing;
    tiled_ = tiled;
    bound_ = true;
    return true;
}

bool TerrainSamples::grid_position(double x, double z, double &xp, double &yp) const {
    xp = (x - origin_x_) / spacing_;
    yp = (-z - origin_y_) / spacing_;
    if (tiled_ && std::isfinite(xp) && std::isfinite(yp)) {
        const double span_x = static_cast<double>(width_ - 1), span_y = static_cast<double>(height_ - 1);
        xp -= span_x * std::floor(xp / span_x);
        yp -= span_y * std::floor(yp / span_y);
    }
    return std::isfinite(xp) && std::isfinite(yp);
}

double TerrainSamples::height_at(double x, double z) const {
    if (!bound_ || !std::isfinite(x) || !std::isfinite(z)) return INVALID_HEIGHT;
    double xp, yp;
    if (!grid_position(x, z, xp, yp) || xp < 0.0 || yp < 0.0 || xp >= width_ - 1 || yp >= height_ - 1) return INVALID_HEIGHT;
    const int64_t sx = static_cast<int64_t>(std::floor(xp));
    const int64_t sy = static_cast<int64_t>(std::floor(yp));
    const uint8_t square = flags_.empty() ? ((((sx ^ sy) & 1) == 0) ? TERRAIN_SPLIT45 : 0) : flags_[sy * (width_ - 1) + sx];
    if ((square & TERRAIN_EMPTY) != 0) return INVALID_HEIGHT;
    const double fx = xp - static_cast<double>(sx);
    const double fy = yp - static_cast<double>(sy);
    const double bl = heights_[sy * width_ + sx];
    const double br = heights_[sy * width_ + sx + 1];
    const double tl = heights_[(sy + 1) * width_ + sx];
    const double tr = heights_[(sy + 1) * width_ + sx + 1];
    if ((square & TERRAIN_SPLIT45) != 0) {
        if (fx > fy) return bl + fx * (br - bl) + fy * (tr - br);
        return bl + fx * (tr - tl) + fy * (tl - bl);
    }
    if (1.0 - fx > fy) return bl + fx * (br - bl) + fy * (tl - bl);
    return tr + (1.0 - fx) * (tl - tr) + (1.0 - fy) * (br - tr);
}

std::string TerrainSamples::missing_floor_error(double x, double z) const {
    if (!bound_) return "terrain_frame_unbound";
    double xp, yp;
    if (grid_position(x, z, xp, yp) && xp >= 0.0 && yp >= 0.0 &&
        std::floor(xp) < width_ - 1 && std::floor(yp) < height_ - 1) return "terrain_no_floor";
    return "terrain_footprint_exceeded";
}

} // namespace native_core
