"""IFL frame-list materials: parsing, timing and conversion of the shapes that use them."""
import os
import re
import struct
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
SHAPES = "data/live_assets/shapes/"


@unittest.skipIf(assets is None, MISSING)
class TestIflTiming(unittest.TestCase):
    def test_dwell_defaults_and_cumulative_times(self):
        """Protects: IFL rows take dwell 1 when absent or zero, skip blank lines, drop the
        extension, and end at cumulative dwell times 1/30 s.
        Truth: TSShape::readIflMaterials 0x6277e0 as read from the 2015 client, and the double
        at 0x78ea70 (bytes 000000201111a13f)."""
        self.assertEqual(struct.unpack("<d", bytes.fromhex("000000201111a13f"))[0], assets.IFL_SECONDS_PER_DWELL)
        rows = assets.parse_ifl("a.png 2\n\n  b\nc 0\n\td 3\n")
        self.assertEqual([(r["name"], r["dwell"]) for r in rows], [("a", 2), ("b", 1), ("c", 1), ("d", 3)])
        # Tabs become spaces before the leading blanks are skipped, so "\td 3" is row d with dwell 3.
        self.assertAlmostEqual(rows[1]["end_seconds"], 3 / 30, places=6)

    def test_frame_selection_at_boundaries(self):
        """Protects: animateIfls picks the first row whose end time is not before the sequence
        time and wraps past the total.
        Truth: TSShapeInstance::animateIfls 0x615330; rows 2,3,5 dwell end at 2/30, 5/30, 10/30 s."""
        rows = assets.parse_ifl("a 2\nb 3\nc 5\n")
        at = lambda t: assets.ifl_frame_at(rows, t)
        self.assertEqual([at(0.0), at(2 / 30), at(2 / 30 + 0.001), at(5 / 30), at(10 / 30)], [0, 0, 1, 1, 2])
        self.assertEqual(at(10 / 30 + 1 / 30 * 0.5), 0)  # wraps to 1.5/30 s


@unittest.skipIf(assets is None, MISSING)
@unittest.skipUnless(ARCHIVE is not None, "set OVU_ASSET_FIXTURES to the recovered archive root")
class TestIflShapes(unittest.TestCase):
    def export(self, relative):
        index = assets._discover_textures(ARCHIVE)
        with tempfile.TemporaryDirectory() as temporary:
            return assets.export_dts(ARCHIVE / SHAPES / relative, "~/" + SHAPES + relative, Path(temporary), index)

    def test_glass_lights_frame_lists_match_their_ifl_files(self):
        """Protects: glass_lights.dts (dance floor) is no longer blocked and each IFL material
        carries every row of its .ifl as a timeline.
        Truth: the row counts and dwell totals of tile_*_light.ifl in the original shapes folder."""
        document = self.export("static/manmade/world_objects/dancefloor_lit/glass_lights.dts")
        self.assertEqual(document["conversion_blockers"], [])
        ifl_dir = ARCHIVE / SHAPES / "static/manmade/world_objects/dancefloor_lit"
        by_slot = {m["material_slot"]: m["ifl_animation"] for m in document["materials"] if m["ifl_animation"]}
        self.assertEqual(sorted(by_slot), [0, 1, 2, 3])
        for slot, color in enumerate(["pink", "green", "blue", "orange"]):
            lines = [l.split() for l in (ifl_dir / f"tile_{color}_light.ifl").read_text(errors="replace").splitlines() if l.strip()]
            dwell = [int(l[1]) if len(l) > 1 and int(l[1]) else 1 for l in lines]
            frames = by_slot[slot]["frames"]
            self.assertEqual(len(frames), len(lines))
            self.assertEqual(sum(f["dwell"] for f in frames), sum(dwell))
            self.assertTrue(all(f["export_path"] for f in frames))

    def test_waterfall_is_converted_with_ten_frames_over_one_second(self):
        """Protects: waterfall.dts (16 HubDay placements) is no longer blocked, with its ten
        3-tick frames timed over the 1.0 s of its cyclic 'root' sequence.
        Truth: waterfall0001.ifl (rows waterfall0001..10, dwell 3) and the DTS sequence duration 1.0."""
        document = self.export("static/nature/water/waterfall.dts")
        self.assertEqual(document["conversion_blockers"], [])
        animation = next(m["ifl_animation"] for m in document["materials"] if m["ifl_animation"])
        self.assertEqual(len(animation["frames"]), 10)
        self.assertAlmostEqual(animation["total_seconds"], 1.0, places=5)
        self.assertEqual(animation["sequences"], [{"name": "root", "duration_seconds": 1.0, "cyclic": True}])

    def test_missing_frame_texture_keeps_the_shape_blocked(self):
        """Protects: a material whose texture truly does not exist stays blocked rather than
        silently untextured. Truth: no ad_001 bitmap exists anywhere in the original data."""
        self.assertFalse(list((ARCHIVE / "data").rglob("ad_001.*")) and [p for p in (ARCHIVE / "data").rglob("ad_001.*") if p.suffix.lower() in (".png", ".jpg")])
        document = self.export("static/manmade/signs/ad_001.dts")
        self.assertIn("material_texture_unresolved", [b["code"] for b in document["conversion_blockers"]])


if __name__ == "__main__":
    unittest.main()
