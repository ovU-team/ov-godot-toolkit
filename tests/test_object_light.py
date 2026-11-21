"""Per-object light of a placed shape (converters/lighting/object_light.py).

The page fixtures below hold the original's own saved texels (HubDay's lighting cache, terrain chunk, 5-bit channels in the cache's B, G, R byte
order) at the positions the sample ray reads; the expected values were worked out by hand from those texels (see each test), not by the converter.
"""
import math
import os
import unittest

from converters.lighting import object_light as ol

SQUARE = 8.0  # HubDay squareSize; texel = 4 m, block corner -1024


def page_with(texels: dict[tuple[int, int], tuple[int, int, int]]) -> bytes:
    page = bytearray(512 * 512 * 3)
    for (ix, iy), bgr in texels.items():
        o = ((ix & 511) + (iy & 511) * 512) * 3
        page[o:o + 3] = bytes(bgr)
    return bytes(page)


def field(texels) -> ol.TerrainField:
    return ol.TerrainField([0] * 65536, None, SQUARE, page_with(texels))


class TerrainSampleTest(unittest.TestCase):
    def test_three_hubday_placements_read_the_saved_page_bilinearly(self):
        """Protects: the terrain sample is a bilinear read of the four texels floor(p / 4 m) and +1, texel i holding the value at i, red first.
        Truth: 0x5eff40 (index = floor((hit - block position) / (squareSize / 2)) & 0x1ff, 1/31 per channel, 0x665040 swaps B and R) applied by hand
        to the saved HubDay page: placement at (-72.2211, -72.5224): fx = 237.944725, fy = 237.8694, texels (237,237) B,G,R 10,12,14; (238,237) 10,13,15;
        (237,238) 10,13,15; (238,238) 11,14,16; red = 14,15,15,16 / 31 -> 0.4516,0.4839,0.4839,0.5161; row0 = 0.4516 + 0.0323 * 0.944725 = 0.48212, row1 =
        0.4839 + 0.0323 * 0.944725 = 0.51446... then by 0.8694. Hand results: (0.510133, 0.445617, 0.349076).
        """
        f = field({(237, 237): (10, 12, 14), (238, 237): (10, 13, 15), (237, 238): (10, 13, 15), (238, 238): (11, 14, 16)})
        got = f.lightmap(-72.2211, -72.5224)
        for a, b in zip(got, (0.5101330645, 0.4456169355, 0.3490756102)):
            self.assertAlmostEqual(a, b, places=6)
        flat = field({(281, 162): (6, 5, 5), (282, 162): (6, 5, 5), (281, 163): (6, 5, 5), (282, 163): (6, 5, 5)})
        for a, b in zip(flat.lightmap(102.0522, -375.0979), (5 / 31, 5 / 31, 6 / 31)):
            self.assertAlmostEqual(a, b, places=6)  # B,G,R = 6,5,5 -> red 5/31, green 5/31, blue 6/31
        # y below the block corner: the page tiles (index & 0x1ff). (-84.8638, -2087.2747): fx 234.78405, fy -265.818675 -> row index -266 & 511 = 246
        wrap = field({(234, 246): (12, 17, 20), (235, 246): (6, 5, 5), (234, 247): (6, 5, 5), (235, 247): (6, 5, 5)})
        for a, b in zip(wrap.lightmap(-84.8638, -2087.2747), (0.2468352579, 0.2297262708, 0.2277663612)):
            self.assertAlmostEqual(a, b, places=6)

    def test_ray_ends_100_units_below_the_box_centre(self):
        """Protects: the sample ray is 100 units long, from the box centre down. Truth: double 100.0 at 0x756418 (ray end z - 100 in 0x5eff40);
        a flat terrain at 500: centre 599.9 hits, 600.1 misses."""
        f = ol.TerrainField([16000] * 65536, None, SQUARE, page_with({}))
        self.assertEqual(f.ray_down(0.0, 0.0, 599.9), 500.0)
        self.assertIsNone(f.ray_down(0.0, 0.0, 600.1))
        self.assertIsNone(f.ray_down(0.0, 0.0, 499.9))


