"""Terrain detail pass, measured in a real Godot render of the source terrain shader (perspective camera, 800 x 200 viewport)."""
from __future__ import annotations

import json
import math
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from harness import run_script

SCRIPT = Path(__file__).with_name("terrain_detail.gd")
GLOBALS = ["ovu_layer_off_terrain_blend", "ovu_layer_off_terrain_lightmap"]
# Ground layer 160 blended against the neutral lumel 15 is 148 (test_terrain_lightmap.py); with no page bound the light factor is
# 0.5, so the lit ground leaves the lightmap pass as 148 / 255.
GROUND = 148 / 255
# Viewport 800 wide, horizontal field of view 90 degrees: near / (right - left) = 1 / 2, so k = 800 * 1/2 = 400 and for squareSize 8
# D = 0.015625 * 8 * 400 - (8 >> 1) = 50 - 4 = 46.
VIEWPORT_WIDTH, SQUARE_SIZE = 800, 8
K = VIEWPORT_WIDTH * 0.5
RANGE = 0.015625 * SQUARE_SIZE * K - (SQUARE_SIZE >> 1)
HALF = 0.2


def vertex_alpha(distance: float) -> float:
    """a = trunc((1 - H) * clamp((D - d) / D, 0, 1) * 255 + 0.5) / 255 with H = 0 (the terrain has no haze term yet)."""
    return math.floor(min(max((RANGE - distance) / RANGE, 0.0), 1.0) * 255 + 0.5) / 255


def quad_alpha(x: float, h: float, z: float) -> float:
    """The alpha at the centre of a quad drawn as two triangles: the centre lies on the shared diagonal 0-2, so it is the mean of the
    two diagonal vertices' byte alphas. The quad centre is world (x, -h, z) and the camera is the origin."""
    corners = [(x - HALF, z - HALF), (x + HALF, z + HALF)]
    return sum(vertex_alpha(math.sqrt(cx * cx + h * h + cz * cz)) for cx, cz in corners) / 2


def blend(ground: float, detail: float, alpha: float) -> float:
    """2 * ground * lerp(0.5, detail, a), clamped to the framebuffer range, as a byte value."""
    return min(max(2 * ground * (0.5 + (detail - 0.5) * alpha), 0.0), 1.0) * 255


def terrain(name, pos, texture, enabled=True, local=None):
    case = {"name": name, "kind": "terrain", "pos": pos, "texture": texture, "enabled": enabled}
    if local:
        case["local"] = local
    return case


def fn(name, index, mode, **kwargs):
    return {"name": name, "kind": "fn", "mode": mode, "pos": [-6.6 + 1.2 * index, 8.0, 1.2], **kwargs}


EDGE_H = math.sqrt(RANGE * RANGE - 28.0 * 28.0)
TERRAIN_CASES = [
    terrain("near", [-6.0, 8.0, 0.0], "flat64"),
    terrain("half", [0.0, 23.0, 0.0], "flat64"),
    terrain("edge", [28.0, EDGE_H, 0.0], "flat64"),
    terrain("far", [-30.0, 70.0, 0.0], "flat64"),
    terrain("grey", [-3.0, 8.0, 0.0], "flat128"),
    terrain("no_texture", [3.0, 8.0, 0.0], "none"),
    terrain("disabled", [7.0, 8.0, 0.0], "flat64", enabled=False),
]
# A 512 x 512 texture of 64-texel blocks: u = x * 62 / 512, v = y * 62 / 512, so the centre of column block b (texel 32 + 64 b) is at
# x = (32 + 64 b) / 62 and the centre of row block r at y = (32 + 64 r) / 62. The mesh-local z is -y (the north axis).
def uv_case(name, column_block, row_block, slot, extra_x=0.0, extra_y=0.0):
    x = (32 + 64 * column_block) / 62 + extra_x
    y = (32 + 64 * row_block) / 62 + extra_y
    return terrain(name, [-6.0 + 2.0 * slot, 8.0, -1.2], "pattern", local=[x, -y]), column_block, row_block


UV_CASES = [
    uv_case("uv_b1_r3", 1, 3, 0),
    uv_case("uv_b3_r1", 3, 1, 1),
    uv_case("uv_b0_r0", 0, 0, 2),
    uv_case("uv_wrap_b1_r3", 1, 3, 3, extra_x=512 / 62, extra_y=1024 / 62),
]
FN_CASES = [
    fn("fn_range", 0, 0),
    fn("fn_alpha_d0", 1, 1, dist=0.0),
    fn("fn_alpha_half", 2, 1, dist=RANGE / 2),
    fn("fn_alpha_edge", 3, 1, dist=RANGE),
    fn("fn_alpha_beyond", 4, 1, dist=2 * RANGE),
    fn("fn_alpha_haze", 5, 1, dist=0.0, haze=0.5),
    fn("fn_blend_a1", 6, 2, ground=[0.4] * 3, detail=[0.25] * 3, alpha=1.0),
    fn("fn_blend_a0", 7, 2, ground=[0.4] * 3, detail=[0.25] * 3, alpha=0.0),
    fn("fn_blend_grey", 8, 2, ground=[0.4] * 3, detail=[0.5] * 3, alpha=0.7),
    fn("fn_blend_clamp", 9, 2, ground=[0.8] * 3, detail=[1.0] * 3, alpha=1.0),
    fn("fn_blend_half", 10, 2, ground=[0.4] * 3, detail=[0.25] * 3, alpha=0.5),
    # 100.6 of 255 before rounding: the byte is 101 (trunc(x + 0.5)), not 100.
    fn("fn_alpha_rounds", 11, 3, dist=RANGE * (1 - 100.6 / 255)),
]


