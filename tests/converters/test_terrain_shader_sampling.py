"""Sampling rules of the source terrain shader (UNB-049, UNB-058 sampling part).

Protects: distant ground stays smooth. Every terrain layer sampler must keep mip filtering (trilinear) and repeat,
never a nearest filter or a mipless linear filter, and must carry the anisotropic hint so the player's anisotropy
tier takes effect; the layer-weight maps must stay linearly filtered.
Truth: Godot's documented sampler hint semantics (filter_linear_mipmap_anisotropic = trilinear plus the viewport's
anisotropy level) and the 2015 client's OpenGL::textureTrilinear / OpenGL::textureAnisotropy presets
(ovU-client game_settings.gd QUALITY_PRESETS, from optionsDlg.cs and defaultPrefs.cs), not this shader's own text.
"""
import re
import unittest
from pathlib import Path

# The sampling lives in the include both shader files share; each file is checked as written, so a sampler added to one file alone is seen too.
SHADERS = [Path(__file__).resolve().parents[2] / "runtime" / "resources" / "shaders" / name for name in ("source_terrain.gdshader", "source_terrain_lightmap.gdshader", "source_terrain_unlit.gdshaderinc")]


def samplers(text):
    found = {}
    for match in re.finditer(r"uniform\s+sampler2D\w*\s+(\w+)\s*:\s*([^;]*);", text):
        found[match.group(1)] = [hint.strip() for hint in match.group(2).split(",")]
    return found


class TerrainShaderSamplingTest(unittest.TestCase):
    def setUp(self):
        self.samplers = {}
        for shader in SHADERS:  # both variants must sample alike
            for name, hints in samplers(shader.read_text()).items():
                self.samplers.setdefault(name, hints)
                self.assertEqual(self.samplers[name], hints, f"{name} differs between the variants")

    def test_every_layer_texture_is_trilinear_anisotropic_and_repeating(self):
        layers = {name: hints for name, hints in self.samplers.items() if name.startswith("layer_") or name == "layers"}
        self.assertGreaterEqual(len(layers), 1)
        for name, hints in layers.items():
            with self.subTest(name):
                self.assertIn("filter_linear_mipmap_anisotropic", hints)
                self.assertIn("repeat_enable", hints)
                self.assertNotIn("filter_nearest", hints)

    def test_weight_maps_are_linearly_filtered(self):
        for name in ("alpha_0123", "alpha_4567"):
            if name in self.samplers:
                with self.subTest(name):
                    self.assertIn("filter_linear", self.samplers[name])


if __name__ == "__main__":
    unittest.main()