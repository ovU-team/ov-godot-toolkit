"""Water blocks whose surfaceOpacity is outside 0..1."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from tests.converters.env_compat import env_value  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:
    from converters.packages import static_assets as assets
except ImportError as missing:  # dtslib is fetched separately (converters/fetch_dtslib.py)
    assets = None
    MISSING = str(missing)
else:
    MISSING = ""

FIXTURE_ROOT = Path(env_value("OVU_ASSET_FIXTURES")) if env_value("OVU_ASSET_FIXTURES") else None
ARCHIVE = None
if FIXTURE_ROOT is not None:
    ARCHIVE = FIXTURE_ROOT / "onverse" if (FIXTURE_ROOT / "onverse/data").is_dir() else FIXTURE_ROOT
PROJECT_ROOT = Path(env_value("OVU_CONSUMER_PROJECT_ROOT")).resolve() if env_value("OVU_CONSUMER_PROJECT_ROOT") else None

@unittest.skipIf(assets is None, MISSING)
@unittest.skipUnless(ARCHIVE is not None and PROJECT_ROOT is not None, "set OVU_ASSET_FIXTURES and OVU_CONSUMER_PROJECT_ROOT")
class TestWaterOpacity(unittest.TestCase):
    def test_opacity_two_is_clamped_and_reported(self):
        """Protects: Ancient_Cultures' water block with surfaceOpacity = "2" converts with
        opacity 1 and a warning instead of failing the block.
        Truth: line 21054 of Ancient_Cultures.builder.mis holds surfaceOpacity = "2"."""
        from converters.terrain.terrain_materials import parse_world_records
        from converters.terrain.liquids import convert_water_block
        source = ARCHIVE / "server/data/Ancient_Cultures.builder.mis"
        record = next(r for r in parse_world_records(source)["records"]
                      if r["class"] == "ClientEditWaterBlock" and r["properties"].get("surfaceOpacity") == 2)
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            (project / "scripts/source_liquids").mkdir(parents=True)
            (project / "project.godot").write_text('[application]\nconfig/name="opacity"\n', encoding="utf-8")
            shutil.copyfile(PROJECT_ROOT / "scripts/source_liquids/water_block.gdshader", project / "scripts/source_liquids/water_block.gdshader")
            result = convert_water_block(record, ARCHIVE, project / "generated/world", project)
            material = next((project / "generated/world").rglob("material-*.tres")).read_text()
        self.assertIn("shader_parameter/surface_opacity = 1\n", material)
        clamped = [d for d in result["diagnostics"] if d["code"] == "surface_opacity_clamped"]
        self.assertEqual([d["source_value"] for d in clamped], [2.0])


if __name__ == "__main__":
    unittest.main()
