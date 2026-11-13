"""Collision-only statics (platform_collision.dts)."""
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
PROJECT_ROOT = Path(env_value("OVU_CONSUMER_PROJECT_ROOT")).resolve() if env_value("OVU_CONSUMER_PROJECT_ROOT") else None

MISSION = """//--- OBJECT WRITE BEGIN ---
new SimGroup(LocationGroup) {
   canSaveDynamicFields = "1";
   new ClientEditTSStatic() {
      canSaveDynamicFields = "1";
      position = "1 2 3";
      rotation = "1 0 0 0";
      scale = "1 1 1";
      shapeName = "~/data/live_assets/shapes/dynamic/platform_collision.dts";
   };
};
//--- OBJECT WRITE END ---
"""


@unittest.skipIf(assets is None, MISSING)
@unittest.skipUnless(ARCHIVE is not None, "set OVU_ASSET_FIXTURES to the recovered archive root")
class TestCollisionOnlyStatic(unittest.TestCase):
    def test_platform_collision_places_collision_without_a_mesh(self):
        """Protects: platform_collision.dts (only a Collision-1 detail, no visible mesh) is
        placed with its collision shape, no mesh node and no mesh.obj file.
        Truth: the DTS holds one detail 'detail2' with a null mesh and 'Collision-1' with a
        24-vertex mesh, so the original draws nothing and collides."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "data").symlink_to(ARCHIVE / "data")
            mission = root / "Hub2012.builder.mis"
            mission.write_text(MISSION, encoding="utf-8")
            result = assets.compile_world(mission, root / "out")
            record = json.loads(Path(result["records"]).read_text())["records"][-1]
            scene = Path(result["scene"]).read_text()
            written = sorted(p.name for p in (root / "out").rglob("mesh.*"))
            from converters.packages.streaming import _world_asset_meta
            meta = _world_asset_meta("Hub2012", json.loads(Path(result["records"]).read_text())["records"], json.loads(Path(result["manifest"]).read_text()))
        self.assertEqual(record["disposition"], "converted_candidate")
        self.assertTrue(record["renderable"]["collision_only"])
        self.assertEqual(record["collision_profile"], "source")
        self.assertNotIn('type="MeshInstance3D"', scene)
        # An empty mesh.obj would be packaged and fail Godot's import ("import remap lacks importer/type/path").
        self.assertEqual(written, [])
        self.assertEqual(record["renderable"]["mesh"]["obj"], "")
        self.assertTrue(next(iter(meta.values()))["resource"].endswith("collision.tres"))
        self.assertIn("sli008_placed_static_collision", scene)
        self.assertIn(f'metadata/object_id = "{record["object_id"]}"', scene)


if __name__ == "__main__":
    unittest.main()
