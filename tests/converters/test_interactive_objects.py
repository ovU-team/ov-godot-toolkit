"""ClientEditInteractiveObject placement: the shape comes from its datablock."""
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

# DB_5420 is a Volcano_Island lamp whose datablock names parklamp.dts;
# DB_NOT_DEFINED appears in no datablock file.
MISSION = """//--- OBJECT WRITE BEGIN ---
new SimGroup(LocationGroup) {
   canSaveDynamicFields = "1";
   new ClientEditInteractiveObject() {
      canSaveDynamicFields = "1";
      position = "-43.928406 -117.2279 1035";
      rotation = "1 0 0 0";
      scale = "1 1 1";
      dataBlock = "DB_5420";
   };
   new ClientEditInteractiveObject() {
      canSaveDynamicFields = "1";
      position = "1 2 3";
      rotation = "1 0 0 0";
      scale = "1 1 1";
      dataBlock = "DB_NOT_DEFINED";
   };
};
//--- OBJECT WRITE END ---
"""


@unittest.skipIf(assets is None, MISSING)
@unittest.skipUnless(ARCHIVE is not None, "set OVU_ASSET_FIXTURES to the recovered archive root")
class TestInteractiveObjectShapes(unittest.TestCase):
    def compile(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        (root / "data").symlink_to(ARCHIVE / "data")
        (root / "server/datablocks").mkdir(parents=True)
        shutil.copyfile(ARCHIVE / "server/datablocks/interactiveObjects.builder.cs",
                        root / "server/datablocks/interactiveObjects.builder.cs")
        # The texture walk does not follow symlinks, so point it at the real archive.
        discover = assets._discover_textures
        assets._discover_textures = lambda _root: discover(ARCHIVE)
        self.addCleanup(setattr, assets, "_discover_textures", discover)
        mission = root / "Volcano_Island.builder.mis"
        mission.write_text(MISSION, encoding="utf-8")
        result = assets.compile_world(mission, root / "out")
        return json.loads(Path(result["records"]).read_text()), json.loads(Path(result["manifest"]).read_text()), Path(result["scene"])

    def test_interactive_object_is_placed_with_the_datablock_shape(self):
        """Protects: a ClientEditInteractiveObject renders the shapeFile of the datablock
        its dataBlock names (the mission itself carries no shape).
        Truth: DB_5420 in the original interactiveObjects.builder.cs, shapeFile parklamp.dts;
        the group and datablock metadata are the contract the runtime reads (UNB-067).
        Packaging counts placed assets by asset_id, so the datablock's shape must be named there."""
        doc, manifest, scene = self.compile()
        placed = next(r for r in doc["records"] if r["properties"].get("dataBlock") == "DB_5420")
        self.assertEqual(placed["disposition"], "converted_candidate")
        self.assertIn("renderable", placed)
        self.assertEqual(manifest["actually_placed_geometry_count"], 1)
        self.assertEqual(placed["asset_id"], "~/data/live_assets/shapes/static/manmade/lights/parklamp.dts")
        from converters.packages.streaming import _world_asset_meta
        meta = _world_asset_meta("Volcano_Island", doc["records"], manifest)  # raises when the placed-asset count disagrees
        self.assertEqual(list(meta), [placed["asset_id"]])
        text = scene.read_text()
        node = next(b for b in text.split("\n\n") if f'metadata/object_id = "{placed["object_id"]}"' in b and "[node" in b and "MeshInstance3D" in b)
        self.assertIn('groups=["sli008_placed_interactive"]', node)
        self.assertIn('metadata/datablock = "DB_5420"', node)

    def test_unresolved_datablock_stays_an_unsupported_record(self):
        """Protects: an interactive object whose datablock is unknown is kept inert and listed.
        Truth: DB_NOT_DEFINED appears in no original datablock file."""
        doc, _, _ = self.compile()
        lost = next(r for r in doc["records"] if r["properties"].get("dataBlock") == "DB_NOT_DEFINED")
        self.assertEqual(lost["disposition"], "unsupported")
        self.assertIn("interactive_shape_unresolved", [d["code"] for d in lost["diagnostics"]])


if __name__ == "__main__":
    unittest.main()