class FloorTest(unittest.TestCase):
    def test_raise_then_floor(self):
        """Protects: dimmest non-zero channel below 0.35 scales all channels to reach 0.35, clamped to 1, then every channel is at least 0.35.
        Truth: 0x6474f0 with 0x7562fc/0x76d288 = 0.35, by hand: (0.16129, 0.16129, 0.193548): f = 0.35 / 0.16129 = 2.17; -> (0.35, 0.35, 0.42);
        (0.5, 0.2, 0.9): f = 1.75 -> (0.875, 0.35, 1.0 clamped); (0, 0, 0) has no channel to scale and floors to 0.35."""
        self.assertEqual([round(c, 4) for c in ol.raise_and_floor((5 / 31, 5 / 31, 6 / 31))], [0.35, 0.35, 0.42])
        self.assertEqual([round(c, 4) for c in ol.raise_and_floor((0.5, 0.2, 0.9))], [0.875, 0.35, 1.0])
        self.assertEqual(ol.raise_and_floor((0.0, 0.0, 0.0)), (0.35, 0.35, 0.35))


class InstallTest(unittest.TestCase):
    AMB, SUN = (0.15, 0.15, 0.2), (0.505882, 0.403922, 0.2)

    def test_recipes_by_class_and_mission_flags(self):
        """Protects: the light each class and flag set installs. Truth: 0x6474f0 and the constructors 0x4c1180/0x4bc7c0 (+0x5c = 0), 0x5f0e30
        (+0x5c = 1, +0x5d = +0x5e = 1): sun-lit static shape with receiveLMLighting off gets the Sun's colour and ambient; other classes get
        0.5 * floored S for ambient and diffuse (S (5/31, 5/31, 6/31) -> (0.35, 0.35, 0.42) -> (0.175, 0.175, 0.21)); receiveLMLighting off
        makes the returned sample (0, 0, 0), which floors to 0.35 (0.175 after the half)."""
        s = (5 / 31, 5 / 31, 6 / 31)
        a = ol.install_light("ClientEditTSStatic", {"receiveSunLight": 1, "receiveLMLighting": 0}, s, self.AMB, self.SUN)
        self.assertEqual((a["ambient"], a["diffuse"], a["along_sun"]), (self.AMB, self.SUN, True))
        b = ol.install_light("ClientEditInteractiveObject", {"receiveSunLight": 1, "receiveLMLighting": 1}, s, self.AMB, self.SUN)
        self.assertEqual([round(c, 4) for c in b["diffuse"]], [0.175, 0.175, 0.21])
        self.assertEqual(b["ambient"], b["diffuse"])
        c = ol.install_light("ClientEditInteractiveObject", {"receiveLMLighting": 0}, s, self.AMB, self.SUN)
        self.assertEqual([round(v, 4) for v in c["diffuse"]], [0.175, 0.175, 0.175])
        self.assertIsNone(ol.install_light("ClientEditTSStatic", {"receiveSunLight": 0, "receiveLMLighting": 0}, s, self.AMB, self.SUN))
        d = ol.install_light("ClientEditTSStatic", {"useCustomAmbientLighting": 1, "customAmbientSelfIllumination": 0, "customAmbientLighting": [0.4, 0.2, 0.0, 1]}, s, self.AMB, self.SUN)
        self.assertEqual(d["ambient"], (0.2, 0.1, 0.0))
        with self.assertRaises(ValueError):
            ol.install_light("ClientEditInteractiveObject", {}, None, self.AMB, self.SUN)  # no ray hit: the original's sample is uninitialised

    def test_lightmap_sun_shape_takes_diffuse_from_sample_and_ambient_from_sun(self):
        """Protects: a sun-lit static shape with receiveLMLighting on gets diffuse 0.8 * floored S and the Sun's ambient.
        Truth: 0x6478f2-0x647941 (ambient = Sun light +0x2c) and 0x647965-0x647a3e (diffuse = 0x75cc80 = 0.8 times S);
        hand: (5/31, 5/31, 6/31) floors to (0.35, 0.35, 0.42), times 0.8 = (0.28, 0.28, 0.336)."""
        light = ol.install_light("TSStatic", {}, (5 / 31, 5 / 31, 6 / 31), self.AMB, self.SUN)
        self.assertEqual([round(c, 4) for c in light["diffuse"]], [0.28, 0.28, 0.336])
        self.assertEqual(light["ambient"], self.AMB)
        self.assertTrue(light["along_sun"])

    def test_custom_ambient_from_enchanted_forest_records(self):
        """Protects: a placement with useCustomAmbientLighting on and customAmbientSelfIllumination off installs ambient = diffuse =
        0.5 * customAmbientLighting, straight down, whatever S is. Truth: 0x6474f0 custom branch (+0x60, +0x61, colour +0x64..+0x70,
        0x753710 = 0.5); the fields are copied from Enchanted_Forest.builder.mis (tree_forest_fungus.dts at -202.3638 614.93909
        787.57367: customAmbientLighting 0.109804 0.180392 0 1, receiveSunLight 1, receiveLMLighting 0); hand: half = (0.054902, 0.090196, 0).
        Also reads the mission itself when OV_ORIGINAL_CORPUS_ROOT is set (skipped otherwise: the 2015 corpus is not mounted)."""
        props = {"receiveSunLight": 1, "receiveLMLighting": 0, "useCustomAmbientLighting": 1, "customAmbientSelfIllumination": 0,
                 "customAmbientLighting": [0.109804, 0.180392, 0.0, 1.0]}
        light = ol.install_light("ClientEditTSStatic", props, None, self.AMB, self.SUN)
        self.assertEqual(light["recipe"], "custom_ambient")
        for got in (light["ambient"], light["diffuse"]):
            for a, b in zip(got, (0.054902, 0.090196, 0.0)):
                self.assertAlmostEqual(a, b, places=6)
        self.assertFalse(light["along_sun"])
        self.assertFalse(ol.needs_sample("ClientEditTSStatic", props))
        props["customAmbientSelfIllumination"] = 1
        self.assertEqual(ol.install_light("ClientEditTSStatic", props, None, self.AMB, self.SUN)["recipe"], "static_shape_sun")

    @unittest.skipUnless(os.environ.get("OV_ORIGINAL_CORPUS_ROOT"), "OV_ORIGINAL_CORPUS_ROOT is not set: the 2015 corpus is not mounted")
    def test_custom_ambient_read_from_the_mission_file(self):
        """Protects: the converter's record parser hands install_light the mission's own custom ambient fields.
        Truth: the Enchanted_Forest mission file (24 placements with useCustomAmbientLighting 1; first one's value copied by hand above)."""
        from pathlib import Path
        from converters.terrain.terrain_materials import parse_world_records
        mission = Path(os.environ["OV_ORIGINAL_CORPUS_ROOT"]) / "server/data/Enchanted_Forest.builder.mis"
        records = [r for r in parse_world_records(mission)["records"] if str(r["properties"].get("useCustomAmbientLighting")) == "1"]
        self.assertEqual(len(records), 24)
        light = ol.install_light(records[0]["class"], records[0]["properties"], None, self.AMB, self.SUN)
        self.assertEqual(light["recipe"], "custom_ambient")
        self.assertAlmostEqual(light["ambient"][1], 0.090196, places=6)


