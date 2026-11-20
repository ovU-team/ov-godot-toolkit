#pragma once

#include <cstdint>
#include <functional>
#include <vector>

namespace native_core {

/// The random generator an fxShapeReplicator places its shapes with: the Park-Miller "minimal standard" generator
/// MRandomLCG of the 2015 client, a multiplier of 16807 modulo 2^31 - 1 (Windows 0x5b0a50 draws; 0x5b0a40 sets the seed;
/// its vftable at 0x7c60b0 holds setSeed, randI 0x5b0a50, randF 0x466500 in that order, and the replicator's constructor 0x4d2660
/// builds it with 0x5b0b40).
///
/// The seed is taken as given, with no check: CreateShapes (0x4d1c60) calls slot 0 with the object's Seed field before
/// the first shape, so the same Seed always gives the same shapes.
///
/// Cost: O(1) time and memory per draw, one integer division pair per draw above the seed 127773.
class ReplicatorRandom {
public:
    /// 0x5b0a40: store the seed unchanged. A seed of 0 or below 0 is not corrected (the sequence of 0 stays 0).
    void set_seed(std::int32_t seed) { seed_ = seed; }

    /// 0x5b0a50: the next seed, which is also the value drawn. For a seed below 0x1f31e the product is reduced directly;
    /// otherwise by the original's split (seed % 127773) * 16807 - (seed / 127773) * 2836, plus 0x7fffffff when that is not
    /// positive (Schrage's method). Signed 32-bit arithmetic, truncating division as the compiled code does.
    std::int32_t rand_int();

    /// 0x466500: rand_int() times 2^-31 (the double at 0x75ce00), converted to a double: a value in (0, 1).
    double rand_float() { return static_cast<double>(rand_int()) * 4.656612873077393e-10; }

