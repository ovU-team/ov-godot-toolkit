"""Terrain alignment against real ovNow mission data (BASE-024, BASE-003, BASE-004).

Set ONVERSE_SOURCE_ROOT (or OVU_TERRAIN_FIXTURES) to the recovered `onverse` folder that holds
`server/data/*.builder.mis` and `data/live_assets`. Without it every test here is skipped.
"""
import os
import re
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.packages.world_packages import decode_legacy_ter_heightmap  # noqa: E402
from tests.converters.env_compat import env_value  # noqa: E402
from converters.terrain.terrain_materials import (  # noqa: E402
    _source_to_import_col, _source_to_import_row, encode_terrain3d_controls, terrain_grid_origins,
)


def _root() -> Path:
    for name in ("ONVERSE_SOURCE_ROOT", "OVU_TERRAIN_FIXTURES"):
        value = env_value(name)
        if value and (Path(value) / "server/data").is_dir():
            return Path(value)
    raise unittest.SkipTest("set ONVERSE_SOURCE_ROOT to the recovered ovNow onverse folder")


class _World:
    def __init__(self, root: Path, name: str):
        self.text = (root / "server/data" / f"{name}.builder.mis").read_text(errors="replace")
        ter = re.search(r'terrainFile = "~/data/live_assets/([^"]+)"', self.text).group(1)
        self.square = float(re.search(r'squareSize = "([\d.]+)"', self.text).group(1))
        self.path = root / "data/live_assets" / ter
        # Height plane: 256x256 little-endian u16 after the version byte, fixed point /32 (TER v5 layout).
        self.heights = [v / 32.0 for v in struct.unpack_from("<65536H", self.path.read_bytes(), 1)]

    def poi(self, name: str):
        match = re.search(r'position = "([^"]+)";[^}]*?PoiURLName = "%s"' % re.escape(name), self.text, re.S)
        return tuple(float(v) for v in match.group(1).split())

    def height(self, x: float, y: float, origin) -> float:
        u, v = (x - origin[0]) / self.square, (y - origin[1]) / self.square
        i, j, fx, fy = int(u), int(v), u - int(u), v - int(v)
        g = lambda a, b: self.heights[b * 256 + a]  # noqa: E731
        return g(i, j) * (1 - fx) * (1 - fy) + g(i + 1, j) * fx * (1 - fy) + g(i, j + 1) * (1 - fx) * fy + g(i + 1, j + 1) * fx * fy


# Exterior POIs whose feet height the mission authors a little above the ground; fixed samples.
GROUND_POIS = {
    "HubDay": ["spawn_main", "skeleton_out", "sprouts_in", "rocket_fall", "intro_start"],
    "Volcano_Island": ["ceph_underwater_out", "jolly_quest_out"],
    "RolePlay": ["velvet_out", "milehigh_out", "metro_in", "school_in"],
}


