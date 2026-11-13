"""DTS collision status: empty Collision-* details are skipped, unreadable ones block."""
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


def detail(name, status):
    return {"name": name, "status": status}


@unittest.skipIf(assets is None, MISSING)
class TestCollisionAssetStatus(unittest.TestCase):
    def test_no_collision_detail_is_unsupported(self):
        self.assertEqual(assets._collision_asset_status([]), "unsupported")

    def test_empty_detail_is_skipped_beside_source_details(self):
        rows = [detail("Collision-1", "empty"), detail("Collision-2", "source"), detail("Collision-3", "source")]
        self.assertEqual(assets._collision_asset_status(rows), "source")

    def test_only_empty_details_make_an_empty_shape(self):
        rows = [detail("Collision-1", "empty"), detail("Collision-2", "empty")]
        self.assertEqual(assets._collision_asset_status(rows), "empty")

    def test_unreadable_detail_blocks_the_whole_shape(self):
        rows = [detail("Collision-1", "blocked"), detail("Collision-2", "source")]
        self.assertEqual(assets._collision_asset_status(rows), "blocked")


@unittest.skipIf(assets is None, MISSING)
@unittest.skipUnless(ARCHIVE is not None, "set OVU_ASSET_FIXTURES to the recovered archive root")
class TestSourceCollisionDetails(unittest.TestCase):
    def export(self, relative):
        with tempfile.TemporaryDirectory() as temporary:
            document = assets.export_dts(ARCHIVE / relative, "~/" + relative, Path(temporary), {})
            collision = document["collision"]
            if collision.get("shape_resource"):
                self.assertTrue((Path(temporary) / collision["shape_resource"]).is_file())
            return collision

    def test_caveentrance_keeps_its_three_non_empty_parts(self):
        collision = self.export("data/live_assets/shapes/static/nature/rocks/caveentrance.dts")
        self.assertEqual(collision["status"], "source")
        self.assertEqual(collision["skipped_empty_details"], ["Collision-1"])
        self.assertEqual(sorted({mesh["detail_name"] for mesh in collision["meshes"]}), ["Collision-2", "Collision-3", "Collision-4"])
        self.assertEqual(collision["triangle_count"], 90)

    def test_orchid_with_only_an_empty_part_has_no_collision(self):
        collision = self.export("data/live_assets/shapes/static/nature/plants/plant_orchid_red.dts")
        self.assertEqual(collision["status"], "empty")
        self.assertNotIn("shape_resource", collision)


if __name__ == "__main__":
    unittest.main()
