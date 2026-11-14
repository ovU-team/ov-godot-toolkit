import hashlib
import json
import sys
import tempfile
import os
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.packages.world_packages import (  # noqa: E402
    apply_overlay,
    decode_legacy_ter_heightmap,
    convert_world,
    decode_zstd,
    encode_zstd,
    parse_builder_mis,
    create_overlay,
)
from tests.converters.env_compat import env_value  # noqa: E402

FIXTURES = Path(env_value("OVU_WORLD_PACKAGE_FIXTURES")) if env_value("OVU_WORLD_PACKAGE_FIXTURES") else Path("/__world_package_source_unselected__")


class TestWorldPackages(unittest.TestCase):
    @unittest.skipUnless(FIXTURES.is_dir(), "set OVU_WORLD_PACKAGE_FIXTURES to select source MIS files")
    def test_both_worlds_parse_with_source_trace_and_explicit_unsupported(self):
        """Protects: the world IR of both recovered missions carries the current format ID ovu.world-ir.v2 with a source trace on every record.
        Truth: the recovered Hub2012 and Volcano_Island missions in the read-only archive and the approved UNB-209 map entry for the retired sli005.world-ir.v1."""
        for filename in ("Hub2012.builder.mis", "Volcano_Island.builder.mis"):
            ir = parse_builder_mis(FIXTURES / filename)
            self.assertEqual(ir["schema"], "ovu.world-ir.v2")
            self.assertGreater(ir["stats"]["objects"], 100)
            self.assertTrue(ir["source"]["sha256"])
            self.assertTrue(all(record["source_span"]["sha256"] for record in ir["records"]))
            self.assertTrue(all(record["disposition"] in {"converted_source_metadata", "converted_candidate", "unsupported"} for record in ir["records"]))
            self.assertFalse(any(d["level"] == "error" for d in ir["diagnostics"]))

    @unittest.skipUnless(FIXTURES.is_dir(), "set OVU_WORLD_PACKAGE_FIXTURES to select source MIS files")
    def test_package_is_deterministic_and_has_chunk_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = convert_world(FIXTURES / "Volcano_Island.builder.mis", Path(tmp) / "a")
            b = convert_world(FIXTURES / "Volcano_Island.builder.mis", Path(tmp) / "b")
            self.assertEqual(Path(a["ir"]).read_bytes(), Path(b["ir"]).read_bytes())
            self.assertEqual(Path(a["chunk_index"]).read_bytes(), Path(b["chunk_index"]).read_bytes())
            manifest = json.loads(Path(a["manifest"]).read_text())
            self.assertEqual(manifest["base_hash"], a["base_hash"])
            chunk = json.loads(Path(a["chunk_index"]).read_text())
            self.assertEqual(chunk["source_hash"], hashlib.sha256(Path(a["ir"]).read_bytes()).hexdigest())
            self.assertEqual(manifest["chunk_index_sha256"], hashlib.sha256(Path(a["chunk_index"]).read_bytes()).hexdigest())
            self.assertGreater(manifest["record_count"], 100)

    def test_overlay_authority_permission_and_duplicate_rejection(self):
        base = {"base_hash": "base", "records": [{"id": "existing", "kind": "static", "path": "x"}, {"id": "area-1", "class": "ClientEditHomeArea", "name": "", "properties": {"editorName": "plot-a"}, "area_bounds": {"center": [0, 0, 0], "size": [10, 10, 10], "permission_policy": "manual_local_grant_default_deny"}}]}
        overlay = create_overlay(base, [{"id": "local-1", "kind": "placement", "path": "overlay/x", "position": [1, 2, 3]}], "plot-a", True)
        merged = apply_overlay(base, overlay, {"plot-a": True})
        self.assertEqual({r["id"] for r in merged["records"]}, {"local-1", "existing", "area-1"})
        with self.assertRaises(ValueError):
            apply_overlay(base, dict(overlay, base_hash="stale"), True)
        with self.assertRaises(ValueError):
            create_overlay(base, [{"id": "local-1", "position": [1, 2, 3]}, {"id": "local-1", "position": [2, 2, 3]}], "plot-a", True)
        with self.assertRaises(PermissionError):
            create_overlay(base, [{"id": "local-2", "position": [1, 2, 3]}], "plot-a")
        with self.assertRaises(PermissionError):
            create_overlay(base, [{"id": "local-2", "position": [50, 2, 3]}], "plot-a", True)
        with self.assertRaises(PermissionError):
            create_overlay(base, [{"id": "local-2", "position": [1, 2, 3]}], "script-trigger", True)
        tampered = dict(overlay, placements=[dict(overlay["placements"][0], position=[100, 2, 3])])
        with self.assertRaises(PermissionError):
            apply_overlay(base, tampered, {"plot-a": True})
        rotated_base = {"base_hash": "base", "records": [dict(base["records"][1], area_bounds={"center": [0, 0, 0], "rotation": [0, 0, 1, 1], "size": [10, 10, 10]})]}
        with self.assertRaises(PermissionError):
            create_overlay(rotated_base, [{"id": "local-3", "position": [1, 2, 3]}], "plot-a", True)

    def test_package_index_and_local_avatar_are_source_traceable(self):
        root = Path(env_value("OVU_WORLD_PACKAGE_GENERATED")) if env_value("OVU_WORLD_PACKAGE_GENERATED") else Path("/__world_package_generated_unselected__")
        if not root.is_dir():
            self.skipTest("set OVU_WORLD_PACKAGE_GENERATED to select prepared package inputs")
        index = json.loads((root / "index.json").read_text())
        self.assertEqual({entry["world"] for entry in index["packages"]}, {"Hub2012", "Volcano_Island"})
        avatar = json.loads((root / "avatar/male-bind-pose.json").read_text())
        self.assertEqual(avatar["source"]["datablock_binding"], "AvatarMale.shapeFile")
        self.assertEqual(avatar["pose"], "source_bind_pose_static")
        self.assertGreater(avatar["mesh_count"], 1)
        self.assertIn("animation", avatar["deferred"])

    @unittest.skipUnless(FIXTURES.is_dir(), "set OVU_WORLD_PACKAGE_FIXTURES to select source terrain files")
    def test_legacy_terrain_v5_decoder_preserves_height_and_material_planes(self):
        terrain_root = FIXTURES.parents[1] / "data/live_assets/engine/terrain"
        hub = decode_legacy_ter_heightmap(terrain_root / "tempNewBuilder_ter_10017.ter")
        island = decode_legacy_ter_heightmap(terrain_root / "tempNewBuilder_ter_10020.ter")
        self.assertEqual(hub["size"], 256)
        # Protects: the TER layout (13 name slots, empty names dropped, one layer map per kept name, then both scripts)
        # so every layer map lands on the right square; the 8-name reading shifted maps by 173 and 233 bytes.
        # Truth: Win 2015 0x6055c6 (13 slots), 0x605705-0x60574a (maps), 0x60574c-0x6057d2 (scripts); both files end exactly at EOF.
        self.assertEqual(len(hub["materials"]), 11)
        self.assertEqual(len(island["materials"]), 12)
        self.assertEqual(len(hub["alpha_maps"]), 11 * 256 * 256)
        self.assertEqual(len(island["alpha_maps"]), 12 * 256 * 256)
        self.assertEqual(hub["script_fields"], "parsed")
        self.assertEqual(island["script_fields"], "parsed")
        self.assertAlmostEqual(hub["min_height"], 500.0)
        self.assertAlmostEqual(hub["max_height"], 1237.21875)
        self.assertAlmostEqual(island["min_height"], 598.65625)
        self.assertAlmostEqual(island["max_height"], 1098.0)
        self.assertEqual(hub["opaque_suffix_bytes"], 0)
        self.assertEqual(island["opaque_suffix_bytes"], 0)

    def test_transport_round_trip(self):
        """Protects: a package chunk is written with the current magic OVUPKZST and its NUL byte, and unpacks to the bytes that were packed.
        Truth: the approved UNB-209 package magic (OVUPKZST) and the literal payload in the test."""
        payload = b"world package deterministic transport payload\x00" * 20
        encoded = encode_zstd(payload)
        self.assertTrue(encoded.startswith(b"OVUPKZST\0"))
        self.assertEqual(decode_zstd(encoded), payload)

    def test_transport_written_with_the_retired_magic_still_unpacks(self):
        """Protects: a package chunk written before UNB-209 (retired magic) is still unpacked, so published packs stay
        readable until the maintainer removes the compatibility table.
        Truth: the retired magic is the 11 bytes the pre-rename encoder wrote (fb6a3ae): the ten characters of the
        name and a NUL; the body is the zstd frame, built here with the zstd CLI rather than the code under test."""
        import shutil
        import subprocess
        payload = b"old layout chunk payload\n" * 30
        frame = subprocess.run([shutil.which("zstd"), "-q", "-c", "--no-check", "--no-dictID", "-T1", "-3"], input=payload,
                               stdout=subprocess.PIPE, check=True).stdout
        self.assertEqual(decode_zstd(b"SLI005ZSTD\0" + frame), payload)
        with self.assertRaises(ValueError):
            decode_zstd(b"NOTAMAGIC\0" + frame)

    def test_malformed_input_fails_closed(self):
        # Protects: a mission with a stray closing brace is rejected. A file that is only cut off at its end is NOT
        # malformed any more (UNB-204 deviation, see test_truncated_mission.py). Truth: brace balance of the literal below.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.builder.mis"
            path.write_text("new SimGroup(Broken) { };\n};\n", encoding="utf-8")
            ir = parse_builder_mis(path)
            self.assertTrue(any(d["code"] == "unbalanced_braces" for d in ir["diagnostics"]))
            with self.assertRaises(ValueError):
                convert_world(path, Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
