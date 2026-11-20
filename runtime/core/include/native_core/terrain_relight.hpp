#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>

#include "native_core/shadow_volume_bsp.hpp"

namespace native_core {

/// Sun and ambient of a mission's ClientEditSun block, colours as RGB in 0..1.
struct TerrainSun {
    double azimuth_degrees{};
    double elevation_degrees{};
    float color[3]{};
    float ambient[3]{};
};

/// The object-shadow inputs of the sun pass (SceneLighting::TerrainProxy::light 0x65b550 builds them before it calls
/// lightVector 0x657c80): the squares the casters marked and the shadow volume tree of their polygons.
struct TerrainObjectShadow {
    /// Bitmap of 65536 squares, shadow_square_bitmap_bytes bytes, bit y * 256 + x (see mark_shadowed_squares).
    const std::uint8_t *marked_squares{};
    const ShadowVolumeBsp *volumes{};
    /// World position of the block's corner (the block's +0xc8 / +0xd8).
    float origin_x{-1024.0f}, origin_y{-1024.0f};
    /// $pref::sceneLighting::terrainAllowLexelSplits, read at 0x657c80 (default 0). When true the sweep leaves every lexel's lit
    /// fraction at 1: the original then splits lexels elsewhere and never asks the tree.
    bool allow_lexel_splits{false};
};

/// Immutable inputs of one terrain relight (the sun pass, with the object-shadow fraction when `object_shadow` is set;
/// point lights are not part of it).
struct TerrainRelightInput {
    /// 256 x 256 height words, index x + y * 256, metres = word / 32 (the .ter order).
    const std::uint16_t *heights{};
    /// Optional 256 x 256 bytes, index x + y * 256, non-zero for an empty square (the mission's
    /// emptySquares run list as unpacked by 0x6058b0). getNormal (0x603980) writes no normal for a
    /// vertex that lies in an empty square; the sweep then reuses the stale slot. Known difference from the
    /// original: the slot starts at zero here, while the original's is uninitialised stack (0x657c80). Null means no
    /// empty squares.
    const std::uint8_t *empty_squares{};
    /// Whole metres per square (the sweep scales its drop by the integer, 0x657c80); at least 1.
    double square_size{8.0};
    TerrainSun sun{};
    /// $pref::sceneLighting::terrainGenerateLevel, 0..4 as clamped at 0x657c80; N = 4^g samples per lexel.
    /// The original's default when the pref is unset is 0.
    unsigned generate_level{1};
    /// Null means no object shadows (every lit fraction 1). Not owned.
    const TerrainObjectShadow *object_shadow{};
    /// The finished point-light map (512 * 512 RGBA floats, index (row * 512 + column) * 4, see terrain_point_lights.hpp) that 0x657ab0 adds to the
    /// clamped sun value of each lexel before clamping again and packing. Null means no point lights. Not owned.
    const float *point_light_map{};
    /// Optional diagnostic output, not part of the original: 512 * 512 * 3 floats, index (row * 512 + column) * 3 + channel (0 red, 1 green, 2 blue, the sun colour's order; the page stores them reversed), receiving each
    /// value after the sun pass clamp and the point-light add, before the 5-bit packing. Null for none. Not owned.
    float *raw_values{};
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

/// The unit direction the sun's light travels (from the sun to the ground) that Windows 0x657c80 reads from the light
/// (Sun::unpackUpdate 0x5ffd20, getVectorFromAngles 0x5ac1b0, conformLight 0x5ffc30, normalised again on entry).
/// Returns false, still writing `out`, when both horizontal components are zero: the original then writes no lexel.
bool terrain_light_vector(const TerrainSun &sun, float out[3]);

/// Computes every lexel once and hands each finished line to `sink`.
///
/// Port of SceneLighting::TerrainProxy::lightVector (Windows 0x657c80), the sun pass with the object-shadow fraction: sun vector from
/// Sun::unpackUpdate 0x5ffd20 / getVectorFromAngles 0x5ac1b0 / conformLight 0x5ffc30, vertex normals from
/// TerrainBlock::getNormal 0x603980, the diagonal rule of 0x604ed0 (flag bit 0 = (x ^ ~y) & 1), the pack of
/// 0x657a00 / 0x657ab0 (truncate(v * 31 + 0.5), 5-5-5, byte order B,G,R).
///
/// With `input.object_shadow`, the first sample of every lexel in a square that the casters marked (sgMarkStaticShadow 0x65ac20) asks the
/// shadow volume tree for the lit fraction of the lexel's quad and scales colour * N.L by it before the ambient is added; a lexel whose
/// centre normal faces away from the sun gets 0, and `terrainAllowLexelSplits` leaves the fraction at 1. Point lights
/// (sgCalculateLighting 0x648ea0) are not part of this function.
///
/// Lines arrive in sweep order: ascending or descending along the page axis the light's dominant horizontal
/// component selects. Nothing is delivered, and the call still returns true, when the sun's horizontal
/// components are both zero (the original returns before writing, 0x657c80).
///
/// Cost: O(S^2) with S = 512 << generate_level samples per edge, that is O(P * 4^g) for P = 512 * 512 lexels,
/// plus O(S) per finished line (measured at level 1: 7 ms for the page). Memory beyond the caller's heights
/// is a fixed part plus two horizon lines of S floats (22.8 KiB at level 1, measured). Deterministic and single-threaded. Both outputs consume the same
/// values: the original-format writer collects lines into the 512 x 512 x 3 page, the runtime path forwards lines
/// to a texture without ever holding the page. Returns false for invalid input (null heights, level > 4,
/// square size below 1).
///
/// Object-shadow cost, in L marked lexels (at most P) and a tree of V volumes and D depth: O(L * (D + splits)) tree work,
/// O(1) per lexel for the quad and area. Measured on HubDay (level 1, V = 10,247, 128,749 nodes): 0.041 s for the page
/// beside 0.007 s without objects, 11.9 MB peak resident for the whole comparison process.
bool relight_terrain(const TerrainRelightInput &input, const TerrainLexelSink &sink);

/// Original-format output: the 512 x 512 x 3 B,G,R page bytes of the .lm terrain chunk
/// (before PNG encoding). `page` must hold terrain_page_size^2 * 3 bytes.
bool relight_terrain_page(const TerrainRelightInput &input, std::uint8_t *page,
                          std::uint8_t *shadowed_samples = nullptr);

} // namespace native_core