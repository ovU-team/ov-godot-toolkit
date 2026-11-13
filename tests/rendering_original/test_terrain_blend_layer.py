"""UNB-025 terrain blend debug layer, measured in a real Godot render of the source terrain shader."""
from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from harness import run_script

SCRIPT = Path(__file__).with_name("terrain_blend_layer.gd")


def render(shader: str) -> dict[str, tuple[int, int, int]]:
    globals_ = ["ovu_layer_off_terrain_blend", "ovu_layer_off_terrain_lightmap"]
    text = run_script(SCRIPT, shader, globals_, "200x200") + run_script(SCRIPT, shader, globals_, "200x200", ["plain"])
    out = {}
    for line in text.splitlines():
        if line.startswith(("BLEND ", "PLAIN ")):
            tag, r, g, b = line.split()
            out[tag] = (int(r), int(g), int(b))
    return out


@unittest.skipUnless(shutil.which("godot"), "godot executable not on PATH; the blend is not measured")
class SunlitTerrainBlendLayerTests(unittest.TestCase):
    """Protects: UNB-025 the terrain blend layer; the global bool false keeps the original blend, true shows the
    square's first layer as it is (set before the first draw: a flip after it was intermittently not seen, also on the unmodified shader).
    Truth: hand-derived from Blender::blend_c (UNB-058 text in the shader): layers of gray 200 and 250, corner value
    128 each: weight 128*128 = 16384, pmulhw gives 200*16384>>16 = 50 and 250*16384>>16 = 62, sum 112, doubled = 224;
    the one-layer path shows the texture as it is, 200. This is the sunlit shader that worlds without a ground page keep, so
    it is unchanged since before the lightmap: the harness root viewport shows a lit surface's linear light unencoded
    (measured), so the expected bytes are the exact sRGB decode of those values times 255 (147.4 and 190.0).
    Tolerance 3 covers 8-bit rounding.
    """
    @classmethod
    def setUpClass(cls):
        cls.pixels = render("source_terrain.gdshader")

    def test_blend_on_is_the_original_blend(self):
        self.assertIn("BLEND", self.pixels)
        for got in self.pixels["BLEND"]:
            self.assertAlmostEqual(got, 190, delta=3)

    def test_blend_off_is_the_first_layer_only(self):
        self.assertIn("PLAIN", self.pixels)
        for got in self.pixels["PLAIN"]:
            self.assertAlmostEqual(got, 147, delta=3)


@unittest.skipUnless(shutil.which("godot"), "godot executable not on PATH; the blend is not measured")
class LightmappedTerrainBlendLayerTests(unittest.TestCase):
    """Protects: UNB-025 the terrain blend layer; the global bool false keeps the original blend, true shows the
    square's first layer as it is (set before the first draw: a flip after it was intermittently not seen, also on the unmodified shader).
    Truth: hand-derived from Blender::blend_c (UNB-058 text in the shader): layers of gray 200 and 250, corner value
    128 each: weight 128*128 = 16384, pmulhw gives 200*16384>>16 = 50 and 250*16384>>16 = 62, sum 112, doubled = 224;
    the one-layer path shows the texture as it is, 200. Both then pass the neutral-lumel multiply (c = 15, 0x7bdf at
    0x60e31c): 4 * ((224 * 15) >> 6) = 208 and 4 * ((200 * 15) >> 6) = 184, and the ground has no lightmap page here, so
    the neutral factor 0.5 * 2.0 = 1.0 leaves them.
    The shader is unshaded now and the Compatibility renderer reports OUTPUT_IS_SRGB (measured: the interior test below
    reads written bytes back unchanged), so the stored gamma bytes 208 and 184 are what appears. Tolerance 3 covers
    8-bit rounding.
    """
    @classmethod
    def setUpClass(cls):
        cls.pixels = render("source_terrain_lightmap.gdshader")

    def test_blend_on_is_the_original_blend(self):
        self.assertIn("BLEND", self.pixels)
        for got in self.pixels["BLEND"]:
            self.assertAlmostEqual(got, 208, delta=3)

    def test_blend_off_is_the_first_layer_only(self):
        self.assertIn("PLAIN", self.pixels)
        for got in self.pixels["PLAIN"]:
            self.assertAlmostEqual(got, 184, delta=3)


if __name__ == "__main__":
    unittest.main()
