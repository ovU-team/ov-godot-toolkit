"""Verify every raster payload in unencrypted Godot CTEX and PCK containers."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Any

from converters.images.webp_codec import WebPEncodeError, _sha256_bytes, verify_webp_bytes
from converters.content_names import AVATAR_FOLDER, TERRAIN, WORLD, layer_of_name

CTEX_MAGIC = b"GST2"
CTEX_VERSION = 1
CTEX_DATA_FORMAT_WEBP = 2
PCK_MAGIC = b"GDPC"
RASTER_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".tga", ".webp", ".gif", ".hdr", ".exr", ".dds", ".ktx", ".ktx2"}


def _zstd_decompress(data: bytes) -> bytes:
    """Decode transport/resource blocks without depending on the world compiler."""
    try:
        from compression import zstd
    except ImportError:
        executable = shutil.which("zstd")
        if executable is None:
            raise WebPEncodeError("missing_zstd", "Zstandard support is required to read transport blocks") from None
        return subprocess.run([executable, "-q", "-d", "-c"], input=data, stdout=subprocess.PIPE, check=True).stdout
    return zstd.decompress(data)


def inspect_binary_resource(data: bytes, path: str) -> dict[str, Any]:
    """Expand Godot block compression before checking embedded image storage.

    FileAccessCompressed stores mode/block-size/decoded-size and a size table.
    Raw Image resources cannot preserve their storage contract as WebP; reject
    them rather than converting their precision or certifying opaque bytes.
    """
    decoded = data
    if data[:4] == b"RSCC":
        if len(data) < 20:
            raise WebPEncodeError("invalid_resource_compression", path)
        mode, block_size, total = struct.unpack_from("<III", data, 4)
        if not block_size or total > 256 * 1024 * 1024:
            raise WebPEncodeError("invalid_resource_compression", path)
        count = total // block_size + 1
        pos = 16 + count * 4
        if pos > len(data):
            raise WebPEncodeError("invalid_resource_compression", path)
        blocks: list[bytes] = []
        for index in range(count):
            size = struct.unpack_from("<I", data, 16 + index * 4)[0]
            if pos + size > len(data) - 4:
                raise WebPEncodeError("invalid_resource_compression", path)
            compressed = data[pos:pos + size]
            pos += size
            match mode:
                case 1:
                    block = zlib.decompress(compressed)
                case 2:
                    block = _zstd_decompress(compressed)
                case 3:
                    block = zlib.decompress(compressed, 31)
                case _:
                    raise WebPEncodeError("unsupported_resource_compression", f"{path}: mode={mode}")
            expected = min(block_size, total - index * block_size)
            if len(block) != expected:
                raise WebPEncodeError("invalid_resource_compression", path)
            blocks.append(block)
        if pos + 4 != len(data) or data[pos:] != b"RSCC":
            raise WebPEncodeError("invalid_resource_compression", path)
        decoded = b"".join(blocks)
    elif data[:4] != b"RSRC":
        raise WebPEncodeError("unknown_binary_resource", path)
    for name in (b"Image", b"ImageTexture", b"PortableCompressedTexture2D"):
        if any(struct.pack(order + "I", len(name) + 1) + name + b"\0" in decoded for order in ("<", ">")):
            raise WebPEncodeError("embedded_image_storage_conflict", f"{path}: {name.decode()} requires explicit WebP serialization")
    if b"\x89PNG\r\n\x1a\n" in decoded or b"\xff\xd8\xff" in decoded:
        raise WebPEncodeError("embedded_non_webp_image", path)
    return {"path": path, "decoded_bytes": len(decoded), "decoded_sha256": _sha256_bytes(decoded)}


def inspect_ctex_bytes(data: bytes, path: str = "") -> dict[str, Any]:
    """Verify a Godot 4 GST2 .ctex container holds lossless WebP mips only."""
    if len(data) < 56 or data[:4] != CTEX_MAGIC:
        raise WebPEncodeError("invalid_ctex_header", f"missing GST2 header: {path}")
    version, width, height, flags, mipmap_limit = struct.unpack_from("<IIIII", data, 4)
    if version != CTEX_VERSION:
        raise WebPEncodeError("invalid_ctex_version", f"unsupported GST2 version {version}: {path}")
    data_format = struct.unpack_from("<I", data, 36)[0]
    tw, th = struct.unpack_from("<HH", data, 40)
    mipmaps = struct.unpack_from("<I", data, 44)[0]
    image_format = struct.unpack_from("<I", data, 48)[0]
    if data_format != CTEX_DATA_FORMAT_WEBP:
        raise WebPEncodeError(
            "non_webp_ctex_payload",
            f"CTEX {path} uses data_format={data_format} (image_format={image_format}), expected DATA_FORMAT_WEBP (2)",
        )
    if not 0 < width <= 16383 or not 0 < height <= 16383 or image_format >= 8:
        raise WebPEncodeError("unsupported_ctex_precision_or_dimensions", f"{path}: {width}x{height}, image_format={image_format}")
    pos = 52
    mip_records: list[dict[str, Any]] = []
    for mip_index in range(mipmaps + 1):
        if pos + 4 > len(data):
            raise WebPEncodeError("truncated_ctex_mip", f"truncated mip {mip_index} length in {path}")
        mip_size = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if mip_size <= 0 or pos + mip_size > len(data):
            raise WebPEncodeError("truncated_ctex_mip", f"mip {mip_index} size {mip_size} out of bounds in {path}")
        mip_payload = data[pos : pos + mip_size]
        pos += mip_size
        mip_info = verify_webp_bytes(mip_payload, require_lossless=True)
        expected_size = (max(1, tw >> mip_index), max(1, th >> mip_index))
        if (mip_info["width"], mip_info["height"]) != expected_size:
            raise WebPEncodeError("invalid_ctex_mip_dimensions", f"{path}: mip {mip_index}")
        mip_records.append({"mip": mip_index, **mip_info})
    if pos != len(data):
        raise WebPEncodeError("ctex_trailing_bytes", f"CTEX {path} has {len(data) - pos} trailing bytes")
    return {
        "path": path,
        "width": width,
        "height": height,
        "texture_width": tw,
        "texture_height": th,
        "flags": flags,
        "mipmap_limit": mipmap_limit,
        "data_format": data_format,
        "image_format": image_format,
        "mipmap_count": mipmaps + 1,
        "mips": mip_records,
        "bytes": len(data),
    }


def inspect_pck_webp_payloads(pck_path: str | Path, *, require_webp: bool = True) -> dict[str, Any]:
    """Inspect a Godot PCK archive and verify all raster/CTEX image payloads are lossless WebP."""
    path = Path(pck_path)
    data = path.read_bytes()
    if len(data) < 100 or data[:4] != PCK_MAGIC:
        raise WebPEncodeError("invalid_pck_header", f"missing GDPC magic: {path}")
    pack_version, maj, mn, patch, flags, file_base = struct.unpack_from("<IIIIIQ", data, 4)
    if pack_version not in (2, 3, 4) or flags & ~2:
        raise WebPEncodeError("unsupported_pck_format", f"version={pack_version}, flags={flags}")
    if pack_version >= 3:
        dir_offset = struct.unpack_from("<Q", data, 32)[0]
    else:
        dir_offset = 96
    if dir_offset + 4 > len(data):
        raise WebPEncodeError("invalid_pck_directory", f"directory offset {dir_offset} out of bounds: {path}")
    entry_count = struct.unpack_from("<I", data, dir_offset)[0]
    if entry_count > 100000 or entry_count * 40 > len(data) - dir_offset:
        raise WebPEncodeError("invalid_pck_directory", f"entry count {entry_count}: {path}")
    pos = dir_offset + 4
    ctex_count = 0
    ctex_mip_count = 0
    standalone_webp_count = 0
    rf32_count = 0
    non_webp_violations: list[dict[str, Any]] = []
    entries_summary: list[dict[str, Any]] = []
    codec_counts: dict[str, int] = {}
    binary_resources: list[str] = []
    paths: set[str] = set()
    image_entries: list[dict[str, Any]] = []
    imported_families: dict[str, str] = {}

    def family(name: str) -> str:
        layer = layer_of_name(name)
        if layer == TERRAIN:
            return "terrain"
        if layer == WORLD:
            return "liquids" if "/liquids/" in name else "static"
        if f"{AVATAR_FOLDER}/" in name:
            return "avatar"
        if "/ui/" in name or "legacy_ui/" in name or "travel_directory/" in name or "product-assets/" in name:
            return "ui"
        return "other"

    for _ in range(entry_count):
        if pos + 4 > len(data):
            raise WebPEncodeError("invalid_pck_directory", f"truncated entry path length in {path}")
        plen = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if pos + plen + 36 > len(data):
            raise WebPEncodeError("invalid_pck_directory", f"truncated entry header in {path}")
        entry_path = data[pos : pos + plen].rstrip(b"\x00").decode("utf-8", errors="strict")
        if plen < 1 or entry_path in paths:
            raise WebPEncodeError("invalid_pck_directory", entry_path)
        paths.add(entry_path)
        pos += plen
        offset, size = struct.unpack_from("<QQ", data, pos)
        pos += 16
        md5 = data[pos : pos + 16].hex()
        pos += 16
        entry_flags = struct.unpack_from("<I", data, pos)[0]
        pos += 4
        if entry_flags:
            raise WebPEncodeError("unsupported_pck_entry", f"{entry_path}: flags={entry_flags}")
        abs_offset = file_base + offset
        payload_limit = dir_offset if pack_version >= 3 else len(data)
        if abs_offset < file_base or abs_offset + size > payload_limit:
            raise WebPEncodeError("invalid_pck_entry_bounds", f"entry {entry_path} exceeds PCK size")
        payload = data[abs_offset : abs_offset + size]
        if hashlib.md5(payload).hexdigest() != md5:
            raise WebPEncodeError("pck_entry_checksum_mismatch", entry_path)
        ext = Path(entry_path).suffix.lower()
        if ext == ".import":
            for imported in re.findall(r'(?m)^path(?:\.[^=]+)?="res://([^"]+)"', payload.decode("utf-8")):
                imported_families[imported] = family(entry_path)
        if ext == ".rf32":
            if size == 0 or size % 4 != 0:
                raise WebPEncodeError("invalid_rf32_data", f"numeric .rf32 entry {entry_path} size {size} not float32-aligned")
            rf32_count += 1
            continue
        if ext == ".ctex":
            codec = (f"ctex:format-{struct.unpack_from('<I', payload, 36)[0]}:image-{struct.unpack_from('<I', payload, 48)[0]}"
                     if len(payload) >= 52 else "ctex:invalid")
            codec_counts[codec] = codec_counts.get(codec, 0) + 1
            image_entries.append({"path": entry_path, "codec": codec, "bytes": size})
            try:
                ctex_info = inspect_ctex_bytes(payload, entry_path)
                ctex_count += 1
                ctex_mip_count += ctex_info["mipmap_count"]
            except WebPEncodeError as exc:
                non_webp_violations.append({"path": entry_path, "kind": "ctex", "error": str(exc)})
            continue
        if payload[:4] in {b"RSRC", b"RSCC"}:
            try:
                inspect_binary_resource(payload, entry_path)
            except WebPEncodeError as exc:
                binary_resources.append(entry_path)
                non_webp_violations.append({"path": entry_path, "kind": "binary_resource", "error": str(exc)})
        is_png_magic = payload.startswith(b"\x89PNG\r\n\x1a\n")
        is_jpg_magic = payload.startswith(b"\xff\xd8\xff")
        is_hdr_magic = payload.startswith((b"#?RADIANCE", b"#?RGBE", b"\x76\x2f\x31\x01", b"DDS "))
        is_bmp_magic = payload.startswith(b"BM") and ext == ".bmp"
        is_webp_magic = len(payload) >= 12 and payload[:4] == b"RIFF" and payload[8:12] == b"WEBP"
        if ext in RASTER_EXTENSIONS or is_png_magic or is_jpg_magic or is_bmp_magic or is_webp_magic or is_hdr_magic:
            codec = "webp" if is_webp_magic else "png" if is_png_magic else "jpeg" if is_jpg_magic else "other-raster"
            codec_counts[codec] = codec_counts.get(codec, 0) + 1
            image_entries.append({"path": entry_path, "codec": codec, "bytes": size})
            if ext != ".webp" or not is_webp_magic:
                non_webp_violations.append(
                    {
                        "path": entry_path,
                        "kind": "standalone_raster",
                        "extension": ext,
                        "magic_hex": payload[:8].hex(),
                    }
                )
                continue
            try:
                webp_info = verify_webp_bytes(payload, require_lossless=True)
                standalone_webp_count += 1
                entries_summary.append({"path": entry_path, "md5": md5, "flags": entry_flags, **webp_info})
            except WebPEncodeError as exc:
                non_webp_violations.append({"path": entry_path, "kind": "standalone_webp", "error": str(exc)})
    if non_webp_violations and require_webp:
        raise WebPEncodeError("pck_non_webp_payloads", json.dumps(non_webp_violations[:10]))
    family_codecs: dict[str, dict[str, int]] = {}
    for entry in image_entries:
        name = entry["path"].removeprefix("res://")
        label = imported_families.get(name, family(name))
        counts = family_codecs.setdefault(label, {})
        counts[entry["codec"]] = counts.get(entry["codec"], 0) + 1
    return {
        "pck_path": str(path),
        "pck_sha256": _sha256_bytes(data),
        "pck_bytes": len(data),
        "pack_version": pack_version,
        "engine_version": f"{maj}.{mn}.{patch}",
        "entry_count": entry_count,
        "ctex_count": ctex_count,
        "ctex_mip_count": ctex_mip_count,
        "standalone_webp_count": standalone_webp_count,
        "rf32_numeric_count": rf32_count,
        "non_webp_violations": non_webp_violations,
        "codec_counts": codec_counts,
        "opaque_binary_resources": binary_resources,
        "family_codecs": family_codecs,
    }
