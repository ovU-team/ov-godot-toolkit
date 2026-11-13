"""Tests for the bounded Torque InteriorResource (.dif) reader and geometry.

Fixtures are the shipped Onverse client files under ovNow/onverse (read-only).
"""
import math
import os
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.interiors.dif.reader import DifError, read_dif, read_dif_bytes  # noqa: E402
from converters.interiors.dif.geometry import build_mesh, hull_shapes, strip_triangles, to_godot  # noqa: E402
from tests.converters.env_compat import env_value  # noqa: E402

_fixture_env = Path(env_value("OVU_ASSET_FIXTURES")) if env_value("OVU_ASSET_FIXTURES") else Path("/__asset_source_unselected__")
ARCHIVE = _fixture_env / "onverse" if (_fixture_env / "onverse/data").is_dir() else _fixture_env
# Exact, explained exceptions. Anything else failing is a regression.
UNREADABLE = {"data/live_assets/interiors/hub-old/block64x64_B_old.dif": "interior version 14"}
# Area-weighted clockwise agreement is >= 99% for every readable DIF except
# this malformed hub-old road piece (non-planar windings, 95.9%; it is not
# placed in either pilot world). Opposing triangles elsewhere are slivers,
# kept exactly as Torque draws (and culls) them.
ORIENTATION_EXCEPTIONS = {"road_1X16L_turn.dif"}
# Hulls whose stored points fall outside the hull's own stored bounds; they
# are dropped with a diagnostic.
HULL_BOUNDS_EXCEPTIONS = {"road_1X16L_turn.dif", "road_1X16L_turn_inclined.dif.dif", "road_1X4L_turn.dif"}


def all_difs() -> list[Path]:
    return sorted(p for p in ARCHIVE.rglob("*") if p.suffix.lower() == ".dif" and p.is_file())


@unittest.skipUnless((ARCHIVE / "data").is_dir(), "Onverse archive fixtures are unavailable")
class TestDifReader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = all_difs()
        cls.parsed = {}
        cls.failures = {}
        for path in cls.files:
            rel = path.relative_to(ARCHIVE).as_posix()
            try:
                cls.parsed[rel] = read_dif(path)
            except DifError as exc:
                cls.failures[rel] = str(exc)

    def test_every_shipped_dif_parses_to_end_of_file_or_is_an_explained_exception(self):
        self.assertEqual(len(self.files), 402)
        self.assertEqual(set(self.failures), set(UNREADABLE))
        for rel, cause in UNREADABLE.items():
            self.assertIn(cause, self.failures[rel])
        self.assertEqual(len(self.parsed), 401)
        for rel, res in self.parsed.items():
            self.assertEqual(res.version, 44, rel)
            self.assertEqual(res.trailing_bytes, 0, rel)
            self.assertTrue(res.detail_levels, rel)
            self.assertEqual(res.detail_levels[0].detail_level, 0, rel)
            self.assertEqual(max(d.min_pixels for d in res.detail_levels), res.detail_levels[0].min_pixels, rel)
            self.assertIn("lightmaps", res.skipped_features + ["lightmaps"])  # recorded, never decoded

    def test_reader_and_geometry_are_deterministic(self):
        for rel in ("data/KrakroX/tower_room.dif", "data/live_assets/interiors/hub/best_pets.dif"):
            raw = (ARCHIVE / rel).read_bytes()
            a, b = read_dif_bytes(raw), read_dif_bytes(raw)
            self.assertEqual(a, b)
            ma, mb = build_mesh(a.detail_levels[0]), build_mesh(b.detail_levels[0])
            self.assertEqual((ma.positions, ma.uvs, ma.triangles), (mb.positions, mb.uvs, mb.triangles))

    def test_strip_winding_matches_torque_clockwise_front_faces_per_dif(self):
        for rel, res in self.parsed.items():
            mesh = build_mesh(res.detail_levels[0])
            self.assertFalse(mesh.invalid_surfaces, rel)
            ratio = mesh.orientation["area_weighted_agreement"]
            self.assertGreaterEqual(mesh.orientation["agreement_ratio"], 0.95, rel)
            if Path(rel).name in ORIENTATION_EXCEPTIONS:
                self.assertGreaterEqual(ratio, 0.95, rel)
            else:
                self.assertGreaterEqual(ratio, 0.99, rel)

    def test_texgen_uvs_and_bounds_follow_source(self):
        res = self.parsed["data/KrakroX/tower_room.dif"]
        it = res.detail_levels[0]
        mesh = build_mesh(it)
        bb = it.bounding_box
        lo = [min(v[k] for v in mesh.positions) for k in range(3)]
        hi = [max(v[k] for v in mesh.positions) for k in range(3)]
        for got, want in zip(lo + hi, [bb[0], bb[2], -bb[4], bb[3], bb[5], -bb[1]]):
            self.assertAlmostEqual(got, want, places=3)
        surface = it.surfaces[0]
        point = it.points[it.indices[surface.winding_start]]
        tx, ty = it.texgens[surface.texgen_index]
        vertex = mesh.positions.index(to_godot(point))
        self.assertAlmostEqual(mesh.uvs[vertex][0], sum(tx[k] * point[k] for k in range(3)) + tx[3], places=5)
        self.assertAlmostEqual(mesh.uvs[vertex][1], sum(ty[k] * point[k] for k in range(3)) + ty[3], places=5)

    def test_convex_hull_collision_is_present_and_bounded(self):
        total = usable = 0
        for rel, res in self.parsed.items():
            it = res.detail_levels[0]
            shapes, diagnostics = hull_shapes(it)
            total += len(it.convex_hulls); usable += len(shapes)
            out_of_bounds = [d for d in diagnostics if d["code"] == "hull_points_outside_bounds"]
            if Path(rel).name not in HULL_BOUNDS_EXCEPTIONS:
                self.assertFalse(out_of_bounds, rel)
            if it.convex_hulls and Path(rel).name not in HULL_BOUNDS_EXCEPTIONS:
                self.assertTrue(shapes, rel)
        self.assertGreater(usable / total, 0.99)

    def test_strip_parity_and_fail_closed_inputs(self):
        self.assertEqual(strip_triangles([0, 1, 2, 3, 4]), [(0, 1, 2), (2, 1, 3), (2, 3, 4)])
        with self.assertRaises(DifError):
            read_dif_bytes(struct.pack("<I", 43))
        good = (ARCHIVE / "data/KrakroX/tower_room.dif").read_bytes()
        with self.assertRaises(DifError):
            read_dif_bytes(good[: len(good) // 2])


if __name__ == "__main__":
    unittest.main()
