from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from converters.images.webp_codec import (
    WebPEncodeError,
    validate_source_image_for_webp,
    verify_webp_bytes,
)
from converters.images.webp_export import (
    _has_unexpected_godot_error,
    encode_webp_batch,
    write_lossless_webp_import_sidecar,
)
from converters.images.webp_project import prepare_webp_project
from converters.images.webp_packing import inspect_ctex_bytes, inspect_pck_webp_payloads


def png16(width: int = 3, height: int = 1) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    # RGBA 16-bit (8 bytes per pixel). 3 pixels with non-zero transparent RGB and partial alpha.
    pixel_values = [
        (128, 129, 385, 0),  # round down/up with unassociated transparent RGB
        (65535, 32768, 386, 32768),  # partial alpha, off-grid channels
        (256, 257, 258, 65535),  # below/on/above an 8-bit grid point
    ]
    raw_data = bytearray()
    for _ in range(height):
        raw_data.append(0)  # filter None
        for p in pixel_values[:width]:
            for ch in p:
                raw_data.extend(struct.pack(">H", ch))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 16, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(bytes(raw_data)))
        + chunk(b"IEND", b"")
    )


def png(width: int = 3, depth: int = 8) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    # Include nonzero RGB under zero alpha: a lossless encoder must retain it.
    pixels = b"\x19\x52\xac\x00\xff\x80\x01\x80\x01\x02\x03\xff"
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, 1, depth, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"\x00" + pixels))
        + chunk(b"IEND", b"")
    )


def pack(payload: bytes, name: str, version: int) -> bytes:
    header = bytearray(100)
    struct.pack_into("<4sIIIIIQ", header, 0, b"GDPC", version, 4, 7, 2, 2, 100)
    path = name.encode()
    path += b"\x00" * (-len(path) % 4)
    entry = (
        struct.pack("<I", len(path)) + path + struct.pack("<QQ", 0, len(payload))
        + hashlib.md5(payload).digest() + struct.pack("<I", 0)
    )
    directory = struct.pack("<I", 1) + entry
    if version == 2:
        struct.pack_into("<Q", header, 24, 96 + len(directory))
        return bytes(header[:96]) + directory + payload
    struct.pack_into("<Q", header, 32, 100 + len(payload))
    return bytes(header) + payload + directory


