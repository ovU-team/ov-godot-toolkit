"""Interior lightmap application: mesh serialisation, page restore, cache binding."""
from __future__ import annotations

import json
import os
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace

from converters.lighting.interior_glb import build_glb
from converters.lighting.interior_visual import (LightmapUnsupported, bind_cache,
                                                 lightmap_material_text, restore_instance_pages)
from converters.lighting.interior_lightmaps import png_rgb
from converters.lighting.lightmap import LightmapError


def parse_glb(blob: bytes):
    magic, version, length = struct.unpack_from("<4sII", blob, 0)
    assert (magic, version, length) == (b"glTF", 2, len(blob))
    jlen, jtype = struct.unpack_from("<I4s", blob, 12)
    assert jtype == b"JSON"
    document = json.loads(blob[20:20 + jlen])
    blen, btype = struct.unpack_from("<I4s", blob, 20 + jlen)
    assert btype == b"BIN\0"
    return document, blob[28 + jlen:28 + jlen + blen]


class GlbTests(unittest.TestCase):
    """Protects: UV2 (TEXCOORD_1) reaches Godot, and Torque-clockwise triangles keep their facing.
    Truth: glTF 2.0 container layout; Godot's glTF importer swaps indices 1 and 2 of each triangle,
    so a Torque-clockwise (a, b, c) must be stored as (a, c, b). Values below are hand-written.
    """
    def setUp(self):
        self.blob = build_glb([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 0, 1)] * 3,
                              [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)], [(0.25, 0.5), (0.75, 0.5), (0.25, 0.875)],
                              [("only", [(0, 1, 2)])])
        self.document, self.binary = parse_glb(self.blob)

    def test_second_uv_set_and_values(self):
        primitive = self.document["meshes"][0]["primitives"][0]
        self.assertEqual(set(primitive["attributes"]), {"POSITION", "NORMAL", "TEXCOORD_0", "TEXCOORD_1"})
        accessor = self.document["accessors"][primitive["attributes"]["TEXCOORD_1"]]
        view = self.document["bufferViews"][accessor["bufferView"]]
        values = struct.unpack_from("<6f", self.binary, view["byteOffset"])
        self.assertEqual(values, (0.25, 0.5, 0.75, 0.5, 0.25, 0.875))

    def test_index_order_is_a_c_b(self):
        primitive = self.document["meshes"][0]["primitives"][0]
        accessor = self.document["accessors"][primitive["indices"]]
        view = self.document["bufferViews"][accessor["bufferView"]]
        self.assertEqual(struct.unpack_from("<3I", self.binary, view["byteOffset"]), (0, 2, 1))

    def test_deterministic_and_rejects_bad_input(self):
        again = build_glb([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 0, 1)] * 3,
                          [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)], [(0.25, 0.5), (0.75, 0.5), (0.25, 0.875)],
                          [("only", [(0, 1, 2)])])
        self.assertEqual(again, self.blob)
        with self.assertRaises(ValueError):
            build_glb([(0, 0, 0)], [(0, 0, 1)], [(0, 0)], [(0, 0)], [("bad", [(0, 1, 2)])])


def interior_with_pages(pages):
    return SimpleNamespace(lightmap_pngs=[png_rgb(w, h, rgb) for w, h, rgb in pages], lightmap_count=len(pages))


class RestoreTests(unittest.TestCase):
    """Protects: per-instance pages are base + cache delta modulo 256 on the whole image.
    Truth: 2015 restore 0x655f50 (byte addition with wrap); expected bytes are hand-computed here.
    """
    def chunk(self, rgb_file="d0", width=2, height=1):
        return {"opaque_words_0c": [1], "opaque_words_18": [1], "alarm_present": False,
                "pages": [{"rgb_file": rgb_file, "width": width, "height": height}]}

    def test_modulo_add_and_untouched_page(self):
        it = interior_with_pages([(2, 1, bytes([1, 2, 3, 4, 5, 6])), (2, 1, bytes([250, 0, 63, 10, 20, 30]))])
        pages = restore_instance_pages([it], self.chunk(), {"d0": bytes([10, 0, 200, 250, 0, 0])})
        self.assertEqual(pages[0][2], bytes([1, 2, 3, 4, 5, 6]))
        self.assertEqual(pages[1][2], bytes([4, 0, 7, 4, 20, 30]))  # 250+10=260->4, 63+200=263->7, 10+250=260->4

    def test_unsupported_bindings_refuse(self):
        it = interior_with_pages([(2, 1, bytes(6))])
        for mutate in (lambda c: c.update(opaque_words_0c=[1, 1]), lambda c: c.update(alarm_present=True),
                       lambda c: c.update(opaque_words_18=[5])):
            chunk = self.chunk(); mutate(chunk)
            with self.assertRaises(LightmapUnsupported):
                restore_instance_pages([it], chunk, {"d0": bytes(6)})

    def test_two_details_use_their_own_counts_and_return_detail_zero(self):
        first = interior_with_pages([(1, 1, bytes([10, 10, 10]))])
        second = interior_with_pages([(1, 1, bytes([200, 200, 200]))])
        chunk = {"opaque_words_0c": [0, 1], "opaque_words_18": [0], "alarm_present": False,
                 "pages": [{"rgb_file": "d", "width": 1, "height": 1}]}
        pages = restore_instance_pages([first, second], chunk, {"d": bytes([100, 100, 100])})
        self.assertEqual(pages[0][2], bytes([10, 10, 10]))  # detail 0 changed nothing; the delta belongs to detail 1
        chunk["opaque_words_0c"] = [1, 0]
        pages = restore_instance_pages([first, second], chunk, {"d": bytes([100, 100, 100])})
        self.assertEqual(pages[0][2], bytes([110, 110, 110]))

    def test_size_mismatch_refuses(self):
        it = interior_with_pages([(2, 1, bytes(6)), (2, 1, bytes(6))])
        with self.assertRaises(LightmapUnsupported):
            restore_instance_pages([it], self.chunk(width=1), {"d0": bytes(3)})


