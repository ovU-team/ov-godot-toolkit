"""The terrain relight a world without a matching lighting cache gets (the original's relight at conversion time)."""
import shutil
import tempfile
import unittest
from pathlib import Path

from converters.lighting import terrain_relight as tr

MISSION = '''new SimGroup(MissionGroup) {
   new ClientEditSun(Sun) {
      azimuth = "%s";
      elevation = "%s";
      color = "1 1 1 1";
      ambient = "0.2 0.2 0.2 1";
   };
   new ClientEditTerrainBlock(Terrain) {
      terrainFile = "~/data/live_assets/engine/terrain/t_ter_1.ter";
      squareSize = "8";
%s   };
};
'''


def world(azimuth="0", elevation="45", extra="", ter=True):
    root = Path(tempfile.mkdtemp())
    (root / "data/live_assets/engine/terrain").mkdir(parents=True)
    if ter:  # flat ground: one version byte, 256 x 256 zero height words, a short tail
        (root / "data/live_assets/engine/terrain/t_ter_1.ter").write_bytes(b"\0" + bytes(131072) + bytes(8))
    (root / "server/datablocks").mkdir(parents=True)
    (root / "server/datablocks/light_objects.cs").write_text("// no light datablocks\n")  # read by the scene export; empty: no point lights
    mission = root / "m.mis"
    mission.write_text(MISSION % (azimuth, elevation, extra))
    return root, mission


class InputTests(unittest.TestCase):
    """Protects: the relight reads the mission's own sun, square size, terrain file and empty-square run list, and names a missing input.
    Truth: the mission text (hand-written above) and the run-list format of 0x6058b0: each word is start | count << 16 over the
    256 x 256 squares, so word 5 | 3 << 16 empties squares 5, 6, 7.
    """
    def test_reads_the_sun_square_size_and_runs(self):
        _, mission = world("30", "50", '      emptySquares = "%d %d";\n' % (5 | 3 << 16, 100 | 1 << 16))
        values = tr.read_mission_inputs(mission.read_text())
        self.assertEqual((values["azimuth"], values["elevation"], values["square_size"]), (30.0, 50.0, 8.0))
        self.assertEqual(values["color"], [1.0, 1.0, 1.0])
        self.assertEqual(sorted(i for i, v in enumerate(values["empty"]) if v), [5, 6, 7, 100])

    def test_a_mission_without_a_sun_is_unavailable_by_name(self):
        with self.assertRaisesRegex(tr.RelightUnavailable, "ClientEditSun"):
            tr.read_mission_inputs('new ClientEditTerrainBlock(T) {\n squareSize = "8";\n};')

    def test_a_missing_terrain_file_is_unavailable_by_name(self):
        root, mission = world(ter=False)
        with self.assertRaisesRegex(tr.RelightUnavailable, "t_ter_1.ter"):
            tr.relight_page(mission, root, binary=Path("/nonexistent"))


@unittest.skipUnless(shutil.which("c++"), "no C++ compiler on PATH: the relight program cannot be built")
class RelightTests(unittest.TestCase):
    """Protects: a world with no cache gets a full 512 x 512 page from the original's sun pass, packed 5 bits per channel.
    Truth: the pack of 0x657a00 / 0x657ab0 (truncate(v * 31 + 0.5)) and the lambert term of 0x657c80, hand-derived: flat ground
    under a sun at 45 degrees elevation (colour 1) with ambient 0.2 gives v = sin(45 deg) + 0.2 = 0.9071, so
    truncate(0.9071 * 31 + 0.5) = truncate(28.62) = 28 in every channel; a sun at 90 degrees gives v = 1.2 clamped to 1, so 31.
    """
    def page(self, elevation):
        root, mission = world(elevation=elevation)
        try:
            return tr.relight_page(mission, root)
        except tr.RelightUnavailable as error:
            if "dtslib" in str(error) or "ImportError" in str(error):
                self.skipTest("dtslib is not importable (the casters tools need it): " + str(error))
            raise

    def test_flat_ground_at_45_degrees(self):
        result = self.page("45")
        self.assertEqual(len(result.page), 512 * 512 * 3)
        self.assertEqual(set(result.page), {28})

    def test_overhead_sun_clamps_to_31(self):
        self.assertEqual(set(self.page("90").page), {31})


if __name__ == "__main__":
    unittest.main()