class InteriorHitTest(unittest.TestCase):
    def test_vertex_colours_interpolate_over_the_struck_triangle(self):
        """Protects: an interior hit reads its per-vertex colours by barycentric weight, /255. Truth: 0x5eff40 interior branch (colour list bytes * 0.00392
        at 0x754748); hand: triangle (0,0,0),(4,0,0),(0,4,0) at z 10 with colours (255,0,0),(0,255,0),(0,0,255); point (1,1) has weights
        w = 0.5, u = 0.25, v = 0.25 -> (0.5, 0.25, 0.25). A segment starting below the triangle (z 9) misses."""
        class Surface:
            winding_start, winding_count = 0, 3
        points = [(0.0, 0.0, 10.0), (4.0, 0.0, 10.0), (0.0, 4.0, 10.0)]
        colours = bytes([255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255])
        shell = ol.interior_shell(points, [Surface()], [0, 1, 2], colours, ((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0, (1.0, 1.0, 1.0)))
        z, colour = shell.ray_down(1.0, 1.0, 20.0)
        self.assertAlmostEqual(z, 10.0)
        for a, b in zip(colour, (0.5, 0.25, 0.25)):
            self.assertAlmostEqual(a, b, places=6)
        self.assertIsNone(shell.ray_down(1.0, 1.0, 9.0))


class BoxCentreTest(unittest.TestCase):
    def test_centre_is_the_placed_image_of_the_bounds_centre(self):
        """Protects: the ray starts at the world-box centre. Truth: the AABB of an oriented box is centred on the image of its centre; hand: bounds
        (-1,-2,0)-(3,2,4) centre (1,0,2), scale (2,2,2) -> (2,0,4), rotated -90 degrees about +z (Torque rotates by -angle: angle 90) -> (0,-2,4)... 
        right-handed rotation by -90 degrees maps (2,0,4) to (0,-2,4); plus position (10,20,30) -> (10,18,34)."""
        c = ol.box_centre((-1, -2, 0, 3, 2, 4), (10.0, 20.0, 30.0), (0.0, 0.0, 1.0), 90.0, (2.0, 2.0, 2.0))
        for a, b in zip(c, (10.0, 18.0, 34.0)):
            self.assertAlmostEqual(a, b, places=9)


if __name__ == "__main__":
    unittest.main()