class BindingTests(unittest.TestCase):
    """Protects: a cache never binds unless its SHA-256 is the expected one.
    Truth: 0x654310 pairs chunks by position and checks CRCs, so a wrong file must bind nothing.
    """
    def test_wrong_sha_binds_nothing(self):
        with self.assertRaisesRegex(LightmapError, "SHA-256"):
            bind_cache(b"not a cache", "0" * 64, [("a", b"x")])


class MaterialTextTests(unittest.TestCase):
    """Protects: the generated material wires both textures to the shader's parameters."""
    def test_parameters(self):
        text = lightmap_material_text("res://s.gdshader", "../t.jpg", "p.png")
        self.assertIn('shader_parameter/material_texture = ExtResource("2")', text)
        self.assertIn('shader_parameter/lightmap_texture = ExtResource("3")', text)
        self.assertIn('path="p.png" id="3"', text)


class DiscoveryTests(unittest.TestCase):
    """Protects: the world pipeline finds the lighting cache by the mission's identity, whatever terrain number the cache
    file carries, never a `-raw` dump, never another mission's cache that shares the terrain id, and reads no more than
    the 16-byte header of the files that do not match.
    Truth: the original's staleness rule (chunk 0 = ~crc32(mission bytes) ^ 19, 0x654550 / 0x65b550 / 0x657c80) and the
    cache identity table of the 2015 corpus: HubDay -> tempBuilder_ter_10017.lm, Apartments_Free -> a cache numbered 10034
    although its mission names another terrain, Ancient_Cultures -> none. The synthetic cases build the identity word
    from the same rule over made-up mission bytes; the corpus case checks the table itself.
    """
    @staticmethod
    def cache_for(mission_bytes, version=19):
        import struct, zlib
        return struct.pack("<4I", version, 1, 0, ((zlib.crc32(mission_bytes) ^ 0xffffffff) ^ 19) & 0xffffffff)

    def make(self, names, terrain="tempNewBuilder_ter_10017.ter", stale=()):
        import tempfile
        from converters.packages.static_assets import _discover_lightmap_cache
        root = Path(tempfile.mkdtemp())
        folder = root / "data/live_assets/engine/terrain"
        folder.mkdir(parents=True)
        mission = root / "m.mis"
        text = f'terrainFile = "~/data/live_assets/engine/terrain/{terrain}";'
        mission.write_text(text)
        for name in names:
            body = self.cache_for(b"another mission") if name in stale else self.cache_for(text.encode())
            (folder / name).write_bytes(body)
        return _discover_lightmap_cache(mission, root), folder

    def test_picks_the_matching_identity_and_skips_raw(self):
        found, folder = self.make(["tempBuilder_ter_10017.lm", "tempBuilder_ter_10017-raw.lm", "tempBuilder_ter_10020.lm"],
                                  stale=("tempBuilder_ter_10020.lm",))
        self.assertEqual(found[0], folder / "tempBuilder_ter_10017.lm")

    def test_the_terrain_number_of_the_cache_is_irrelevant(self):
        # Apartments_Free's cache is numbered 10034 while its mission names another terrain.
        found, folder = self.make(["tempBuilder_ter_10034.lm"], terrain="tempNewBuilder_ter_10099.ter")
        self.assertEqual(found[0], folder / "tempBuilder_ter_10034.lm")

    def test_no_matching_identity_or_ambiguous_finds_nothing(self):
        self.assertIsNone(self.make(["tempBuilder_ter_10017.lm"], stale=("tempBuilder_ter_10017.lm",))[0])
        self.assertIsNone(self.make(["a_ter_10017.lm", "b_ter_10017.lm"])[0])

    def test_cache_made_for_another_mission_is_not_bound(self):
        found, folder = self.make(["a_ter_10017.lm", "b_ter_10017.lm"], stale=("b_ter_10017.lm",))
        self.assertEqual(found[0], folder / "a_ter_10017.lm")

    def test_wrong_cache_version_is_not_bound(self):
        import tempfile
        from converters.packages.static_assets import _discover_lightmap_cache
        root = Path(tempfile.mkdtemp())
        folder = root / "data/live_assets/engine/terrain"
        folder.mkdir(parents=True)
        text = 'terrainFile = "~/x/tempNewBuilder_ter_10017.ter";'
        (root / "m.mis").write_text(text)
        (folder / "t_ter_10017.lm").write_bytes(self.cache_for(text.encode(), version=18))
        self.assertIsNone(_discover_lightmap_cache(root / "m.mis", root))

    def test_files_shorter_than_a_header_are_skipped_not_decoded(self):
        found, folder = self.make(["junk_ter_1.lm"], stale=("junk_ter_1.lm",))
        (folder / "short_ter_2.lm").write_bytes(b"abc")
        self.assertIsNone(found)

    def test_corpus_identity_table(self):
        root = os.environ.get("OV_ORIGINAL_CORPUS_ROOT")
        if not root:
            self.skipTest("OV_ORIGINAL_CORPUS_ROOT (the recovered ovNow `onverse` folder) is not set; the 2015 corpus is not mounted")
        from converters.packages.static_assets import _discover_lightmap_cache
        base = Path(root)
        table = {"HubDay.builder.mis": "tempBuilder_ter_10017.lm", "HubNight.builder.mis": None, "Hub2012.builder.mis": None}
        for mission, cache in table.items():
            hit = _discover_lightmap_cache(base / "server/data" / mission, base)
            self.assertEqual(hit[0].name if hit else None, cache, mission)
        hit = _discover_lightmap_cache(next((base / "server/data").glob("Apartments_Free*.mis")), base)
        self.assertIn("_ter_10034", hit[0].name)
        self.assertIsNone(_discover_lightmap_cache(next((base / "server/data").glob("Ancient_Cultures*.mis")), base))


