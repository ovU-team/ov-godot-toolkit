"""The per-object light of a placed shape, by the original's rule.

The original lights every shape with a light of its own, built from a sample S of the baked lighting under the object, not
from the Sun record alone. This module computes that sample and the light installed from it, at conversion time, so the
client binds two colours per placement instead of casting rays.

Sample S (SceneObject::vtable +0x104 = 0x5eff40, run once when the object is placed or moved; a static placement never slews):
  * the ray starts at the centre of the object's world box and ends SAMPLE_DEPTH (100.0, double at 0x756418) below it; the
    container is asked for terrain and interior hits (mask 0xc) and the nearest hit wins;
  * a terrain hit reads the terrain lightmap page at the hit, bilinear over four texels with no half-texel offset: the texel
    index is floor((hit - block position) / (squareSize / 2)) & 0x1ff (the squareSize int at TerrainBlock + 0x3dc times 0.5),
    the weights are the fractions, each 5-bit channel is read through 0x665040 (which swaps the cache's B and R bytes, so the
    page here is red, green, blue) and scaled by 1/31 (double at 0x78d6e0);
  * an interior hit reads the interior's per-vertex colour list (FUN_005ee460, one RGBA per winding index, scaled by 1/255, double
    at 0x754748), interpolated by the barycentric coordinates of the struck strip triangle; an interior with no colour list
    gives 1.0 in every channel;
  * no hit leaves the object's previous sample, which the constructors (0x5f0e30 and its callees) never initialise: there is
    no original value to reproduce, so the placement carries no light and is counted;
  * with receiveLMLighting (+0x5d) false the returned sample is (0, 0, 0) whatever the ray found (0x5eff40, tail).

Light install (0x6474f0, the block before the lights are gathered):
  * f = max over channels c with 0 < c < 0.35 of 0.35 / c (at least 1); S = clamp(S * f); then every channel is raised to 0.35
    (0x7562fc, 0x76d288);
  * TSStatic and StaticShape (+0x5c = 0, set by 0x4c1180 and 0x4bc7c0) with receiveSunLight (+0x5e, default 1): a directional
    light along the Sun's direction, ambient = the Sun record's ambient, diffuse = 0.8 * S (0x75cc80) when receiveLMLighting
    (+0x5d, default 1) else the Sun record's colour;
  * the same classes without receiveSunLight: an ambient light, ambient = diffuse = 0.5 * S (0x753710) with receiveLMLighting,
    else no light;
  * useCustomAmbientLighting (+0x60) without customAmbientSelfIllumination (+0x61): ambient = diffuse = 0.5 * customAmbientLighting;
  * every other SceneObject class (+0x5c = 1, the default of 0x5f0e30, kept by ShapeBase and InteractiveObject): ambient = diffuse
    = 0.5 * S, directional along the Sun's direction.
along_sun true means the light's direction is the Sun's; false means (0, 0, -1), the light travelling straight down (an ambient-type light
is installed through the same path as a directional one, 0x644990, so its diffuse still follows N.L). The direction is the Sun's when the object is in the outdoor zone and (0, 0, -1) otherwise; zones are not computed here, so every
placement is treated as outdoors (counted under "zone_not_computed" by the caller). The Sun's own global light is installed by
the client; the diffuse of every light is multiplied by clamp(1 - mean ambient) at install (0x644990), also by the client.

Cost: O(1) per placement for the terrain, O(T_i) per interior whose box holds the ray's x, y for T_i strip triangles; O(S) once
for the S squares of a terrain block (the surface height is read from the heightfield, 0.03125 per word).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

SAMPLE_DEPTH = 100.0          # double at 0x756418
FLOOR = 0.35                  # float 0x7562fc, double 0x76d288
TERRAIN_CHANNEL_SCALE = 1.0 / 31.0   # double at 0x78d6e0
INTERIOR_CHANNEL_SCALE = 1.0 / 255.0  # double at 0x754748
SCENE_OBJECT_SCALE = 0.5      # double at 0x753710
STATIC_SHAPE_SCALE = 0.8      # double at 0x75cc80
PAGE_SIZE = 512
BLOCK_SQUARES = 256
HEIGHT_SCALE = 0.03125        # 1 / 32, terrain height words

Vec3 = tuple[float, float, float]


def raise_and_floor(sample: Sequence[float]) -> Vec3:
    """0x6474f0: scale so the dimmest non-zero channel below FLOOR reaches it, clamp to 1, raise every channel to FLOOR."""
    factor = 1.0
    for c in sample:
        if 0.0 < c < FLOOR and FLOOR / c > factor:
            factor = FLOOR / c
    return tuple(max(min(c * factor, 1.0), FLOOR) for c in sample)  # type: ignore[return-value]


@dataclass
class TerrainField:
    """A terrain block as the sample ray sees it: heights, holes and the lightmap page.

    heights: 256 * 256 height words, index x + 256 * y (source x east, y north); empty: 256 * 256 flags (1 = hole) or None;
    page: 512 * 512 * 3 bytes of 5-bit channel values in the cache's B, G, R byte order (what the terrain converter reads).
    The block corner is -128 * square_size on both axes (TerrainBlock::onAdd), and the block tiles (the read wraps with & 0xff
    and & 0x1ff), as the original's container does.
    """
    heights: Sequence[int]
    empty: bytes | None
    square_size: float
    page: bytes

    def _corner(self) -> float:
        return -(BLOCK_SQUARES // 2) * self.square_size

    def surface_height(self, x: float, y: float) -> float | None:
        """Terrain surface height at source (x, y), None over a hole. The diagonal rule is 0x604ed0, flag bit 0 = (x ^ ~y) & 1."""
        fx = (x - self._corner()) / self.square_size
        fy = (y - self._corner()) / self.square_size
        sx_raw, sy_raw = math.floor(fx), math.floor(fy)
        sx, sy = sx_raw & 255, sy_raw & 255
        if self.empty is not None and self.empty[sx + sy * 256]:
            return None
        def h(ix: int, iy: int) -> float:
            return self.heights[(ix & 255) + ((iy & 255) << 8)] * HEIGHT_SCALE
        h00, h10, h01, h11 = h(sx, sy), h(sx + 1, sy), h(sx, sy + 1), h(sx + 1, sy + 1)
        u, v = fx - sx_raw, fy - sy_raw
        if ((sx ^ ~sy) & 1) != 0:
            return h00 + ((h10 - h00) * u + (h11 - h10) * v if u >= v else (h11 - h01) * u + (h01 - h00) * v)
        if u + v < 1.0:
            return h00 + (h10 - h00) * u + (h01 - h00) * v
        return h11 + (h11 - h01) * (u - 1.0) + (h11 - h10) * (v - 1.0)

    def lightmap(self, x: float, y: float) -> Vec3:
        """The page at source (x, y) as 0x5eff40 reads it: bilinear, texel i holding the value at coordinate i, red, green, blue."""
        texel = self.square_size * 0.5
        fx = (x - self._corner()) / texel
        fy = (y - self._corner()) / texel
        x0, y0 = math.floor(fx), math.floor(fy)
        tx, ty = fx - x0, fy - y0
        def texel_rgb(ix: int, iy: int) -> Vec3:
            o = ((ix & 0x1ff) + (iy & 0x1ff) * PAGE_SIZE) * 3
            return (self.page[o + 2] * TERRAIN_CHANNEL_SCALE, self.page[o + 1] * TERRAIN_CHANNEL_SCALE, self.page[o] * TERRAIN_CHANNEL_SCALE)
        e0, e1, e2, e3 = texel_rgb(x0, y0), texel_rgb(x0 + 1, y0), texel_rgb(x0, y0 + 1), texel_rgb(x0 + 1, y0 + 1)
        row0 = tuple(a + (b - a) * tx for a, b in zip(e0, e1))
        row1 = tuple(a + (b - a) * tx for a, b in zip(e2, e3))
        return tuple(a + (b - a) * ty for a, b in zip(row0, row1))  # type: ignore[return-value]

    def ray_down(self, x: float, y: float, z: float) -> float | None:
        """Height of the terrain hit by the segment (x, y, z) to (x, y, z - SAMPLE_DEPTH), None when it misses."""
        height = self.surface_height(x, y)
        if height is None or not (z - SAMPLE_DEPTH <= height <= z):
            return None
        return height


@dataclass
class InteriorShell:
    """One placed interior: strip triangles in source space with the vertex colour of each corner (None = no colour list)."""
    triangles: list[tuple[Vec3, Vec3, Vec3, tuple[Vec3, Vec3, Vec3] | None]]
    min_xy: tuple[float, float]
    max_xy: tuple[float, float]
    colours_known: bool = True

    def ray_down(self, x: float, y: float, z: float) -> tuple[float, Vec3 | None] | None:
        """Nearest strip-triangle hit of the vertical segment: (hit z, interpolated colour 0..1), or None.

        The colour is None when the interior's colour list is not available to the converter (colours_known false): the original
        relights such an interior live, which is not reproduced for interiors.
        """
        if not (self.min_xy[0] <= x <= self.max_xy[0] and self.min_xy[1] <= y <= self.max_xy[1]):
            return None
        best: tuple[float, Vec3] | None = None
        for a, b, c, colours in self.triangles:
            det = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
            if det == 0.0:
                continue
            u = ((x - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (y - a[1])) / det
            v = ((b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1])) / det
            if u < 0.0 or v < 0.0 or u + v > 1.0:
                continue
            hit = a[2] + (b[2] - a[2]) * u + (c[2] - a[2]) * v
            if not (z - SAMPLE_DEPTH <= hit <= z) or (best is not None and hit <= best[0]):
                continue
            w = 1.0 - u - v
            colour: Vec3 = (1.0, 1.0, 1.0) if colours is None else tuple(  # type: ignore[assignment]
                colours[0][i] * w + colours[1][i] * u + colours[2][i] * v for i in range(3))
            best = (hit, colour)
        if best is not None and not self.colours_known:
            return (best[0], None)
        return best


def interior_shell(points, surfaces, indices, colours: bytes | None, transform) -> InteriorShell:
    """Build the shell of a DIF detail level placed by `transform` = (position, axis, angle_degrees, scale) in source space.

    Each surface is drawn as a strip over indices[winding_start : winding_start + winding_count]; strip triangle j is
    (w[j-2], w[j-1], w[j]) for even j and (w[j-1], w[j-2], w[j]) for odd j (the strip loop inside 0x5eff40),
    and corner k of a surface takes colour entry winding_start + k of the RGBA list (one entry per winding index).
    """
    position, axis, angle, scale = transform
    length = math.sqrt(sum(a * a for a in axis))
    theta = -math.radians(angle) if length > 1e-12 else 0.0   # Torque yields the right-handed rotation by -angle
    k = tuple(a / length for a in axis) if length > 1e-12 else (0.0, 0.0, 1.0)
    cos_t, sin_t = math.cos(theta), math.sin(theta)

    def world(p) -> Vec3:
        v = (p[0] * scale[0], p[1] * scale[1], p[2] * scale[2])
        cross = (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0])
        dot = k[0] * v[0] + k[1] * v[1] + k[2] * v[2]
        return tuple(v[i] * cos_t + cross[i] * sin_t + k[i] * dot * (1.0 - cos_t) + position[i] for i in range(3))  # type: ignore[return-value]

    cache: dict[int, Vec3] = {}
    def point(i: int) -> Vec3:
        if i not in cache:
            cache[i] = world(points[i])
        return cache[i]

    def colour(entry: int) -> Vec3 | None:
        if colours is None or (entry + 1) * 4 > len(colours):
            return None
        return tuple(colours[entry * 4 + c] * INTERIOR_CHANNEL_SCALE for c in range(3))  # type: ignore[return-value]

    triangles = []
    for s in surfaces:
        start, count = s.winding_start, s.winding_count
        for j in range(2, count):
            order = (j - 2, j - 1, j) if j % 2 == 0 else (j - 1, j - 2, j)
            corners = [colour(start + o) for o in order]
            triangles.append((point(indices[start + order[0]]), point(indices[start + order[1]]), point(indices[start + order[2]]),
                              None if any(c is None for c in corners) else tuple(corners)))  # type: ignore[arg-type]
    xs = [p[0] for p in cache.values()] or [0.0]
    ys = [p[1] for p in cache.values()] or [0.0]
    return InteriorShell(triangles, (min(xs), min(ys)), (max(xs), max(ys)))


def box_centre(shape_bounds: Sequence[float], position: Sequence[float], axis: Sequence[float], angle_degrees: float,
               scale: Sequence[float]) -> Vec3:
    """World-box centre of a shape placed in source space: the placed image of the shape's bounds centre.

    shape_bounds is the DTS header box (min x, y, z, max x, y, z) in the shape's source axes. The AABB of an oriented box is
    centred on the image of the box's centre, so the AABB need not be built.
    """
    c = tuple((shape_bounds[i] + shape_bounds[i + 3]) * 0.5 for i in range(3))
    length = math.sqrt(sum(a * a for a in axis))
    theta = -math.radians(angle_degrees) if length > 1e-12 else 0.0
    k = tuple(a / length for a in axis) if length > 1e-12 else (0.0, 0.0, 1.0)
    v = (c[0] * scale[0], c[1] * scale[1], c[2] * scale[2])
    cross = (k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0])
    dot = k[0] * v[0] + k[1] * v[1] + k[2] * v[2]
    return tuple(v[i] * math.cos(theta) + cross[i] * math.sin(theta) + k[i] * dot * (1.0 - math.cos(theta)) + position[i] for i in range(3))  # type: ignore[return-value]


def _truthy(properties: dict, name: str, default: bool) -> bool:
    for key, value in properties.items():
        if key.casefold() == name.casefold():
            return str(value).strip().lower() not in ("0", "false", "")
    return default


def _vector(properties: dict, name: str) -> Vec3 | None:
    for key, value in properties.items():
        if key.casefold() == name.casefold():
            parts = value if isinstance(value, (list, tuple)) else str(value).split()
            if len(parts) >= 3:
                return (float(parts[0]), float(parts[1]), float(parts[2]))
    return None


def _static_shape_sun_with_sample(scaled_sample: Vec3, sun_ambient: Vec3) -> dict:
    """Sun-lit static shape (+0x5c = 0, receiveSunLight) with receiveLMLighting: diffuse = 0.8 * floored S, ambient = the Sun's ambient.

    0x6478f2-0x647941 sets the ambient from the Sun's light (+0x2c of the Sun record's light) and 0x647965-0x647a3e sets the
    diffuse to 0.8 (double at 0x75cc80) times the floored sample. Without receiveLMLighting the diffuse is the Sun's colour.
    """
    return {"ambient": tuple(sun_ambient), "diffuse": scaled_sample, "along_sun": True, "recipe": "static_shape_sun_lightmap"}


STATIC_SHAPE_CLASSES = ("ClientEditTSStatic", "TSStatic", "StaticShape")


def install_light(class_name: str, properties: dict, sample: Vec3 | None, sun_ambient: Vec3, sun_colour: Vec3) -> dict | None:
    """The light 0x6474f0 builds for one object, before the client's install step; None when the original installs no light.

    `sample` is S as 0x5eff40 returns it (see the module text); None when the sample is undefined (no ray hit). Returns
    {"ambient": rgb, "diffuse": rgb, "along_sun": bool, "recipe": str}; the client multiplies diffuse by clamp(1 - mean ambient)
    (0x644990) and adds the Sun's own light. Raises ValueError when the sample is needed and undefined.
    """
    receive_lm = _truthy(properties, "receiveLMLighting", True)
    receive_sun = _truthy(properties, "receiveSunLight", True)
    custom = _truthy(properties, "useCustomAmbientLighting", False)
    custom_self = _truthy(properties, "customAmbientSelfIllumination", False)

    def lit(scale: float) -> Vec3:
        if sample is None:
            raise ValueError("sample undefined")
        floored = raise_and_floor((0.0, 0.0, 0.0) if not receive_lm else sample)
        return tuple(c * scale for c in floored)  # type: ignore[return-value]

    if class_name in STATIC_SHAPE_CLASSES:
        if custom and not custom_self:
            colour = _vector(properties, "customAmbientLighting") or (0.0, 0.0, 0.0)
            half = tuple(c * SCENE_OBJECT_SCALE for c in colour)
            return {"ambient": half, "diffuse": half, "along_sun": False, "recipe": "custom_ambient"}
        if not receive_sun:
            if not receive_lm:
                return None
            half = lit(SCENE_OBJECT_SCALE)
            return {"ambient": half, "diffuse": half, "along_sun": False, "recipe": "static_shape_no_sun"}
        if not receive_lm:
            return {"ambient": tuple(sun_ambient), "diffuse": tuple(sun_colour), "along_sun": True, "recipe": "static_shape_sun"}
        return _static_shape_sun_with_sample(lit(STATIC_SHAPE_SCALE), sun_ambient)
    half = lit(SCENE_OBJECT_SCALE)
    return {"ambient": half, "diffuse": half, "along_sun": True, "recipe": "scene_object"}


def needs_sample(class_name: str, properties: dict) -> bool:
    """True when install_light reads S for this placement."""
    receive_lm = _truthy(properties, "receiveLMLighting", True)
    receive_sun = _truthy(properties, "receiveSunLight", True)
    custom = _truthy(properties, "useCustomAmbientLighting", False) and not _truthy(properties, "customAmbientSelfIllumination", False)
    if class_name in STATIC_SHAPE_CLASSES:
        if custom:
            return False
        return receive_lm
    return True