    /// 0x405fa0: rand_float() * (max - min) + min, evaluated in extended precision and rounded once to a float, as the
    /// compiled code leaves it on the x87 stack until the store.
    float rand_range(float minimum, float maximum);

private:
    std::int32_t seed_ = 0;
};

/// The fields of an fxShapeReplicator (a ClientEditShapeReplicator in a mission) that CreateShapes (Windows 0x4d1c60) reads, with the
/// object offsets they have in the 2015 client's field table (initPersistFields 0x4d0d60).
struct ReplicatorSettings {
    std::int32_t seed{};                    ///< Seed, +0x28c
    std::uint32_t shape_count{};            ///< ShapeCount, +0x294
    std::uint32_t shape_retries{};          ///< ShapeRetries, +0x298: attempts per shape
    std::int32_t inner_radius[2]{};         ///< InnerRadiusX / Y, +0x2d0 / +0x2d4, metres
    std::int32_t outer_radius[2]{};         ///< OuterRadiusX / Y, +0x2d8 / +0x2dc
    bool allow_terrain{}, allow_interiors{}, allow_statics{}, allow_water{};  ///< AllowOn..., +0x2e4 .. +0x2e7
    bool allow_water_surface{};             ///< AllowWaterSurface, +0x2ed
    bool align_to_terrain{};                ///< AlignToTerrain, +0x2ec
    std::int32_t terrain_slope{};           ///< AllowedTerrainSlope, +0x2e8, degrees
    float terrain_alignment[3]{1, 1, 1};    ///< TerrainAlignment, +0x2f0
    bool fix_shape_aspect{};                ///< FixShapeAspect, +0x29c
    float scale_min[3]{1, 1, 1}, scale_max[3]{1, 1, 1};     ///< ShapeScaleMin / Max, +0x2a0 / +0x2ac
    float rotate_min[3]{}, rotate_max[3]{};                 ///< ShapeRotateMin / Max, +0x2b8 / +0x2c4, degrees
    std::int32_t offset_z{};                ///< OffsetZ, +0x2e0, metres
    bool hide_replications{};               ///< HideReplications, +0x2fd: no shapes at all
    bool has_shape{true};                   ///< ShapeFile is not the empty name (0x7532dc)
    std::uint32_t skip_draws{};             ///< a diagnostic, not the original: draws discarded after the seed is set (0 for CreateShapes)
    /// The replicator's own object-to-world rows (+0x188): three rows of four, translation last.
    float transform[3][4]{{1, 0, 0, 0}, {0, 1, 0, 0}, {0, 0, 1, 0}};
};

/// What Container::castRay (0x5ed340) reports for the nearest object on a segment: that object's type mask (+0x28), the hit point
/// and the unit normal in world space.
struct ReplicatorRayHit {
    std::uint32_t type_mask{};
    float point[3]{};
    float normal[3]{};
};

/// The placed shape's object-to-world rows (rotation from setMatrix of the quaternion, translation last) and scale.
struct ReplicatedShape {
    float transform[3][4]{};
    float scale[3]{1, 1, 1};
};

/// Object type bits CreateShapes tests the hit against (SimObjectTypes of the 2015 client, as 0x4d2022 .. 0x4d2067 read them).
constexpr std::uint32_t replicator_hit_terrain = 0x4, replicator_hit_interior = 0x8, replicator_hit_water = 0x10,
                        replicator_hit_static_shape = 0x400000;
/// The container masks of the two casts: 0x1d (static, terrain, interior, water) and 0xd (the same without water).
constexpr std::uint32_t replicator_mask_all = 0x1d, replicator_mask_without_water = 0xd;

/// Container::castRay for a segment; returns false when nothing matching `mask` lies on it. Shapes created earlier by the same
/// replicator are in the container when the next one casts (0x68ab90 registers each shape before its position is searched), so a caller that
/// models statics adds them through `placed`.
using ReplicatorRayCast = std::function<bool(const float start[3], const float end[3], std::uint32_t mask, ReplicatorRayHit &hit)>;

/// fxShapeReplicator::CreateShapes (Windows 0x4d1c60), one replicator: seeds the generator, then for each of ShapeCount shapes makes up to
/// ShapeRetries attempts. An attempt draws three numbers (two radii and an angle, 0x405fa0 order), puts the point in the replicator's
/// frame, casts a vertical segment from z = 2000 to z = -2000 through it (mask 0x1d) and accepts the hit when its type is allowed
/// (terrain, interior, static, water; a water hit with AllowWaterSurface off is cast again with mask 0xd) and the normal's z is at least
/// sin((90 - AllowedTerrainSlope) degrees). A shape that finds no place consumes its draws and is dropped. A placed shape takes, in this order, three
/// draws for the rotation angles (z, y, x ranges), then one draw (FixShapeAspect) or three for the scale, the position of the hit plus
/// OffsetZ, and either the terrain alignment (AlignToTerrain: the angles are TerrainAlignment times the normal) or the drawn angles in
/// radians, through the Euler-to-quaternion of 0x5afda0 (half angles, negated) and QuatF::setMatrix 0x5b0460.
///
/// Known differences: the local z of the placed point (the original reads an uninitialised stack float on the first attempt and the
/// previous shape's x scale afterwards) is taken as 0, which changes nothing for a replicator with no tilt because only a rotation about z
/// multiplies it by zero; intermediate sums are long double and rounded to float where the original stores a float.
///
/// Cost: O(n * a) casts for n shapes and a attempts, plus one cast of O(C) each for the caller's container; the generator is O(1) per draw.
/// `placed` receives each shape as it is created, so the caller's `cast` can include it from then on.
std::vector<ReplicatedShape> create_replicated_shapes(const ReplicatorSettings &settings, const ReplicatorRayCast &cast,
                                                      const std::function<void(const ReplicatedShape &)> &placed = {});

struct WaterFootprint;

/// A WaterBlock's surface as WaterBlock::castRay (Windows 0x612110) answers a segment: the block is the box from `position` to `position + scale` (object space is the unit
/// box, no rotation), and its surface is the plane of object-space z = 1, that is world z = position.z + scale.z. A segment that has one end at or above the
/// plane and the other at or below it (the original rejects one wholly below, and one wholly above falls through to no hit) crosses it at
/// t = (z0 - surface) / (z0 - z1); the hit's normal is up and its type is water (0x10).
///
/// The original then asks 0x5fa230 whether the crossing's (x, y) lies in the water's footprint (WaterFootprint); without a footprint set here every (x, y) inside the
/// block's rectangle counts as water. For the nine missions the two agree to the last digit of every world's result, because a ray that reaches the surface has terrain below it
/// and so a wet block; they differ only for a block with removeWetEdges set, which is not ported.
/// Cost: O(1) per query.
struct WaterBlockSurface {
    float position[3]{};
    float scale[3]{1, 1, 1};
    /// When set the crossing's (x, y) must also lie in this footprint (0x612110 asks 0x5fa230 after the crossing).
    const WaterFootprint *footprint{};