class TerrainPageTests(unittest.TestCase):
    """Protects: 5-bit page values expand as GL does and the page maps onto the centred terrain block.
    Truth: GL expands a 5-bit channel c to c/31 of full scale (hand: 0->0, 22->181 (22*255/31=180.97), 31->255);
    the block is 256 squares centred on the origin (TerrainBlock::onAdd 0x08370e3c), so squareSize 8 gives corner
    -1024 and extent 2048, squareSize 6 gives corner -768 and extent 1536 (hand-derived).
    """
    def test_expand(self):
        from converters.lighting.terrain_lightmap import expand5
        self.assertEqual([expand5(c) for c in (0, 1, 22, 31)], [0, 8, 181, 255])
        with self.assertRaises(ValueError):
            expand5(32)

    def test_expand_page_swaps_blue_first_bytes_to_rgb(self):
        """Protects: the emitted page has red and blue the right way round.
        Truth: HubDay cache texel bytes (B,G,R) = (10,12,14) (flat lit) and (12,16,19) (sun-facing slope) with the
        word layout B<<11|G<<6|R<<1|1 (0x657a00, TerrainChunk::write 0x65b9c0); red 14 expands to 14*255/31 = 115.2.
        """
        from converters.lighting.terrain_lightmap import expand_page
        self.assertEqual(list(expand_page(bytes([10, 12, 14]))), [115, 99, 82])
        self.assertEqual(list(expand_page(bytes([12, 16, 19]))), [156, 132, 99])
        self.assertEqual(list(expand_page(bytes([0, 0, 31]))), [255, 0, 0])

    def test_mapping(self):
        from converters.lighting.terrain_lightmap import source_to_page_uv
        self.assertEqual(source_to_page_uv(-1024, -1024, 8), (0.0, 0.0))
        self.assertEqual(source_to_page_uv(1024, 0, 8), (1.0, 0.5))
        self.assertEqual(source_to_page_uv(0, -768, 6), (0.5, 0.0))

    def test_unavailable_record_names_the_reason_and_has_no_neutral_stand_in(self):
        """Protects: a world whose page could not be produced still has one lighting record that names the missing input, and the record
        carries no neutral stand-in (the original has no pageless ground).
        Truth: hand-written expectation of the record's fields; the original gives every terrain block a page (0x654550, 0x65b550)."""
        from converters.lighting.terrain_lightmap import unavailable
        record = unavailable("no lighting cache found for this mission")
        self.assertEqual(record["schema"], "ov.terrain-lightmap/v1")
        self.assertEqual(record["status"], "unavailable")
        self.assertEqual(record["reason"], "no lighting cache found for this mission")
        self.assertNotIn("fallback", record)
        self.assertNotIn("page", record)
        self.assertEqual(unavailable("x", "tempBuilder_ter_10017.lm")["source"], {"cache": "tempBuilder_ter_10017.lm"})


