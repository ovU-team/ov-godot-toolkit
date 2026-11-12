import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = os.environ.get("ONVERSE_SOURCE_ROOT")


class CoordinateRoundtripTests(unittest.TestCase):
    @unittest.skipUnless(SOURCE_ROOT, "select the read-only archive with ONVERSE_SOURCE_ROOT")
    def test_source_poi_accounting_and_basis(self):
        result = subprocess.run([sys.executable, "converters/terrain/coordinate_roundtrip_probe.py", "--source-root", SOURCE_ROOT], cwd=ROOT, capture_output=True, text=True, check=True)
        report = json.loads(result.stdout)
        self.assertEqual(set(report["worlds"]), {"Hub2012", "Volcano_Island"})
        self.assertEqual(report["worlds"]["Hub2012"]["poi_count"], 75)
        self.assertEqual(report["worlds"]["Volcano_Island"]["poi_count"], 11)
        for world in report["worlds"].values():
            self.assertIn(len(world["terrain"]["materials"]), (11, 12))
            self.assertTrue(all(len(p["source_position"]) == 3 for p in world["pois"]))

    @unittest.skipUnless(SOURCE_ROOT, "select the read-only archive with ONVERSE_SOURCE_ROOT")
    def test_centered_origin_is_diagnostic_not_silently_promoted(self):
        result = subprocess.run([sys.executable, "converters/terrain/coordinate_roundtrip_probe.py", "--source-root", SOURCE_ROOT], cwd=ROOT, capture_output=True, text=True, check=True)
        report = json.loads(result.stdout)
        for world in report["worlds"].values():
            spawn = next(p for p in world["pois"] if p["name"] == "spawn_main")
            candidates = {tuple(c["origin_source_xy"]): c for c in spawn["candidates"]}
            self.assertIn((0.0, 0.0), candidates)
            self.assertIn((-1024.0, -1024.0), candidates)
            self.assertNotEqual(candidates[(0.0, 0.0)]["terrain_height"], candidates[(-1024.0, -1024.0)]["terrain_height"])


if __name__ == "__main__":
    unittest.main()
