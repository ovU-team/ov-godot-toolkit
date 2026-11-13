#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>

namespace native_core {

/// Sun and ambient of a mission's ClientEditSun block, colours as RGB in 0..1.
struct TerrainSun {
    double azimuth_degrees{};
    double elevation_degrees{};
    float color[3]{};
    float ambient[3]{};
};

/// Immutable inputs of one terrain relight (sun and ambient only; no object
/// shadows or point lights, whose fraction stays 1 and whose buffer stays empty).
struct TerrainRelightInput {
    /// 256 x 256 height words, index x + y * 256, metres = word / 32 (the .ter order).
    const std::uint16_t *heights{};
    double square_size{8.0};
    TerrainSun sun{};
    /// $pref::sceneLighting::terrainGenerateLevel; N = 4^g samples per lexel.
    unsigned generate_level{1};
};

/// One finished line of lexels, delivered once and in sweep order.
///
/// `bgr` holds 512 triples of 5-bit values 0..31 in the cache's byte order
/// (byte 0 blue, byte 1 green, byte 2 red). The line is page row `index` when
/// `is_row`, otherwise page column `index`; entries ascend along the other axis.
/// `shadowed_samples` (512 entries, 0..N) counts self-shadowed samples per lexel.
struct TerrainLexelLine {
    bool is_row{};
    std::size_t index{};
    const std::uint8_t *bgr{};
    const std::uint8_t *shadowed_samples{};
};

using TerrainLexelSink = std::function<void(const TerrainLexelLine &)>;

constexpr std::size_t terrain_page_size = 512;

/// Computes every lexel once and hands each finished line to `sink`.
///
/// Deterministic, single-threaded, allocation bounded by a few lines of
/// scratch (about 12 KiB beyond the caller's heights). Both outputs consume
/// the same values: the original-format writer collects lines into the 512 x
/// 512 x 3 page, the runtime path forwards lines to a texture without ever
/// holding the page. Returns false for invalid input (null heights, level > 3,
/// non-positive square size).
bool relight_terrain(const TerrainRelightInput &input, const TerrainLexelSink &sink);

/// Original-format output: the 512 x 512 x 3 B,G,R page bytes of the .lm terrain chunk
/// (before PNG encoding). `page` must hold terrain_page_size^2 * 3 bytes.
bool relight_terrain_page(const TerrainRelightInput &input, std::uint8_t *page,
                          std::uint8_t *shadowed_samples = nullptr);

} // namespace native_core
