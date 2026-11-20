#pragma once

#include "native_core/terrain_shadow_squares.hpp"

#include <cstdint>
#include <functional>
#include <vector>

namespace native_core {

/// A static point light as SceneLighting hands it to the terrain: the LightInfo that sgLightObject::registerLights (Windows 0x64f4d0)
/// builds for a light of type 4 (StaticLight set, SpotLight clear). Spot lights, and the sun, are not modelled here.
struct TerrainPointLight {
    ShadowPoint position;
    /// LightInfo colour (+0x1c, RGBA): the light's colour as registered.
    float colour[4]{1, 1, 1, 1};
    /// LightInfo radius (+0x3c).
    float radius{1.0f};
    /// LightInfo +0x54 LocalAmbientAmount: the share of the light that goes to the ambient term instead of the diffuse one.
    float local_ambient_amount{0.0f};
    /// LightInfo +0x60 UseNormals, +0x59 DoubleSidedAmbient and +0x49 castsShadows.
    bool use_normals{true};
    bool double_sided_ambient{false};
    bool casts_shadows{false};
};

/// What the light's zone restriction lets through, from the head of sgTerrainLightMap::sgCalculateLighting (Windows 0x648ea0).
/// `light_zone` and `other_zone` are LightInfo +0x4c and +0x50: the zone the light sits in (0 outside every interior zone) and the first other
/// zone its object overlaps (-1 for none, 0 when its box also reaches the outside). bVar3 = either is 0; the diffuse term is added when
/// DiffuseRestrictZone is clear or bVar3, the ambient term likewise with AmbientRestrictZone; the light is skipped when neither is.
struct PointLightZoneRule {
    bool diffuse;
    bool ambient;
    bool applies() const { return diffuse || ambient; }
};
PointLightZoneRule point_light_zone_rule(bool restrict_diffuse, bool restrict_ambient, int light_zone, int other_zone);

/// A 512 x 512 map of RGBA floats, index (row * 512 + column) * 4; column is the x lexel and row the y lexel.
using TerrainLightMap = std::vector<float>;

/// sgLightingModelAdvanced::sgLightingLM (Windows 0x6441a0) for a type 4 light, the diffuse output only: `position` and the raw terrain
/// normal `normal` (not normalised, as 0x603b80 returns it). Writes the RGBA the light adds at that point and the unit direction
/// to the light; returns false, writing nothing, when the point is farther than the radius.
/// The factor is clamp01((1 - LocalAmbientAmount) * attenuation * N.L), with N.L replaced by 1 when UseNormals is off and attenuation
/// 1 - d^2 / r^2 (0x6441a0 lines on `local_24 / +0xa4`, `+0x54`, `+0x60`).
bool point_light_diffuse(const TerrainPointLight &light, const ShadowPoint &position, const float normal[3], float out_colour[4], float out_direction[3]);

/// A ray test for lights that cast shadows: true when something solid lies on the segment. Supplied by the caller; the original runs
/// Container::castRay (0x5ed340) with type mask 0x40000000 against the statics' line-of-sight meshes (TSStatic::castRay 0x4c0d90).
using ShadowRayTest = std::function<bool(const ShadowPoint &start, const ShadowPoint &end)>;

/// Windows 0x648ea0 for one light: computes column/row bounds [c0, c1) and [r0, r1) by truncating (position +/- radius - origin) / lexel
/// toward zero (_ftol2 0x6e5b70) and clamping to [0, 511]; iterates with strict `<` and recomputes each row's sample y before incrementing
/// `row`, so row == r0 and row == r0 + 1 both sample `r0 * lexel` while subsequent rows sample `(row - 1) * lexel`. For each sample, takes the
/// terrain height and normal at the corner (0x603b80), asks the model, keeps the lexel when a colour channel exceeds 1/255 (0x7903f0), drops it
/// when the light casts shadows and the ray from the light to the point 0.5 m towards the light is blocked, and adds the colour to the map.
/// `heights` are the 256 x 256 words of the block, `square_size` its metres per square, `origin` the world position of the block's corner.
/// `empty_squares` (optional, 65536 bytes) skips lexels in empty squares, whose normal the original leaves stale.
/// `ray` may be empty: lights that cast shadows are then treated as unshadowed.
/// Cost: O(R^2 / (square/2)^2) lexels for a light of radius R, constant work each plus the ray test.
void accumulate_point_light(const TerrainPointLight &light, const std::uint16_t *heights, const std::uint8_t *empty_squares, int square_size, float origin_x, float origin_y,
                            const ShadowRayTest &ray, TerrainLightMap &map);

/// Windows 0x6481f0, run by 0x648900 before the map is added to the proxy's buffer: a 3 x 3 filter with weight 0.1 for the centre and the
/// corners and 0.125 for the four edge neighbours (the floats at 0x7f5f54..0x7f5f74); the border pixels keep their values and the
/// alpha starts at 1 before the weighted sum.
void filter_point_light_map(TerrainLightMap &map);

} // namespace native_core
