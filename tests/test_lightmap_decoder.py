"""Protects: exact cache framing, samples and fail-closed diagnostics.
Truth: 2015 readers 0x65c6b0/0x65c240/0x65b7e0, PNG specification,
    hand-authored synthetic payloads and independent Pillow E2 oracle.
"""
from __future__ import annotations
import contextlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

from converters.lighting import lightmap as lm
from tools.decode_lightmap import decode_to_directory, main


def u32(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *values)


def png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)


def png(filtered: bytes = b"\x00\x01\x02\x03", width: int = 1, height: int = 1,
        profile: tuple[int, ...] = (8, 2, 0, 0, 0), compressed: bytes | None = None) -> bytes:
    return (lm.PNG_SIGNATURE + png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, *profile))
            + png_chunk(b"IDAT", zlib.compress(filtered) if compressed is None else compressed)
            + png_chunk(b"IEND", b""))


def raw_deflate(raw: bytes) -> bytes:
    compressor = zlib.compressobj(wbits=-15)
    return compressor.compress(raw) + compressor.flush()


def interior(raw: bytes | None = None, pages: list[bytes] | None = None,
             a: tuple[int, ...] = (123, 456), b: tuple[int, ...] = (789,),
             compressed: bytes | None = None, length_delta: int = 0) -> bytes:
    if pages is None:
        pages = [png()]
    if raw is None:
        raw = u32(0, 1, 2) + b"\x01\x02\x03\x04\x05\x06\x07\x08"
    block = u32(len(a), *a, len(b), *b, len(pages)) + b"".join(pages)
    payload = raw_deflate(raw) if compressed is None else compressed
    return u32(1, 0xaabbccdd, len(block) + length_delta) + block + u32(len(payload)) + payload


def cache(*chunks: bytes, version: int = 19) -> bytes:
    return u32(version, len(chunks)) + b"".join(chunks)


