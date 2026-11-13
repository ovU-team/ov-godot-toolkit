"""Stock Torque TSStatic and InteriorInstance objects, and shapes under ~/data/KrakroX."""
import json
import os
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

# Both objects are copied in shape from Icefall.builder.mis (stock classes, no ClientEdit prefix).
MISSION = """//--- OBJECT WRITE BEGIN ---
new SimGroup(LocationGroup) {
   canSaveDynamicFields = "1";
   new TSStatic() {
      canSaveDynamicFields = "1";
      position = "-0.46568513 -0.38910913 1144.1561";
      rotation = "0.005003382 0.99998748 1.0218621e-06 180";
      scale = "0.43567044 0.33980164 1";
      shapeName = "~/data/KrakroX/marble_transparent.dts";
   };
   new InteriorInstance() {
      canSaveDynamicFields = "1";
      position = "-0.90009558 -0.77821767 1109.8562";
      rotation = "0 0 1 0.57334733";
      scale = "0.43434662 0.33650434 1";
      interiorFile = "~/data/KrakroX/base.dif";
   };
};
//--- OBJECT WRITE END ---
"""


@unittest.skipIf(assets is None, MISSING)
@unittest.skipUnless(ARCHIVE is not None, "set OVU_ASSET_FIXTURES to the recovered archive root")
class TestStockClasses(unittest.TestCase):
    def test_stock_static_and_interior_under_krakrox_convert(self):
        """Protects: Icefall's plain TSStatic and InteriorInstance objects, whose files are
        under ~/data/KrakroX, are placed instead of left unsupported or reported missing.
        Truth: marble_transparent.dts and base.dif exist in the original data/KrakroX folder
        and Icefall.builder.mis names them with these classes."""
        self.assertTrue((ARCHIVE / "data/KrakroX/marble_transparent.dts").is_file())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "data").symlink_to(ARCHIVE / "data")
            discover = assets._discover_textures
            assets._discover_textures = lambda _root: discover(ARCHIVE)
            self.addCleanup(setattr, assets, "_discover_textures", discover)
            mission = root / "Icefall.builder.mis"
            mission.write_text(MISSION, encoding="utf-8")
            result = assets.compile_world(mission, root / "out")
            records = {r["class"]: r for r in json.loads(Path(result["records"]).read_text())["records"]}
        self.assertEqual(records["TSStatic"]["disposition"], "converted_candidate")
        self.assertEqual(records["InteriorInstance"]["disposition"], "converted_candidate")
        self.assertEqual(result["actually_placed_geometry_count"], 1)
        self.assertEqual(result["actually_placed_interior_count"], 1)

    def test_paths_outside_the_data_roots_are_refused(self):
        """Protects: only ~/data/live_assets and ~/data/KrakroX resolve; escapes do not.
        Truth: the two data folders in the original mod root."""
        self.assertIsNotNone(assets.safe_asset("~/data/KrakroX/banner.dts", ARCHIVE))
        self.assertIsNone(assets.safe_asset("~/data/KrakroX/../live_assets/black.jpg", ARCHIVE))
        self.assertIsNone(assets.safe_asset("~/data/other/banner.dts", ARCHIVE))


if __name__ == "__main__":
    unittest.main()
