import os
import tempfile
import unittest
from pathlib import Path

from converters.packages.world_packages import decode_legacy_ter_heightmap
from converters.terrain.terrain_materials import _texture_path_for_material
from tests.converters.env_compat import env_value  # noqa: E402

FIXTURE_ROOT = Path(env_value("OVU_ASSET_FIXTURES")) if env_value("OVU_ASSET_FIXTURES") else None


@unittest.skipUnless(FIXTURE_ROOT is not None, "set OVU_ASSET_FIXTURES to the recovered onverse folder")
class TerrainTextureExtensionTests(unittest.TestCase):
    def test_extensionless_ter_material_resolves_to_its_jpg(self):
        """Protects: a terrain material named without an extension resolves like the client's
        texture loader does, so Enchanted_Megaplots converts instead of being rejected.
        Truth: tempNewBuilder_ter_10030.ter lists 'onverse/data/live_assets/textures/terrain/grid08_B'
        three times and the original data holds textures/terrain/grid08_B.jpg."""
        ter = FIXTURE_ROOT / "data/live_assets/engine/terrain/tempNewBuilder_ter_10030.ter"
        materials = decode_legacy_ter_heightmap(ter)["materials"]
        self.assertEqual(materials[0], "onverse/data/live_assets/textures/terrain/grid08_B")
        self.assertTrue((FIXTURE_ROOT / "data/live_assets/textures/terrain/grid08_B.jpg").is_file())
        with tempfile.TemporaryDirectory() as name:
            result = _texture_path_for_material(materials[0], FIXTURE_ROOT, Path(name), 0)
        self.assertTrue(result["exists"], result)
        self.assertTrue(result["resource_path"].endswith("grid08_B.jpg"))


if __name__ == "__main__":
    unittest.main()