FIXTURE = Path(__file__).parents[1] / "fixtures/interior_instance_texels.json"


@unittest.skipUnless(os.environ.get("OV_ORIGINAL_CORPUS_ROOT"),
                     "OV_ORIGINAL_CORPUS_ROOT (the recovered ovNow `onverse` folder) is not set; original-data texels are not checked")
class OriginalInstancePageTests(unittest.TestCase):
    """Protects: restored per-placement pages equal base + delta for one Volcano_Island and one HubDay interior.
    Truth: texels decoded by ImageMagick (an independent PNG decoder) from the DIF's and the cache's embedded
    PNG byte spans, added modulo 256 by hand; recorded in fixtures/interior_instance_texels.json.
    """
    def test_known_texels_and_binding(self):
        from converters.interiors.dif.reader import read_dif
        from converters.lighting.interior_visual import restore_instance_pages
        from converters.terrain.terrain_materials import parse_world_records
        root = Path(os.environ["OV_ORIGINAL_CORPUS_ROOT"])
        for name, case in json.loads(FIXTURE.read_text()).items():
            if name.startswith("terrain_"):
                continue
            with self.subTest(case=name):
                lm = (root / "data/live_assets/engine/terrain" / case["lightmap"]).read_bytes()
                mission = root / "server/data" / case["mission"]
                records = [r for r in parse_world_records(mission)["records"] if "interiorFile" in r.get("properties", {})]
                ordered = [(r["object_id"], (root / r["properties"]["interiorFile"][2:]).read_bytes()) for r in records]
                bound, decoded = bind_cache(lm, case["lightmap_sha256"], ordered)
                resource = read_dif(root / "data/live_assets/interiors" / case["dif"])
                pages = restore_instance_pages(resource.detail_levels, bound[case["object_id"]], decoded.artifacts)
                width, _, rgb = pages[case["page"]]
                for texel in case["texels"]:
                    x, y = texel["xy"]
                    offset = (y * width + x) * 3
                    self.assertEqual(list(rgb[offset:offset + 3]), texel["restored"], texel)

    def test_terrain_page_known_texels(self):
        """Truth: ImageMagick decode of the terrain PNG span in the HubDay cache (independent of lightmap.py)."""
        from converters.lighting.lightmap import decode_lightmap
        from converters.lighting.terrain_lightmap import expand_page, terrain_chunk
        case = json.loads(FIXTURE.read_text())["terrain_hubday"]
        decoded = decode_lightmap((Path(os.environ["OV_ORIGINAL_CORPUS_ROOT"]) / "data/live_assets/engine/terrain" / case["lightmap"]).read_bytes())
        rgb = decoded.artifacts[terrain_chunk(decoded)["pages"][0]["rgb_file"]]
        self.assertEqual(max(rgb), case["max"])
        for texel in case["texels"]:
            x, y = texel["xy"]
            self.assertEqual(list(rgb[(y * 512 + x) * 3:(y * 512 + x) * 3 + 3]), texel["raw"])
        self.assertEqual(len(expand_page(rgb)), 512 * 512 * 3)

    def test_wrong_order_is_refused(self):
        from converters.terrain.terrain_materials import parse_world_records
        root = Path(os.environ["OV_ORIGINAL_CORPUS_ROOT"])
        case = json.loads(FIXTURE.read_text())["hubday"]
        lm = (root / "data/live_assets/engine/terrain" / case["lightmap"]).read_bytes()
        records = [r for r in parse_world_records(root / "server/data" / case["mission"])["records"] if "interiorFile" in r.get("properties", {})]
        ordered = [(r["object_id"], (root / r["properties"]["interiorFile"][2:]).read_bytes()) for r in records]
        swapped = list(ordered)
        first, other = next((i, j) for i in range(len(ordered)) for j in range(i + 1, len(ordered)) if ordered[i][1] != ordered[j][1])
        swapped[first], swapped[other] = swapped[other], swapped[first]
        with self.assertRaisesRegex(LightmapError, "CRC mismatch"):
            bind_cache(lm, case["lightmap_sha256"], swapped)


if __name__ == "__main__":
    unittest.main()