def render() -> dict[str, tuple[int, int, int]]:
    cases = TERRAIN_CASES + [c for c, _, _ in UV_CASES] + FN_CASES
    text = run_script(SCRIPT, "source_terrain.gdshader", GLOBALS, "800x200", [json.dumps({"cases": cases})])
    out = {}
    for line in text.splitlines():
        if line.startswith("RESULT "):
            _, name, r, g, b = line.split()
            out[name] = (int(r), int(g), int(b))
    return out


@unittest.skipUnless(shutil.which("godot"), "godot executable not on PATH; the detail pass is not measured")
class TerrainDetailTests(unittest.TestCase):
    """Protects: the source terrain shader draws the original's detail pass over the near ground: final = 2 * ground *
    lerp(0.5, detail, a) with a per-vertex byte alpha that fades linearly from 1 at the camera to 0 at the distance D where one
    square covers 64 pixels; a mid-grey detail texel and a = 0 are neutral; the texture is 512 x 512 repeated every 512 / 62 world
    units (u = x * 62 / width, v = y * 62 / height); no bound texture, or details disabled, leaves the ground as it is.
    Truth: renderBlock 0x60f260 (0x6106d3-0x6108f1): texenv INTERPOLATE with the constant 0.5 (0x753838), glBlendFunc(DST_COLOR,
    SRC_COLOR) so the result is 2 * dst * src; a = trunc((1 - H) * clamp((D - d) / D, 0, 1) * 255 + 0.5) / 255 (0x754740, 0x753710);
    D = 0.015625 * squareSize * k - (squareSize >> 1) with k = viewport width * near / (right - left) (0x60f780-0x60f7e7); 62.0
    at 0x78e430. Hand-derived: viewport 800 wide, field of view 90 degrees (horizontal), so k = 400 and D = 50 - 4 = 46 for squareSize
    8; alpha 255, 128 (0.5 * 255 + 0.5 = 128), 0, 0 at d 0, 23, 46, 92; ground 148 / 255 with detail 64 / 255 and a = 1 gives
    2 * 148 / 255 * 64 / 255 * 255 = 74.3, at a = 0 it stays 148. Tolerance 2 covers the 8-bit target and the quad's spread of
    distances (included in the expected value).
    """
    @classmethod
    def setUpClass(cls):
        cls.pixels = render()

    def expect(self, name, expected, delta=2):
        self.assertIn(name, self.pixels, f"{name} not rendered")
        for got, want in zip(self.pixels[name], expected if isinstance(expected, tuple) else (expected,) * 3):
            self.assertAlmostEqual(got, want, delta=delta, msg=f"{name}: {self.pixels[name]} != {expected}")

    # The pure functions at the stated viewport.
    def test_range_is_46_for_square_size_8(self):
        self.expect("fn_range", 46 / 50 * 255, delta=1.5)  # D / 50 as a byte: 234.6, so D within 0.3

    def test_alpha_fades_from_one_at_the_camera_to_zero_at_range(self):
        self.expect("fn_alpha_d0", 255)
        self.expect("fn_alpha_half", 128)
        self.expect("fn_alpha_edge", 0)
        self.expect("fn_alpha_beyond", 0)

    def test_alpha_is_rounded_to_the_nearest_byte(self):
        self.expect("fn_alpha_rounds", 6 / 10 * 255)  # (101 - 95) / 10 as a byte: 153; a floor (100) would give 127.5

    def test_haze_scales_alpha(self):
        self.expect("fn_alpha_haze", 128)  # trunc(0.5 * 255 + 0.5)

    def test_blend_at_alpha_one_and_zero_and_mid_grey(self):
        self.expect("fn_blend_a1", 51)     # 2 * 0.4 * 0.25
        self.expect("fn_blend_a0", 102)    # 2 * 0.4 * 0.5
        self.expect("fn_blend_grey", 102)  # detail 0.5 is neutral at any alpha
        self.expect("fn_blend_clamp", 255)  # 2 * 0.8 * 1.0 = 1.6
        self.expect("fn_blend_half", 76.5)  # 2 * 0.4 * (0.5 + (0.25 - 0.5) * 0.5)

    # The real shader.
    def test_detail_darkens_near_ground_by_the_alpha(self):
        for name, (x, h, z) in (("near", (-6.0, 8.0, 0.0)), ("half", (0.0, 23.0, 0.0))):
            self.expect(name, blend(GROUND, 64 / 255, quad_alpha(x, h, z)))

    def test_no_detail_at_or_beyond_range(self):
        self.expect("edge", blend(GROUND, 64 / 255, quad_alpha(28.0, EDGE_H, 0.0)))
        self.expect("far", GROUND * 255)

    def test_mid_grey_detail_is_neutral(self):
        self.expect("grey", blend(GROUND, 128 / 255, quad_alpha(-3.0, 8.0, 0.0)))
        self.assertAlmostEqual(blend(GROUND, 128 / 255, 0.8), GROUND * 255, delta=1)  # the expected value itself is neutral

    def test_no_texture_or_disabled_leaves_the_ground(self):
        self.expect("no_texture", GROUND * 255)
        self.expect("disabled", GROUND * 255)

    def test_texture_repeats_every_512_over_62_units_u_from_x_v_from_y(self):
        for case, column_block, row_block in UV_CASES:
            x, h, z = case["pos"]
            alpha = quad_alpha(x, h, z)
            detail = ((30 + 25 * column_block) / 255, (30 + 25 * row_block) / 255, 128 / 255)
            self.assertIn(case["name"], self.pixels)
            for channel, got in enumerate(self.pixels[case["name"]]):
                self.assertAlmostEqual(got, blend(GROUND, detail[channel], alpha), delta=3, msg=f"{case['name']} channel {channel}")


if __name__ == "__main__":
    unittest.main()