class TestTerrainAlignment(unittest.TestCase):
    def test_grid_origin_scales_with_square_size(self):
        # Protects: the converter's terrain corner follows squareSize (RolePlay uses 6, every other world 8).
        # Truth: 256 samples centred on the world origin => corner at -128 squares; canvas corner -256 squares.
        self.assertEqual(terrain_grid_origins(8.0), ([-1024.0, -1024.0], [-2048.0, 0.0, -2048.0]))
        self.assertEqual(terrain_grid_origins(6.0), ([-768.0, -768.0], [-1536.0, 0.0, -1536.0]))

    def test_exterior_pois_stand_just_above_the_heightfield(self):
        # Protects: heightfield x/y placement (origin, no flip, no axis swap, square size) against the objects of the world.
        # Truth: mission POI positions (original data); authored feet heights sit 1.0 to 2.0 m above the ground in
        # every one of these samples (measured 1.05 to 1.66 m), so a wrong origin, flip or swap puts them tens of metres off.
        root = _root()
        for world_name, names in GROUND_POIS.items():
            world = _World(root, world_name)
            origin = terrain_grid_origins(world.square)[0]
            for name in names:
                x, y, z = world.poi(name)
                with self.subTest(world=world_name, poi=name):
                    self.assertTrue(1.0 <= z - world.height(x, y, origin) <= 2.0)

    def test_roleplay_is_not_placed_with_the_square_size_8_corner(self):
        # Protects: the squareSize 6 world is not shifted by the old fixed -1024 corner.
        # Truth: same POI positions; at -1024 the ground is 40 to 75 m away from the feet.
        world = _World(_root(), "RolePlay")
        x, y, z = world.poi("velvet_out")
        self.assertGreater(abs(z - world.height(x, y, [-1024.0, -1024.0])), 20.0)

    def test_ter_parse_ends_exactly_at_end_of_file(self):
        # Protects: TER layout (13 name slots, empty names dropped, one layer map per kept name, texture script, height script).
        # Truth: Win 2015 0x6055c6 (13 slots), 0x605705-0x60574a (maps), 0x60574c-0x6057d2 (scripts); these two files carry no stale tail.
        root = _root()
        for world_name, layers in (("HubDay", 11), ("Volcano_Island", 12)):
            world = _World(root, world_name)
            decoded = decode_legacy_ter_heightmap(world.path)
            with self.subTest(world=world_name):
                self.assertEqual(decoded["layer_count"], layers)
                self.assertEqual(decoded["script_fields"], "parsed")
                self.assertEqual(decoded["opaque_suffix_offset"], world.path.stat().st_size)

    def test_roleplay_and_other_short_name_tables_decode(self):
        # Protects: terrains with fewer than 8 names (they failed to decode, so those worlds had no terrain at all).
        # Truth: Win 2015 0x6055c6 (13 name slots, empty names dropped): RolePlay's table holds 7 names, Learning_Center's 4, and both
        # files parse exactly to their end.
        root = _root()
        for world_name, layers in (("RolePlay", 7), ("Learning_Center", 4)):
            world = _World(root, world_name)
            decoded = decode_legacy_ter_heightmap(world.path)
            with self.subTest(world=world_name):
                self.assertEqual(decoded["layer_count"], layers)
                self.assertEqual(decoded["script_fields"], "parsed")
                self.assertEqual(decoded["opaque_suffix_offset"], world.path.stat().st_size)

    def test_layer_maps_hold_the_original_values_at_known_texels(self):
        # Protects: each layer map is read from its own bytes and keeps source row order (no shift, no y mirror).
        # Truth: HubDay spawn_main stands on 255 long_grass_medium (layer 8, UNB-058 research from the original TER reader);
        # the other texels are the same file read with the Win layout (square = floor((position + 1024) / 8)).
        root = _root()
        expected = {
            "HubDay": {"spawn_main": {8: 255}, "intro_start": {2: 101, 5: 12, 8: 141}, "skeleton_out": {0: 11, 1: 1, 4: 242}},
            "Volcano_Island": {"spawn_main": {4: 255}, "ceph_underwater_out": {0: 135, 3: 86}, "jolly_quest_out": {0: 255}},
        }
        names = {"HubDay": {8: "long_grass_medium.jpg", 3: "sand.jpg"}, "Volcano_Island": {4: "long_grass_dark.jpg", 0: "sand.jpg"}}
        for world_name, pois in expected.items():
            world = _World(root, world_name)
            decoded = decode_legacy_ter_heightmap(world.path)
            for layer, name in names[world_name].items():
                self.assertTrue(decoded["materials"][layer].endswith(name))
            for poi, layers in pois.items():
                x, y, _z = world.poi(poi)
                index = int((y + 1024) // 8) * 256 + int((x + 1024) // 8)
                with self.subTest(world=world_name, poi=poi):
                    found = {k: decoded["alpha_maps"][k * 65536 + index] for k in range(decoded["layer_count"]) if decoded["alpha_maps"][k * 65536 + index]}
                    self.assertEqual(found, layers)

    def test_control_canvas_rows_follow_the_heights_not_their_mirror(self):
        # Protects: layer maps reach the control canvas on the same rows as the heights.
        # Truth: dominant layers at fixed POI squares of the original TER (HubDay spawn_main grass 8, skeleton_out layer 4;
        # Volcano spawn_main layer 4, jolly_quest_out sand 0); the mirrored row (255 - y) holds a different base layer.
        root = _root()
        cases = (("HubDay", "spawn_main", 8, False), ("HubDay", "skeleton_out", 4, True),
                 ("Volcano_Island", "spawn_main", 4, True), ("Volcano_Island", "jolly_quest_out", 0, True))
        for world_name, poi, base, mirror_differs in cases:
            world = _World(root, world_name)
            decoded = decode_legacy_ter_heightmap(world.path)
            controls, _ = encode_terrain3d_controls(decoded["base_material_map"], decoded["alpha_maps"], 512, 512,
                                                    layer_count=decoded["layer_count"], source_width=256, source_height=256)
            canvas = struct.unpack("<262144I", controls)
            x, y, _z = world.poi(poi)
            ix, iy = int((x + 1024) // 8), int((y + 1024) // 8)
            with self.subTest(world=world_name, poi=poi):
                self.assertEqual(canvas[_source_to_import_row(iy) * 512 + _source_to_import_col(ix)] >> 27, base)
                if mirror_differs:
                    self.assertNotEqual(canvas[_source_to_import_row(255 - iy) * 512 + _source_to_import_col(ix)] >> 27, base)

    def test_empty_square_runs_land_on_interior_entrances(self):
        # Protects: decoded emptySquares positions (corner at -1024, x = low byte, y = next byte) against interior positions.
        # Truth: Volcano_Island mission, ClientEditInteriorInstance cave_geyser at (-148.14343, 228.00281) and the
        # emptySquares entry 105581 of its TerrainBlock; the entry's square must contain the interior's position.
        world = _World(_root(), "Volcano_Island")
        self.assertIn("105581", world.text.split('emptySquares = "')[1].split('"')[0].split())
        offset = 105581 & 0xFFFF
        x0 = (offset & 0xFF) * 8 - 1024
        y0 = ((offset >> 8) & 0xFF) * 8 - 1024
        self.assertTrue(x0 <= -148.14343 < x0 + 8 and y0 <= 228.00281 < y0 + 8)

    def test_icefall_empty_squares_parse_to_four_values(self):
        # Protects: a TerrainBlock's emptySquares reach the record as integers, not as the
        # malformed tokens "[106206," etc. that an earlier list-to-string parse produced.
        # Truth: Icefall.builder.mis line 56, emptySquares = "106206 117711 119712 187241".
        import json
        import tempfile
        from converters.terrain.terrain_materials import convert_world
        root = _root()
        source = root / "server/data/Icefall.builder.mis"
        self.assertIn('emptySquares = "106206 117711 119712 187241"', source.read_text(errors="replace"))
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / "scripts").mkdir()
            (project / "project.godot").write_text('[application]\nconfig/name="empty squares"\n', encoding="utf-8")
            (project / "scripts/sli007_terrain_runtime.gd").write_text("extends Node3D\n", encoding="utf-8")
            convert_world(source, project / "generated", root, project_root=project)
            document = json.loads(next(project.rglob("world-records.json")).read_text())
        terrain = next(r for r in document["records"] if r["class"] == "ClientEditTerrainBlock")["terrain"]["empty_squares"]
        self.assertEqual(terrain["values"], [106206, 117711, 119712, 187241])
        self.assertEqual(terrain["raw"], "106206 117711 119712 187241")
        self.assertNotIn("malformed_empty_square", json.dumps(document["records"]))


if __name__ == "__main__":
    unittest.main()