class DecoderTests(unittest.TestCase):
    """Protects: decoding and validation of independently specified byte layouts.
    Truth: PNG byte-filter equations and the 2015 reader instruction sequences.
    """

    def test_container_all_declared_chunks_and_spans(self):
        blob = cache(*[u32(0, i) for i in range(7)])
        result = lm.decode_lightmap(blob)
        self.assertEqual(result.inventory["decoded_chunk_count"], 7)
        self.assertEqual(result.inventory["consumed_bytes"], len(blob))
        self.assertEqual([c["identity_word"] for c in result.inventory["chunks"]], list(range(7)))
        self.assertEqual([c["span"] for c in result.inventory["chunks"]], [[8+i*8, 16+i*8] for i in range(7)])

    def test_container_invalid_header_count_type_and_suffix(self):
        invalid = [b"", b"\x13", u32(18, 1, 0, 0), u32(19, 0),
                   u32(19, 0xffffffff), u32(19, 2, 0, 0), cache(u32(3, 0)),
                   cache(u32(0, 0)) + b"suffix"]
        for blob in invalid:
            with self.subTest(blob=blob), self.assertRaises(lm.LightmapError):
                lm.decode_lightmap(blob)

    def test_png_all_filters_against_hand_derived_rows(self):
        expected = bytes([10, 20, 30, 5, 25, 60, 15, 10, 80, 2, 50, 70])
        # Each filter has the same two 2-pixel rows, including wrap and ties.
        encoded = {0: [10,20,30,5,25,60,15,10,80,2,50,70],
                   1: [10,20,30,251,5,30,15,10,80,243,40,246],
                   2: [10,20,30,5,25,60,5,246,50,253,25,10],
                   3: [10,20,30,0,15,45,10,0,65,248,33,0],
                   4: [10,20,30,251,5,30,5,246,50,248,40,246]}
        for mode, values in encoded.items():
            filtered = bytes([mode, *values[:6], mode, *values[6:]])
            with self.subTest(mode=mode):
                reader = lm.Reader(png(filtered, 2, 2))
                meta, _, rgb = lm.read_png(reader)
                self.assertEqual(rgb, expected)
                self.assertEqual((meta["width"], meta["height"]), (2, 2))
                reader.finish()

    def test_png_paeth_tie_order(self):
        self.assertEqual(lm._paeth(3, 0, 1), 3)
        self.assertEqual(lm._paeth(0, 3, 1), 3)
        self.assertEqual(lm._paeth(8, 8, 8), 8)

    def test_png_crc_signature_truncation(self):
        valid = png()
        corrupt = bytearray(valid)
        corrupt[30] ^= 1
        for bad in [b"wrong123" + valid[8:], bytes(corrupt), valid[:-1], valid[:40]]:
            with self.subTest(bad=bad[:12]), self.assertRaises(lm.LightmapError):
                lm.read_png(lm.Reader(bad))

    def test_png_header_profile_dimensions_and_order(self):
        invalid = [png(width=0), png(height=0), png(width=100000),
                   png(profile=(16,2,0,0,0)), png(profile=(8,6,0,0,0)),
                   png(profile=(8,2,0,0,1)),
                   lm.PNG_SIGNATURE + png_chunk(b"IDAT", b"x"),
                   lm.PNG_SIGNATURE + png_chunk(b"IHDR", b"short"),
                   png()[:33] + png()[8:]]
        for bad in invalid:
            with self.subTest(bad=bad[:33]), self.assertRaises(lm.LightmapError):
                lm.read_png(lm.Reader(bad))

    def test_png_rejects_well_formed_unsupported_chunk(self):
        """Protects: rejecting unsupported chunks rather than failing later on truncation.
        Truth: complete CRC-valid PNG with legal tEXt before IDAT and IEND;
            the E2 decoder deliberately supports only IHDR/IDAT/IEND.
        """
        valid = png()
        unsupported = valid[:33] + png_chunk(b"tEXt", b"note\x00unsupported") + valid[33:]
        with self.assertRaisesRegex(lm.LightmapError, "unsupported PNG chunk b'tEXt'"):
            lm.read_png(lm.Reader(unsupported))

    def test_png_requires_idat_and_empty_iend(self):
        header = png()[:33]
        for bad in [header + png_chunk(b"IEND", b""), png()[:-12] + png_chunk(b"IEND", b"x")]:
            with self.subTest(bad=bad), self.assertRaises(lm.LightmapError):
                lm.read_png(lm.Reader(bad))

    def test_png_expansion_filter_and_compressed_suffix(self):
        for bad in [png(b"\x00\x01"), png(b"\x00\x01\x02\x03\x04"), png(b"\x05\x01\x02\x03"),
                    png(compressed=b"broken"), png(compressed=zlib.compress(b"\0\1\2\3")[:-1]),
                    png(compressed=zlib.compress(b"\0\1\2\3") + b"extra")]:
            with self.subTest(bad=bad), self.assertRaises(lm.LightmapError):
                lm.read_png(lm.Reader(bad))

    def test_terrain_native_bit_order_without_channel_mask(self):
        rgb = bytes([0,0,0,31,0,0,0,31,0,0,0,31,255,128,64])
        self.assertEqual(lm.terrain_words(rgb), struct.pack("<5H", 1, 0xf801, 0x7c1, 0x3f, 0xf881))
        with self.assertRaises(lm.LightmapError):
            lm.terrain_words(b"xx")

    def test_terrain_requires_original_dimensions(self):
        with self.assertRaisesRegex(lm.LightmapError, "512"):
            lm.decode_lightmap(cache(u32(2, 5) + png()))

    def test_terrain_full_page(self):
        page = png((b"\0" + bytes([10,12,14]) * 512) * 512, 512, 512)
        result = lm.decode_lightmap(cache(u32(2, 123) + page))
        meta = result.inventory["chunks"][0]["pages"][0]
        self.assertEqual(meta["span"], [16, 16 + len(page)])
        self.assertEqual(result.artifacts[meta["packed_u16_file"]], struct.pack("<H", 21277) * (512*512))

    def test_interior_words_spans_pages_and_color_bytes(self):
        blob = cache(interior())
        result = lm.decode_lightmap(blob)
        chunk = result.inventory["chunks"][0]
        self.assertEqual(chunk["identity_word"], 0xaabbccdd)
        self.assertEqual(chunk["opaque_words_0c"], [123, 456])
        self.assertEqual(chunk["opaque_words_18"], [789])
        self.assertEqual(chunk["opaque_words_0c_span"], [20,32])
        self.assertEqual(chunk["pages"][0]["span"][0], 44)
        self.assertEqual(result.artifacts[chunk["pages"][0]["rgb_file"]], b"\1\2\3")
        self.assertEqual(chunk["group_counts"], [2])
        self.assertEqual(chunk["groups"][0]["normal_span"], [12,20])
        self.assertEqual(result.artifacts[chunk["groups"][0]["normal_file"]], bytes(range(1,9)))
        self.assertEqual(chunk["span"][1], len(blob))

    def test_interior_alarm_copy_and_explicit_groups(self):
        raw = u32(1, 2, 1, 1) + b"abcd" + u32(1) + b"efgh" + u32(0) + b"ijkl"
        result = lm.decode_lightmap(cache(interior(raw)))
        groups = result.inventory["chunks"][0]["groups"]
        self.assertEqual([result.artifacts[g["normal_file"]] for g in groups], [b"abcd", b"efgh"])
        self.assertEqual([result.artifacts[g["alarm_file"]] for g in groups], [b"abcd", b"ijkl"])
        self.assertEqual([g["alarm_copy_normal"] for g in groups], [True, False])
        self.assertEqual(groups[0]["alarm_span"], [24,24])

    def test_interior_lengths_and_counts_fail_closed(self):
        for blob in [cache(interior(length_delta=-1)), cache(interior(length_delta=1)),
                     cache(interior())[:-1], cache(u32(1, 0, 0xffffffff)),
                     cache(u32(1, 0, 4, 0xffffffff))]:
            with self.subTest(blob=blob[:30]), self.assertRaises(lm.LightmapError):
                lm.decode_lightmap(blob)

    def test_interior_raw_deflate_not_zlib_and_exact_stream(self):
        raw = u32(0, 0)
        for compressed in [zlib.compress(raw), b"garbage", raw_deflate(raw)[:-1],
                           raw_deflate(raw) + b"extra", raw_deflate(raw) + raw_deflate(raw)]:
            with self.subTest(compressed=compressed), self.assertRaises(lm.LightmapError):
                lm.decode_lightmap(cache(interior(compressed=compressed)))

    def test_interior_decompressed_flags_counts_and_trailing_bytes(self):
        for raw in [u32(2,0), u32(0,0xffffffff), u32(0,1,999), u32(0,0) + b"extra",
                    u32(1,1,1)+b"abcd"+u32(2), u32(1,1,1)+b"abcd"+u32(0)+b"x"]:
            with self.subTest(raw=raw), self.assertRaises(lm.LightmapError):
                lm.decode_lightmap(cache(interior(raw)))

    def test_resource_limits(self):
        with self.assertRaisesRegex(lm.LightmapError, "declare"):
            # one declared group of 2 words, but the stream holds 3 words of normals: more than its counts allow
            lm.decode_lightmap(cache(interior(u32(0, 1, 2) + bytes(12))))
        with self.assertRaisesRegex(lm.LightmapError, "limit"):
            lm.inflate_exact(zlib.compress(b"x"*100), 15, 2, "test")

    def test_no_fixed_total_cap_and_a_large_declared_payload_decodes(self):
        """Protects: the decoder has no fixed byte cap (the original has none), so a cache with a large declared payload
        decodes, and its memory follows the sizes the file declares.
        Truth: the original reader 0x65c240 reads every group the stream declares; the declared size here is hand-built:
        3 groups of 2,097,152 words = 8 MiB of normals each, 24 MiB payload; a derived bound must pass it at any size
        (the 321 MB Japan_Housing cache is the corpus case below)."""
        self.assertFalse(hasattr(lm, "MAX_DECODED_BYTES"))
        words = 2_097_152
        raw = u32(0, 3, words, words, words) + bytes(3 * words * 4)
        decoded = lm.decode_lightmap(cache(interior(raw)))
        self.assertEqual([g["count"] for g in decoded.inventory["chunks"][0]["groups"]], [words] * 3)

    def test_declared_counts_the_stream_cannot_deliver_are_refused(self):
        """Protects: a hostile stream that claims huge groups but delivers a few bytes is refused without allocating them.
        Truth: DEFLATE's end-of-stream marker; the claim is 0xffffffff words in one group, the delivery is 4 bytes."""
        with self.assertRaises(lm.LightmapError):
            lm.decode_lightmap(cache(interior(u32(0, 1, 0xffffffff) + b"\0\0\0\0")))

    @unittest.skipUnless(os.environ.get("OV_ORIGINAL_CORPUS_ROOT"), "OV_ORIGINAL_CORPUS_ROOT is not set: the 2015 corpus (the Japan_Housing cache, 321 MB decoded) is not mounted")
    def test_japan_housing_cache_decodes(self):
        """Protects: the largest original cache (187 interiors) decodes.
        Truth: the corpus cache whose chunk 0 identity equals ~crc32(Japan_Housing mission) ^ 19."""
        from converters.packages.static_assets import _discover_lightmap_cache
        base = Path(os.environ["OV_ORIGINAL_CORPUS_ROOT"])
        mission = next((base / "server/data").glob("Japan_Housing*.mis"))
        found = _discover_lightmap_cache(mission, base)
        self.assertIsNotNone(found)
        decoded = lm.decode_lightmap(found[0].read_bytes())
        self.assertEqual(sum(1 for c in decoded.inventory["chunks"] if c["kind"] == "interior"), 187)

    def test_cli_new_directory_artifacts_and_source_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.lm"
            source.write_bytes(cache(interior()))
            original = source.read_bytes()
            result = decode_to_directory(source, root / "out", lm.sha256(original))
            disk = json.loads((root/"out/inventory.json").read_text())
            self.assertEqual(result, disk)
            for artifact in disk["artifacts"]:
                data = (root/"out"/artifact["path"]).read_bytes()
                self.assertEqual(lm.sha256(data), artifact["sha256"])
            self.assertEqual(source.read_bytes(), original)
            self.assertTrue(disk["artifacts"])
            with self.assertRaisesRegex(lm.LightmapError, "overwrite"):
                decode_to_directory(source, root / "out")

    def test_cli_rejects_repository_hash_and_invalid_input_without_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.lm"
            source.write_bytes(cache(u32(0,0)))
            (root/"repo").mkdir()
            (root/"repo/.git").mkdir()
            for output, identity in [(root/"repo/out",None), (root/"out","0"*64)]:
                with self.assertRaises(lm.LightmapError):
                    decode_to_directory(source, output, identity)
                self.assertFalse(output.exists())
            source.write_bytes(b"bad")
            with self.assertRaises(lm.LightmapError):
                decode_to_directory(source, root/"invalid")
            self.assertFalse((root/"invalid").exists())

    def test_cli_rejects_dangling_output_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "source.lm"
            source.write_bytes(cache(u32(0,0)))
            link = root / "link"
            link.symlink_to(root / "target", target_is_directory=True)
            with self.assertRaisesRegex(lm.LightmapError, "symbolic"):
                decode_to_directory(source, link)
            self.assertFalse((root / "target").exists())

    def test_cli_changed_source_rejected_before_publish(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "source.lm"
            source.write_bytes(cache(u32(0,0)))
            original = source.read_bytes()
            with patch.object(Path, "read_bytes", side_effect=[original, original + b"changed"]):
                with self.assertRaisesRegex(lm.LightmapError, "source changed"):
                    decode_to_directory(source, root / "out")
            self.assertFalse((root / "out").exists())

    def test_cli_write_failure_removes_only_new_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "source.lm"
            source.write_bytes(cache(interior()))
            original = source.read_bytes()
            with patch.object(Path, "write_bytes", side_effect=OSError("test write failure")):
                with self.assertRaisesRegex(OSError, "test write failure"):
                    decode_to_directory(source, root / "out")
            self.assertFalse((root / "out").exists())
            self.assertEqual(source.read_bytes(), original)

    def test_cli_absolute_path_from_outside_repository(self):
        """Protects: the actual diagnostic entrypoint importing its decoder from any cwd.
        Truth: fresh Python subprocess executes the absolute script path in an
            unrelated temporary directory with PYTHONPATH absent.
        """
        script = Path(__file__).resolve().parents[1] / "tools/decode_lightmap.py"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "input.lm"
            output = root / "decoded"
            original = cache(interior())
            source.write_bytes(original)
            environment = dict(os.environ)
            environment.pop("PYTHONPATH", None)
            environment["PYTHONDONTWRITEBYTECODE"] = "1"
            run = subprocess.run(
                [sys.executable, str(script), str(source), "--output", str(output),
                 "--expect-sha256", lm.sha256(original)],
                cwd=root, env=environment, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            receipt = json.loads(run.stdout)
            self.assertTrue(receipt["ok"])
            self.assertEqual(receipt["inventory"], str(output / "inventory.json"))
            inventory = json.loads((output / "inventory.json").read_text())
            self.assertEqual(inventory["decoded_chunk_count"], 1)
            page = inventory["chunks"][0]["pages"][0]
            self.assertEqual((output / page["rgb_file"]).read_bytes(), b"\1\2\3")
            self.assertEqual(source.read_bytes(), original)

    def test_cli_main_failure_and_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/"input.lm"
            source.write_bytes(cache(u32(0,44)))
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(main([str(source), "--output", str(root/"out")]), 0)
            self.assertEqual(json.loads(stdout.getvalue())["chunks"], 1)
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(main([str(source), "--output", str(root/"out")]), 1)
            self.assertIn("overwrite", stderr.getvalue())


class E2FixtureTests(unittest.TestCase):
    """Protects: actual E2 cache identity, complete EOF and independent pixel truth.
    Truth: frozen independent Pillow oracle, source-backed framing and E2 bytes;
        requires OV_LIGHTMAP_E2 and Pillow for the standard image-library check.
    """
    @classmethod
    def setUpClass(cls):
        value = os.environ.get("OV_LIGHTMAP_E2")
        if not value:
            raise unittest.SkipTest("OV_LIGHTMAP_E2 not set; recovered E2 asset is external")
        cls.blob = Path(value).read_bytes()
        cls.known = json.loads((Path(__file__).parent / "fixtures/lightmap_e2_known_texels.json").read_text())
        if lm.sha256(cls.blob) != cls.known["source"]["sha256"]:
            raise AssertionError("OV_LIGHTMAP_E2 identity mismatch")
        cls.result = lm.decode_lightmap(cls.blob)

    def test_exact_inventory_and_eof(self):
        inv = self.result.inventory
        self.assertEqual((inv["decoded_chunk_count"], inv["page_count"], inv["consumed_bytes"]), (119,279,2058450))
        self.assertEqual([sum(c["type"]==kind for c in inv["chunks"]) for kind in (0,1,2)], [1,117,1])
        cursor = 8
        for chunk in inv["chunks"]:
            self.assertEqual(chunk["span"][0], cursor)
            cursor = chunk["span"][1]
            self.assertEqual(lm.sha256(self.blob[slice(*chunk["span"])]), chunk["sha256"])
        self.assertEqual(cursor, len(self.blob))

    def test_frozen_independent_terrain_samples_and_hashes(self):
        page = self.result.inventory["chunks"][1]["pages"][0]
        known = self.known["terrain"]
        self.assertEqual(page["span"], known["span"])
        self.assertEqual(page["png_sha256"], known["png_sha256"])
        self.assertEqual(page["rgb_sha256"], known["rgb_sha256"])
        self.assertEqual(page["packed_u16_sha256"], known["packed_u16_sha256"])
        rgb = self.result.artifacts[page["rgb_file"]]
        words = self.result.artifacts[page["packed_u16_file"]]
        for sample in known["samples"]:
            index = sample["y"]*512 + sample["x"]
            self.assertEqual(list(rgb[index*3:index*3+3]), sample["rgb"])
            self.assertEqual(struct.unpack_from("<H", words, index*2)[0], sample["native_word_u16"])

    def test_every_png_independent_standard_library(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow unavailable; independent standard PNG library check skipped")
        for chunk in self.result.inventory["chunks"]:
            for page in chunk["pages"]:
                with self.subTest(chunk=chunk["ordinal"], span=page["span"]):
                    encoded = self.blob[slice(*page["span"])]
                    with Image.open(io.BytesIO(encoded)) as image:
                        image.load()
                        self.assertEqual(image.mode, "RGB")
                        self.assertEqual(image.size, (page["width"],page["height"]))
                        self.assertEqual(image.tobytes(), self.result.artifacts[page["rgb_file"]])


if __name__ == "__main__":
    unittest.main()