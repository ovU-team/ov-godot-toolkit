"""UNB-057 material combine of the interior lightmap shader, measured in a real Godot render."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHADER = ROOT / "runtime/resources/shaders/original_interior_lightmap.gdshader"
SCRIPT = Path(__file__).with_name("interior_lightmap_combine.gd")


GLOBALS = '[shader_globals]\novu_layer_off_interior_lightmap={\n"type": "bool",\n"value": false\n}\n'


def render() -> dict[str, tuple[int, int, int]]:
    with tempfile.TemporaryDirectory() as project:
        (Path(project) / "project.godot").write_text('config_version=5\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n' + GLOBALS)
        run = subprocess.run(["godot", "--path", project, "--rendering-method", "gl_compatibility", "--resolution", "800x200",
                              "--script", str(SCRIPT), "--", str(SHADER)], capture_output=True, text=True, timeout=120)
    out = {}
    for line in run.stdout.splitlines():
        if line.startswith(("RESULT ", "OFF ")):
            tag, name, r, g, b = line.split()
            out[name if tag == "RESULT" else "off_" + name] = (int(r), int(g), int(b))
    return out


@unittest.skipUnless(shutil.which("godot"), "godot executable not on PATH; the combine is not measured")
class CombineTests(unittest.TestCase):
    """Protects: clamp(2 * lightmap * material) on raw 8-bit values, UV2 for the lightmap and UV for the material.
    Truth: 2015 unit 0 GL_REPLACE lightmap, unit 1 GL_MODULATE with RGB scale 2.0 (0x5a1a50, 0x645830, constant
    0x753778); expected bytes are hand-derived from lightmap texels (64,64,64) and (200,100,60) and material texels
    128 and 200: 2*64*128/255 = 64.25; 2*(200,100,60)*200/255 = (313->255, 156.9, 94.1); 2*(200,100,60)*128/255 =
    (200.8, 100.4, 60.2); 2*64*200/255 = 100.4. Tolerance 2 covers 8-bit rounding. Values below ~40 are avoided on purpose: Godot's
    Compatibility renderer itself outputs a constant ALBEDO of 20/255 as 16 (measured), an engine black-level
    difference outside this shader.
    """
    @classmethod
    def setUpClass(cls):
        cls.pixels = render()

    def close(self, name, expected):
        self.assertIn(name, self.pixels)
        for got, want in zip(self.pixels[name], expected, strict=True):
            self.assertAlmostEqual(got, want, delta=2, msg=f"{name}: {self.pixels[name]} != {expected}")

    def test_scale_two_modulate(self):
        self.close("half_light_mid_texture", (64, 64, 64))

    def test_clamp(self):
        self.close("clamped_high", (255, 157, 94))

    def test_lightmap_comes_from_uv2(self):
        self.close("uv2_selects_lightmap_not_uv", (201, 100, 60))

    def test_material_comes_from_uv(self):
        self.close("uv_selects_texture_not_uv2", (100, 100, 100))


    def test_layer_off_shows_plain_material_texture_unlit(self):
        """Protects: UNB-025 the interior lightmap debug layer; the global bool off swaps the lightmap for the plain
        material texture, with no reload and no change while it is false.
        Truth: hand-derived: material texels 128 and 200 shown as they are (UV picks the texel), whatever the
        lightmap texel (64 or 200,100,60) is. Tolerance 2 covers 8-bit rounding."""
        self.close("off_half_light_mid_texture", (128, 128, 128))
        self.close("off_clamped_high", (200, 200, 200))
        self.close("off_uv2_selects_lightmap_not_uv", (128, 128, 128))
        self.close("off_uv_selects_texture_not_uv2", (200, 200, 200))


if __name__ == "__main__":
    unittest.main()
