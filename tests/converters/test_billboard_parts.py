"""Billboard meshes of DTS shapes are written as their own parts (mesh flags at mesh+4, bit 31 billboard, bit 29 about the up axis only)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.converters.env_compat import env_value  # noqa: E402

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


def obj_vertices(path):
    return [[float(c) for c in line.split()[1:4]] for line in path.read_text().splitlines() if line.startswith("v ")]


@unittest.skipIf(assets is None, MISSING)
class TestBillboardKind(unittest.TestCase):
    def test_flag_bits_pick_the_kind(self):
        """Protects: bit 31 alone is a full billboard, bits 31 and 29 a turn about the up axis, bit 29 alone nothing.
        Truth: the 2015 client's mesh flags at mesh+4 as re-derived from 0x61d920 / 0x61d9a0 (packet text) and the flag values
        read from help.dts (0x80000000) and candelabra_small.dts (0xa0000000)."""
        kind = lambda flags: assets._billboard_kind(SimpleNamespace(flags=flags))
        self.assertEqual(kind(0x80000000), "full")
        self.assertEqual(kind(0xA0000000), "z")
        self.assertIsNone(kind(0x20000000))
        self.assertIsNone(kind(0))


@unittest.skipIf(assets is None, MISSING)
@unittest.skipUnless(ARCHIVE is not None, "set OVU_ASSET_FIXTURES to the recovered archive root")
class TestBillboardParts(unittest.TestCase):
    def export(self, relative):
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary)
            document = assets.export_dts(ARCHIVE / SHAPES / relative, "~/" + SHAPES + relative, out, {})
            vertices = [obj_vertices(out / part["obj"]) for part in document["mesh"]["billboard_parts"]]
            return document, vertices

    def test_glow_card_is_a_full_billboard_part_about_its_node(self):
        """Protects: help.dts' glow_orange card (mesh flags 0x80000000) leaves the main mesh and becomes a "full" part whose vertices are
        relative to its node origin; the question mark mesh (flags 0) stays in the main mesh.
        Truth: dtslib read of help.dts: mesh 4 flags 0x80000000, node 1 at (0, 0, 0.362) Torque, four vertices
        (+-0.87, 0, +-0.849) Torque; mesh 0 (flags 0) has 156 vertices. Godot axes are (x, z, -y)."""
        document, vertices = self.export("dynamic/help.dts")
        parts = document["mesh"]["billboard_parts"]
        self.assertEqual([p["kind"] for p in parts], ["full"])
        self.assertEqual(document["mesh"]["vertex_count"], 156)
        self.assertEqual(len(vertices[0]), 4)
        for got, want in zip(parts[0]["position"], [0.0, 0.362, 0.0]):
            self.assertAlmostEqual(got, want, places=3)
        self.assertAlmostEqual(min(v[0] for v in vertices[0]), -0.87, places=3)
        self.assertAlmostEqual(max(v[1] for v in vertices[0]), 0.849, places=3)
        self.assertTrue(all(abs(v[2]) < 1e-6 for v in vertices[0]))

    def test_candelabra_flames_are_z_parts_and_the_rest_stays(self):
        """Protects: mesh flags 0xa0000000 give "z" parts, one per flame, and the unflagged candle meshes stay in the main mesh.
        Truth: dtslib read of candelabra_small.dts: objects 5, 6, 7 (meshes 18, 20, 22, 4 vertices each) carry 0xa0000000; objects 0, 2, 3, 4 carry 0;
        flame node 12 sits at (0.146, 0, 0.837) Torque."""
        document, vertices = self.export("dynamic/lights/candelabra_small.dts")
        parts = document["mesh"]["billboard_parts"]
        self.assertEqual([p["kind"] for p in parts], ["z", "z", "z"])
        self.assertEqual([len(v) for v in vertices], [4, 4, 4])
        self.assertEqual(document["mesh"]["vertex_count"], 214 + 12 * 3)
        self.assertTrue(any(abs(p["position"][0] - 0.146) < 1e-3 and abs(p["position"][1] - 0.837) < 1e-3 for p in parts))

    def test_shape_made_only_of_billboards_still_draws(self):
        """Protects: a shape whose every mesh is a billboard (foliage_shamrocks, sixteen 0xa0000000 cards) is not turned into an invisible
        collision-only shape and has no main mesh file.
        Truth: dtslib read of foliage_shamrocks.dts: objects 0..15 all carry mesh flags 0xa0000000."""
        document, vertices = self.export("dynamic/placed/house_plants/foliage_shamrocks.dts")
        self.assertFalse(document["collision_only"])
        self.assertEqual(document["mesh"]["obj"], "")
        self.assertEqual(len(vertices), 16)


if __name__ == "__main__":
    unittest.main()
