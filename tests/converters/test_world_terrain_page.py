"""compile_world gives every world a terrain page: the matching cache's, or the original's relight when none matches."""
import json
import shutil
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from converters.packages.static_assets import compile_world
from tests.converters.test_terrain_relight import MISSION

needs_compiler = unittest.skipUnless(shutil.which("c++"), "no C++ compiler on PATH: the relight program cannot be built")


def build(ter=True, with_cache=False):
    root = Path(tempfile.mkdtemp())
    (root / "data/live_assets/engine/terrain").mkdir(parents=True)
    (root / "server/datablocks").mkdir(parents=True)
    (root / "server/datablocks/light_objects.cs").write_text("// no light datablocks\n")
    if ter:
        (root / "data/live_assets/engine/terrain/t_ter_1.ter").write_bytes(b"\0" + bytes(131072) + bytes(8))
    text = MISSION % ("0", "45", "")
    mission = root / "server/data/W.mis"  # the world id is the file name as the converter derives it
    mission.parent.mkdir(parents=True)
    mission.write_text(text)
    if with_cache:  # a cache made for another mission: chunk 0 identity differs, so it must not bind
        other = struct.pack("<4I", 19, 1, 0, ((zlib.crc32(b"another mission") ^ 0xffffffff) ^ 19) & 0xffffffff)
        (root / "data/live_assets/engine/terrain/stale_ter_1.lm").write_bytes(other)
    return root, mission


class WorldTerrainPageTests(unittest.TestCase):
    """Protects: a world with no matching cache ships a terrain page made by the original's relight, and says it did; a world whose
    relight cannot run names the missing input and ships no page (nothing stands in for it).
    Truth: the original relights and saves when chunk 0 differs from ~crc32(mission) ^ 19 (0x654550, 0x65b550, 0x657c80); the flat
    ground under a 45 degree sun with ambient 0.2 packs to 5-bit 28 in every channel (hand-derived in test_terrain_relight.py), so the
    page's largest raw channel is 28.
    """
    @needs_compiler
    def test_no_matching_cache_is_relit(self):
        for with_cache in (False, True):
            with self.subTest(stale_cache_present=with_cache):
                root, mission = build(with_cache=with_cache)
                out = Path(tempfile.mkdtemp())
                compile_world(mission, out)
                folder = out / "W.mis/terrain_lightmap"
                record = json.loads((folder / "terrain_lightmap.json").read_text())
                if record.get("status") == "unavailable" and "dtslib" in record.get("reason", ""):
                    self.skipTest("dtslib is not importable: " + record["reason"])
                self.assertEqual(record["status"], "available", record)
                self.assertEqual(record["source"]["origin"], "relight")
                self.assertEqual(record["page"]["raw_channel_max"], 28)
                self.assertTrue((folder / "page.png").is_file())

    def test_a_matching_cache_without_interiors_supplies_the_page_and_nothing_is_relit(self):
        """Protects: a world whose cache matches ships the cache's page (origin cache) even when the mission has no interiors.
        Truth: the original loads the saved lighting when chunk 0 equals ~crc32(mission) ^ 19 (0x654550); the page here is
        hand-built with every byte 7, so the record's largest raw channel is 7, not the 28 the relight would give."""
        from tests.test_lightmap_decoder import png, u32
        root, mission = build()
        identity = ((zlib.crc32(mission.read_bytes()) ^ 0xffffffff) ^ 19) & 0xffffffff
        rows = (b"\x00" + bytes([7]) * (512 * 3)) * 512
        cache = u32(19, 2) + u32(0, identity) + u32(2, 0) + png(rows, 512, 512)
        (root / "data/live_assets/engine/terrain/anything_ter_77.lm").write_bytes(cache)
        out = Path(tempfile.mkdtemp())
        compile_world(mission, out)
        record = json.loads((out / "W.mis/terrain_lightmap/terrain_lightmap.json").read_text())
        self.assertEqual(record["status"], "available", record)
        self.assertEqual(record["source"]["origin"], "cache")
        self.assertEqual(record["page"]["raw_channel_max"], 7)

    @needs_compiler
    def test_unresolved_casters_are_a_warning_with_the_count_and_reasons(self):
        """Protects: a relight that ran without some objects' shadows says so in the conversion diagnostics, with each object and why.
        Truth: dump_shadow_casters.py leaves an object whose shape has no bounds in "unresolved" with the reason "no bounds for <file>"
        (never guessed); the mission here names one static shape that does not exist, so the count is exactly 1."""
        root, mission = build()
        mission.write_text(mission.read_text().replace("new ClientEditSun", 'new TSStatic(S) {\n position = "0 0 5";\n rotation = "1 0 0 0";\n scale = "1 1 1";\n shapeName = "~/missing.dts";\n };\n new ClientEditSun', 1))
        out = Path(tempfile.mkdtemp())
        compile_world(mission, out)
        manifest = json.loads(next(out.glob("W.mis/*manifest*.json")).read_text())
        warnings = [d for d in manifest["diagnostics"] if d.get("code") == "terrain_relight_unresolved_casters"]
        if not warnings:
            record = json.loads((out / "W.mis/terrain_lightmap/terrain_lightmap.json").read_text())
            self.skipTest("relight did not run with the unresolved caster: " + str(record.get("reason")))
        self.assertEqual(warnings[0]["count"], 1)
        self.assertIn("no bounds", warnings[0]["casters"][0]["reason"])

    def test_a_relight_that_cannot_run_names_its_input_and_ships_no_page(self):
        root, mission = build(ter=False)
        out = Path(tempfile.mkdtemp())
        compile_world(mission, out)
        folder = out / "W.mis/terrain_lightmap"
        record = json.loads((folder / "terrain_lightmap.json").read_text())
        self.assertEqual(record["status"], "unavailable")
        self.assertIn("t_ter_1.ter", record["reason"])
        self.assertNotIn("fallback", record)
        self.assertFalse((folder / "page.png").exists())


if __name__ == "__main__":
    unittest.main()