"""The package pipeline accepts every Onverse world, not two (UNB-204).

Protects: `packageable_world_names()` (read by `package_world` in world_packages, `WORLD_NAMES` in streaming and the catalog
builder) lists every real, test and stub mission under onverse/server/data and no template or file copy, and
`package_world` still refuses a name outside that list.
Truth: the mission file names under onverse/server/data in the ovNow corpus (hand-listed below, 26 worlds including
HubDay and HubNight) and the maintainer decision that all world files count; templates and copies do not.
"""
import tempfile
import unittest

from converters.packages import catalog, world_packages, streaming
from converters.worlds.world_poi_data import packageable_world_names

CORPUS_WORLDS = {
    "Ancient_Cultures", "Ancient_Megaplot", "Ancient_Moon", "Apartments_Deluxe", "Apartments_Free", "Candy_Coast",
    "Enchanted_Forest", "Enchanted_Megaplot", "Enchanted_Megaplots", "Godpath", "Guidehall", "Hub2012", "HubDay",
    "HubNight", "Icefall", "Japan_Housing", "Learning_Center", "RolePlay", "Shark_Tanks", "Splatball",
    "Tangerine_Coast", "TestArea", "VI_Estates", "Volcano_Island", "temple", "test_area",
}


class AllWorldsTests(unittest.TestCase):
    def test_names_are_the_corpus_worlds(self):
        self.assertEqual(set(packageable_world_names()), CORPUS_WORLDS)

    def test_every_consumer_uses_the_same_list(self):
        self.assertEqual(set(streaming.WORLD_NAMES), CORPUS_WORLDS)
        self.assertEqual(set(catalog.WORLD_NAMES), CORPUS_WORLDS)

    def test_unknown_world_still_refused(self):
        ir = {"diagnostics": [], "source": {"name": "new_mission_template.mis"}, "records": []}
        with tempfile.TemporaryDirectory() as out, self.assertRaises(ValueError) as caught:
            world_packages.package_world(ir, out)
        self.assertIn("unapproved world package name", str(caught.exception))
        with self.assertRaises(ValueError):
            streaming.compile_world("HubDayy", "/nonexistent", "/nonexistent")


if __name__ == "__main__":
    unittest.main()
