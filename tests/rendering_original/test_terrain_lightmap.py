"""UNB-057, UNB-207 terrain: the ground lightmap, measured in a real Godot render of the source terrain shader."""
from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from harness import run_script

SCRIPT = Path(__file__).with_name("terrain_lightmap.gd")
GLOBALS = ["ovu_layer_off_terrain_blend", "ovu_layer_off_terrain_lightmap"]
# Ground layer 160 blended against the neutral lumel 15: 4 * ((160 * 15) >> 6) = 4 * 37 = 148.
BLENDED = 148


def render() -> dict[tuple[str, str], tuple[int, int, int]]:
    out = {}
    text = run_script(SCRIPT, "source_terrain_lightmap.gdshader", GLOBALS, "800x200") + run_script(
        SCRIPT, "source_terrain_lightmap.gdshader", GLOBALS, "800x200", ["layer_off"])
    for line in text.splitlines():
        if line.startswith("RESULT "):
            _, state, name, r, g, b = line.split()
            out[(state, name)] = (int(r), int(g), int(b))
    return out


@unittest.skipUnless(shutil.which("godot"), "godot executable not on PATH; the ground lightmap is not measured")
class TerrainLightmapTests(unittest.TestCase):
    """Protects: the terrain shader samples the block's lightmap with world-space texgen (two texels per square, x to the
    page column, y to the page row, repeating every 256 squares), multiplies it by 2 on the blended ground, shows the
    neutral factor only while no page is bound (the original has no pageless ground), and honours the debug layer.
    Truth: TerrainRender::renderBlock 0x60f260 (unit 1, MODULATE, RGB scale 2.0 at 0x753778); texgen S = x / (256 * squareSize),
    T = y / (256 * squareSize) gives texel x = floor(square_x * 2), y = floor(square_y * 2): square (3.25, 5.75) is texel (6, 11),
    (5.75, 3.25) is (11, 6), (200.75, 10.25) is (401, 20); 259.25 wraps to 3.25 and 261.75 to 5.75. The ground is layer 160 times the
    neutral lumel: 4 * ((160 * 15) >> 6) = 148. A texel with 5-bit value c lights it 2 * c / 31 * 148: c 24 -> 229.4, c 8 -> 76.4,
    c 31 -> 295.7, clamped to 255, background c 16 -> 152.8. The Compatibility renderer shows the written byte as it is
    (OUTPUT_IS_SRGB, measured by the interior test). Tolerance 2 covers the 8-bit page and rounding.
    """
    @classmethod
    def setUpClass(cls):
        cls.pixels = render()

    def close(self, state, name, expected):
        self.assertIn((state, name), self.pixels, f"{name} not rendered")
        for got in self.pixels[(state, name)]:
            self.assertAlmostEqual(got, expected, delta=2, msg=f"{state} {name}: {self.pixels[(state, name)]} != {expected}")

    def test_texgen_x_to_column_y_to_row(self):
        self.close("ON", "x_then_y", 229)       # texel (6, 11), c 24
        self.close("ON", "swapped_xy", 76)      # texel (11, 6), c 8
        self.close("ON", "far_corner", 255)     # texel (401, 20), c 31, clamped

    def test_page_repeats_every_block(self):
        self.close("ON", "repeats_each_block", 229)

    def test_unmarked_texels_are_the_background(self):
        self.close("ON", "background", 153)    # c 16

    def test_x2_modulate_of_the_blended_ground(self):
        # c 24 is neither neutral nor clamped: 2 * 24 / 31 * 148 = 229.
        self.close("ON", "x_then_y", round(2 * 24 / 31 * BLENDED))

    def test_unbound_page_is_neutral_not_black(self):
        self.close("ON", "no_page", BLENDED)

    def test_debug_layer_off_shows_neutral(self):
        for name in ("x_then_y", "swapped_xy", "far_corner", "background"):
            self.close("LAYER_OFF", name, BLENDED)


if __name__ == "__main__":
    unittest.main()