"""UNB-025 terrain blend debug layer, measured in a real Godot render of the source terrain shader."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHADER = ROOT / "runtime/resources/shaders/source_terrain.gdshader"
SCRIPT = Path(__file__).with_name("terrain_blend_layer.gd")
GLOBALS = '[shader_globals]\novu_layer_off_terrain_blend={\n"type": "bool",\n"value": false\n}\n'


def render() -> dict[str, tuple[int, int, int]]:
    with tempfile.TemporaryDirectory() as project:
        (Path(project) / "project.godot").write_text('config_version=5\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n' + GLOBALS)
        run = subprocess.run(["godot", "--path", project, "--rendering-method", "gl_compatibility", "--resolution", "200x200",
                              "--script", str(SCRIPT), "--", str(SHADER)], capture_output=True, text=True, timeout=120)
    out = {}
    for line in run.stdout.splitlines():
        if line.startswith(("BLEND ", "PLAIN ")):
            tag, r, g, b = line.split()
            out[tag] = (int(r), int(g), int(b))
    return out


@unittest.skipUnless(shutil.which("godot"), "godot executable not on PATH; the blend is not measured")
class TerrainBlendLayerTests(unittest.TestCase):
    """Protects: UNB-025 the terrain blend layer; the global bool false keeps the original blend, true shows the
    square's first layer as it is, set at runtime without reloading.
    Truth: hand-derived from Blender::blend_c (UNB-058 text in the shader): layers of gray 200 and 250, corner value
    128 each: weight 128*128 = 16384, pmulhw gives 200*16384>>16 = 50 and 250*16384>>16 = 62, sum 112, doubled = 224;
    the one-layer path shows the texture as it is, 200. The harness root viewport shows linear light unencoded
    (measured: it does not encode sRGB), so the expected bytes are the exact sRGB decode of those values times 255
    (147.4 and 190.0). Tolerance 3 covers 8-bit rounding.
    """
    @classmethod
    def setUpClass(cls):
        cls.pixels = render()

    def test_blend_on_is_the_original_blend(self):
        self.assertIn("BLEND", self.pixels)
        for got in self.pixels["BLEND"]:
            self.assertAlmostEqual(got, 190, delta=3)

    def test_blend_off_is_the_first_layer_only(self):
        self.assertIn("PLAIN", self.pixels)
        for got in self.pixels["PLAIN"]:
            self.assertAlmostEqual(got, 147, delta=3)


if __name__ == "__main__":
    unittest.main()