class WebPExportTests(unittest.TestCase):
    root: Path = Path()

    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_only_exact_isolated_macos_certificate_query_is_ignored(self) -> None:
        warning = (
            'ERROR: Condition "ret != noErr" is true. Returning: ""\n'
            "   at: get_system_ca_certificates (platform/macos/os_macos.mm:1035)"
        )
        self.assertFalse(_has_unexpected_godot_error(warning))
        self.assertTrue(_has_unexpected_godot_error(warning + '\nERROR: another failure'))
        self.assertTrue(_has_unexpected_godot_error(warning.replace("1035", "1036")))
        self.assertTrue(_has_unexpected_godot_error("SCRIPT ERROR: parse failed"))

    def encode(self) -> bytes:
        source = self.root / "source.png"
        destination = self.root / "result.webp"
        original = png()
        source.write_bytes(original)
        records = encode_webp_batch([(source, destination)], use_cache=False)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(records[0]["source_sha256"], hashlib.sha256(original).hexdigest())
        return destination.read_bytes()

    def test_real_encoder_preserves_transparent_rgb_and_partial_alpha(self) -> None:
        info = verify_webp_bytes(self.encode())
        self.assertEqual((info["width"], info["height"]), (3, 1))
        self.assertTrue(info["alpha"])
        self.assertTrue(info["lossless"])

    def test_precision_and_dimension_conflicts_are_rejected(self) -> None:
        for width, depth, code in (
            (3, 16, "unsupported_16bit_png_precision"),
            (16384, 8, "oversized_webp_dimensions"),
        ):
            with self.subTest(width=width, depth=depth):
                source = self.root / "conflict.png"
                source.write_bytes(png(width, depth))
                with self.assertRaises(WebPEncodeError) as caught:
                    validate_source_image_for_webp(source)
                self.assertEqual(caught.exception.code, code)

    def test_destination_cannot_overwrite_sources_or_use_other_extensions(self) -> None:
        source = self.root / "source.webp"
        source.write_bytes(b"unchanged")
        for destination in (source, self.root / "output.png"):
            with self.assertRaises(WebPEncodeError) as caught:
                encode_webp_batch([(source, destination)], use_cache=False)
            self.assertEqual(caught.exception.code, "invalid_destination")
            self.assertEqual(source.read_bytes(), b"unchanged")

    def test_duplicate_destinations_are_rejected_before_encoding(self) -> None:
        destination = self.root / "out.webp"
        with self.assertRaises(WebPEncodeError) as caught:
            encode_webp_batch([(self.root / "a.png", destination), (self.root / "b.png", destination)])
        self.assertEqual(caught.exception.code, "invalid_destination")
        self.assertFalse(destination.exists())

    def test_real_webp_in_supported_pack_layouts(self) -> None:
        payload = self.encode()
        for version in (2, 3, 4):
            with self.subTest(version=version):
                archive = self.root / f"v{version}.pck"
                archive.write_bytes(pack(payload, "res://image.webp", version))
                info = inspect_pck_webp_payloads(archive)
                self.assertEqual(info["standalone_webp_count"], 1)

    def test_pack_rejects_non_webp_payload_and_checksum_damage(self) -> None:
        archive = self.root / "bad.pck"
        archive.write_bytes(pack(png(), "res://image.png", 4))
        with self.assertRaises(WebPEncodeError) as caught:
            inspect_pck_webp_payloads(archive)
        self.assertEqual(caught.exception.code, "pck_non_webp_payloads")
        damaged = bytearray(pack(self.encode(), "res://image.webp", 4))
        damaged[100] ^= 1
        archive.write_bytes(damaged)
        with self.assertRaises(WebPEncodeError) as caught:
            inspect_pck_webp_payloads(archive)
        self.assertEqual(caught.exception.code, "pck_entry_checksum_mismatch")

    def test_ctex_checks_every_mip_dimensions_and_codec(self) -> None:
        payload = self.encode()
        header = bytearray(52)
        struct.pack_into("<4sIII", header, 0, b"GST2", 1, 3, 1)
        struct.pack_into("<IHHII", header, 36, 2, 3, 1, 0, 5)
        container = bytes(header) + struct.pack("<I", len(payload)) + payload
        self.assertEqual(inspect_ctex_bytes(container)["mipmap_count"], 1)
        struct.pack_into("<H", header, 40, 2)
        with self.assertRaises(WebPEncodeError) as caught:
            inspect_ctex_bytes(bytes(header) + container[52:])
        self.assertEqual(caught.exception.code, "invalid_ctex_mip_dimensions")
        struct.pack_into("<I", header, 36, 0)
        with self.assertRaises(WebPEncodeError) as caught:
            inspect_ctex_bytes(bytes(header) + container[52:])
        self.assertEqual(caught.exception.code, "non_webp_ctex_payload")

    def test_sidecar_disables_automatic_vram_recompression(self) -> None:
        (self.root / "project.godot").write_text("config_version=5\n")
        texture = self.root / "image.webp"
        texture.write_bytes(self.encode())
        sidecar = write_lossless_webp_import_sidecar(texture, mipmaps=False)
        text = sidecar.read_text()
        self.assertIn("compress/mode=0\n", text)
        self.assertIn("detect_3d/compress_to=0\n", text)
        self.assertIn("mipmaps/generate=false\n", text)
        before = sidecar.stat().st_mtime_ns
        write_lossless_webp_import_sidecar(texture, mipmaps=False)
        self.assertEqual(sidecar.stat().st_mtime_ns, before)

    def test_engine_import_and_real_pck_contain_webp_only(self) -> None:
        texture = self.root / "image.webp"
        texture.write_bytes(self.encode())
        (self.root / "project.godot").write_text(
            'config_version=5\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n'
        )
        write_lossless_webp_import_sidecar(texture, mipmaps=False)
        engine = shutil.which(os.environ.get("GODOT", "godot"))
        self.assertIsNotNone(engine, "Godot is required for the texture export integration test")
        assert engine is not None
        environment = dict(os.environ)
        for key in ("HOME", "TMPDIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
            directory = self.root / key
            directory.mkdir()
            environment[key] = str(directory)
        command = [engine, "--headless", "--path", str(self.root)]
        imported = subprocess.run(
            command + ["--editor", "--import"], env=environment,
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(imported.returncode, 0, imported.stdout + imported.stderr)
        textures = list((self.root / ".godot/imported").glob("image.webp-*.ctex"))
        self.assertEqual(len(textures), 1, imported.stdout + imported.stderr)
        self.assertEqual(inspect_ctex_bytes(textures[0].read_bytes())["mipmap_count"], 1)
        (self.root / "pack.gd").write_text(
            'extends SceneTree\n'
            'func _initialize() -> void:\n'
            '\tvar packer := PCKPacker.new()\n'
            '\tassert(packer.pck_start("res://actual.pck") == OK)\n'
            f'\tassert(packer.add_file("res://image.ctex", "{textures[0].as_posix()}") == OK)\n'
            '\tassert(packer.add_file("res://image.webp", "res://image.webp") == OK)\n'
            '\tassert(packer.flush() == OK)\n'
            '\tquit(0)\n'
        )
        packed = subprocess.run(
            command + ["--script", "res://pack.gd"], env=environment,
            capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(packed.returncode, 0, packed.stdout + packed.stderr)
        info = inspect_pck_webp_payloads(self.root / "actual.pck")
        self.assertEqual(info["ctex_count"], 1)
        self.assertEqual(info["standalone_webp_count"], 1)
    def test_non_ui_quantization_rejects_exact_path_and_hash_authorization(self) -> None:
        (self.root / "project.godot").write_text("config_version=5\n")
        source = self.root / "assets/terrain/ground.png"
        source.parent.mkdir(parents=True)
        original = png16()
        source.write_bytes(original)
        with self.assertRaises(WebPEncodeError) as caught:
            prepare_webp_project(
                self.root,
                use_cache=False,
                authorized_ui_quantization={
                    "assets/terrain/ground.png": hashlib.sha256(original).hexdigest(),
                },
            )
        self.assertEqual(caught.exception.code, "unsupported_16bit_png_precision")
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse(source.with_suffix(".webp").exists())

    def test_explicit_ui_export_quantizes_16to8_while_generic_non_ui_fails_closed(self) -> None:
        (self.root / "project.godot").write_text("config_version=5\n")
        ui_file = self.root / "assets/ui/onverseWindow.png"
        ui_file.parent.mkdir(parents=True, exist_ok=True)
        raw_16 = png16(3, 1)
        ui_file.write_bytes(raw_16)
        ui_sha = hashlib.sha256(raw_16).hexdigest()

        non_ui_file = self.root / "assets/terrain/ground.png"
        non_ui_file.parent.mkdir(parents=True, exist_ok=True)
        non_ui_file.write_bytes(raw_16)

        # 1. Generic validator fails closed on both 16-bit files
        for p in (ui_file, non_ui_file):
            with self.assertRaises(WebPEncodeError) as caught:
                validate_source_image_for_webp(p)
            self.assertEqual(caught.exception.code, "unsupported_16bit_png_precision")

        # 2. Unauthenticated finalizer fails closed even on UI path when not opted in
        with self.assertRaises(WebPEncodeError) as caught:
            prepare_webp_project(self.root, use_cache=False)
        self.assertEqual(caught.exception.code, "unsupported_16bit_png_precision")

        # 3. Authenticated finalizer with wrong hash fails closed
        with self.assertRaises(WebPEncodeError) as caught:
            prepare_webp_project(
                self.root,
                use_cache=False,
                authorized_ui_quantization={"assets/ui/onverseWindow.png": "0000000000000000000000000000000000000000000000000000000000000000"},
            )
        self.assertEqual(caught.exception.code, "unsupported_16bit_png_precision")

        # 4. Non-UI 16-bit path fails closed even if caller tries to opt in
        with self.assertRaises(WebPEncodeError) as caught:
            prepare_webp_project(
                self.root,
                use_cache=False,
                authorized_ui_quantization={
                    "assets/ui/onverseWindow.png": ui_sha,
                    "assets/terrain/ground.png": hashlib.sha256(raw_16).hexdigest(),
                },
            )
        self.assertEqual(caught.exception.code, "unsupported_16bit_png_precision")
        self.assertEqual(non_ui_file.read_bytes(), raw_16)

        # 5. Authenticated UI finalizer succeeds, persists provenance & metrics, and decodes exact pixels
        non_ui_file.unlink()
        converted = prepare_webp_project(
            self.root,
            use_cache=False,
            authorized_ui_quantization={"assets/ui/onverseWindow.png": ui_sha},
        )
        self.assertEqual(len(converted), 1)
        record = converted[0]
        self.assertEqual(record.path, "assets/ui/onverseWindow.webp")
        self.assertEqual(record.source_sha256, ui_sha)
        self.assertIsNotNone(record.intermediate_sha256)
        metrics = record.quantization_metrics
        assert metrics is not None
        self.assertAlmostEqual(float(metrics["max_normalized_error"]), 128 / 65535, places=14)
        self.assertAlmostEqual(
            float(metrics["rms_normalized_error"]),
            math.sqrt((6 * 128**2 + 2) / 12) / 65535,
            places=14,
        )
        self.assertEqual(metrics["zero_alpha_pixels"], 1)
        self.assertEqual(metrics["transparent_rgb_preserved_non_zero_channels"], 2)
        decoded = subprocess.run(
            ["dwebp", str(self.root / record.path), "-pam", "-o", "-"],
            capture_output=True, timeout=30,
        )
        self.assertEqual(decoded.returncode, 0, decoded.stderr)
        self.assertEqual(
            decoded.stdout.split(b"ENDHDR\n", 1)[1],
            bytes((0, 1, 1, 0, 255, 128, 2, 128, 1, 1, 1, 255)),
        )

        # Check webp-assets.json manifest persistence
        manifest = json.loads((self.root / "webp-assets.json").read_text(encoding="utf-8"))
        entry = manifest["converted"][0]
        self.assertEqual(entry["source_sha256"], ui_sha)
        self.assertEqual(entry["intermediate_sha256"], record.intermediate_sha256)
        self.assertIn("quantization_metrics", entry)


if __name__ == "__main__":
    unittest.main()