    /// On a hit returns true with the fraction `t` along start -> end and the surface height.
    bool cross(const float start[3], const float end[3], double &t, float &surface_z) const;
};

/// The footprint of a water block, as fluid::RebuildMasks (Windows 0x5f97b0) builds it and fluid::IsFluidAtXY (0x5fa230) reads it: terrain vertices of the block's
/// squares are marked where the terrain word is below (ShoreDepth / 2 + surface height) * 32, the squares are grouped in blocks of 8 x 8 (4 x 4 when the block is at
/// most 128 squares each way), and a block holds water when any vertex of its window of (side + 1)^2 vertices is marked; a point is in the footprint when its block holds water.
/// The block's own origin is the terrain square of its position (UpdateFluidRegion 0x6122f0 adds the terrain offset 1024 and divides by the square size).
///
/// Known differences, all from the part of fluid::SetInfo (0x5f9a40) whose float arguments the decompile hides: the origin square is the truncated position over the square
/// size, and the width in squares is `width_rounding` of the scale over the square size (truncated by default). removeWetEdges (the flood fill of 0x5f9510) is not ported
/// and must be 0.
/// Cost: O(W * H) to build for W x H squares (at most 256 x 256), O(1) per query.
struct WaterFootprint {
    int origin_x{}, origin_y{};    ///< terrain square of the block's corner
    int blocks_x{}, blocks_y{};
    bool small_blocks{};           ///< 4 x 4 squares per block (the block is at most 128 squares each way), else 8 x 8
    bool tile{};                   ///< the water repeats every 2048 metres (no range check, 0x5fa28d)
    std::vector<std::uint8_t> water;  ///< blocks_x * blocks_y, 1 where the block holds water

    /// `heights`: 256 x 256 words, index x + y * 256. `position`, `scale`: the block's. `shore_depth`: the mission's ShoreDepth. `ceil_width` selects rounding up of the width.
    void build(const std::uint16_t *heights, const float position[3], const float scale[3], float shore_depth, float square_size, bool ceil_width = false);
    /// IsFluidAtXY: `x`, `y` are world metres plus the terrain offset 1024 (WaterBlock::castRay 0x612110 adds the integer at +0x5cc). Returns false outside the blocks.
    bool at(float x, float y, float square_size = 8.0f) const;
};

/// The terrain block's surface for a vertical segment, as TerrainBlock::castRay (0x603230 -> castRayI 0x602c40) answers one: for a segment whose
/// x and y do not change it asks the height and normal of the point (0x603b80, no bounds or tile check) and takes the hit when it lies on the segment.
/// The heights are words of 1/32 metre, 256 x 256 vertices at `square_size` metres from `origin_x`, `origin_y`; each square is split into two triangles
/// along its (x, y) - (x + 1, y + 1) diagonal when ((x ^ ~y) & 1) is set (the flag buildGridMap 0x604ed0 stores, as 0x65b550's sweep reads it),
/// along (x + 1, y) - (x, y + 1) otherwise. An empty square gives no hit. The normal is the plane's, normalised.
/// Cost: O(1) per query.
struct TerrainSurface {
    const std::uint16_t *heights{};
    const std::uint8_t *empty_squares{};
    float square_size{8.0f};
    float origin_x{-1024.0f}, origin_y{-1024.0f};
    /// TerrainBlock's tile flag (field +0x3a8, default true: the constructor stores 1 at 0x60685a; the mission's `tile` field). Only the sloped ray (`segment_hits`) reads it, as 0x601e50 does:
    /// tiled, squares outside 0-255 wrap; not tiled, a ray outside the home block is refused. The straight-down query `at` never reads it.
    bool tile{true};

    /// The height and normal of the point, as getNormalAndHeight (0x603b80) answers the vertical branch of castRayI (0x602c40): both square indices are masked to 0-255 every time,
    /// whatever `tile` says, so a point outside the block reads the wrapped square. False only in an (after wrapping) empty square or for a non-finite point.
    bool at(float x, float y, float &z, float normal[3]) const;

    /// True when the segment from `start` to `end` crosses the surface: TerrainBlock::castRay (0x603230, with its grid walk 0x602c40 / 0x601e50) for a segment that is
    /// not vertical, as the point-light shadow ray (mask 0x40000000, which the terrain's constructor sets at 0x60681f) asks it. The squares the segment passes over
    /// are visited in order and each square's two triangles (split as `at` describes) are tested against the segment; an empty square is skipped. When `tile` is set the squares outside 0-255 wrap (indices masked with 0xff), so the block repeats every 256 squares; when it is not, a square outside the block is refused (0x601e50 returns at once for a tile
    /// other than the home block). A segment that lies wholly above the
    /// surface, or wholly outside the block when `tile` is false, does not hit; one that starts below it and ends above, or the reverse, does. A segment wholly underground reports no hit (not read in the original).
    /// Cost: O(L / square_size) squares for a segment of length L, constant work each.
    bool segment_hits(const float start[3], const float end[3]) const;
};

}  // namespace native_core