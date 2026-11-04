"""Validate source precision and lossless WebP containers."""
from __future__ import annotations

import hashlib
import math
import struct
import zlib
from pathlib import Path
from typing import Any

WEBP_MAX_DIMENSION = 16383
FORBIDDEN_PRECISION_EXTENSIONS = {".hdr", ".exr", ".rf32", ".dds", ".ktx", ".ktx2"}

class WebPEncodeError(ValueError):
    """Explicit codec, precision, dimension, or container verification failure."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.detail = message


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_source_image_for_webp(path: str | Path) -> dict[str, Any]:
    """Inspect source image headers and fail closed on precision or size conflicts."""
    source = Path(path)
    if not source.is_file():
        raise FileNotFoundError(f"source image does not exist: {source}")
    suffix = source.suffix.lower()
    if suffix in FORBIDDEN_PRECISION_EXTENSIONS:
        raise WebPEncodeError(
            "unsupported_hdr_or_float_precision",
            f"high-precision or numeric data format {suffix} cannot be converted to 8-bit WebP: {source.name}",
        )
    raw = source.read_bytes()
    if not raw:
        raise WebPEncodeError("invalid_or_unsupported_image", f"empty image file: {source.name}")
    if raw.startswith((b"#?RADIANCE", b"#?RGBE", b"\x76\x2f\x31\x01")):
        raise WebPEncodeError(
            "unsupported_hdr_or_float_precision",
            f"HDR/EXR float image signature cannot be losslessly stored in 8-bit WebP: {source.name}",
        )
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(raw) < 33 or raw[12:16] != b"IHDR":
            raise WebPEncodeError("invalid_or_unsupported_image", f"truncated PNG header: {source.name}")
        width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack_from(">IIBBBBB", raw, 16)
        if bit_depth > 8:
            raise WebPEncodeError(
                "unsupported_16bit_png_precision",
                f"PNG bit_depth={bit_depth} exceeds lossless 8-bit WebP precision: {source.name}",
            )
        if width <= 0 or height <= 0 or width > WEBP_MAX_DIMENSION or height > WEBP_MAX_DIMENSION:
            raise WebPEncodeError(
                "oversized_webp_dimensions",
                f"PNG dimensions {width}x{height} outside WebP 1..{WEBP_MAX_DIMENSION} limit: {source.name}",
            )
        return {"format": "png", "width": width, "height": height, "bit_depth": bit_depth, "color_type": color_type}
    if raw.startswith(b"\xff\xd8"):
        pos = 2
        width = height = precision = None
        while pos + 4 <= len(raw):
            if raw[pos] != 0xFF:
                pos += 1
                continue
            while pos < len(raw) and raw[pos] == 0xFF:
                pos += 1
            if pos >= len(raw):
                break
            marker = raw[pos]
            pos += 1
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                continue
            if pos + 2 > len(raw):
                break
            seg_len = int.from_bytes(raw[pos : pos + 2], "big")
            if seg_len < 2 or pos + seg_len > len(raw):
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if seg_len < 7:
                    raise WebPEncodeError("invalid_or_unsupported_image", f"truncated JPEG SOF: {source.name}")
                precision = raw[pos + 2]
                height = int.from_bytes(raw[pos + 3 : pos + 5], "big")
                width = int.from_bytes(raw[pos + 5 : pos + 7], "big")
                break
            pos += seg_len
        if width is None or height is None:
            raise WebPEncodeError("invalid_or_unsupported_image", f"JPEG dimensions missing: {source.name}")
        if precision is not None and precision > 8:
            raise WebPEncodeError(
                "unsupported_jpeg_precision",
                f"JPEG sample precision {precision} exceeds 8-bit WebP: {source.name}",
            )
        if width <= 0 or height <= 0 or width > WEBP_MAX_DIMENSION or height > WEBP_MAX_DIMENSION:
            raise WebPEncodeError(
                "oversized_webp_dimensions",
                f"JPEG dimensions {width}x{height} outside WebP 1..{WEBP_MAX_DIMENSION} limit: {source.name}",
            )
        return {"format": "jpeg", "width": width, "height": height, "bit_depth": precision or 8}
    if raw.startswith(b"BM"):
        if len(raw) < 26:
            raise WebPEncodeError("invalid_or_unsupported_image", f"truncated BMP header: {source.name}")
        width = abs(int.from_bytes(raw[18:22], "little", signed=True))
        height = abs(int.from_bytes(raw[22:26], "little", signed=True))
        if width <= 0 or height <= 0 or width > WEBP_MAX_DIMENSION or height > WEBP_MAX_DIMENSION:
            raise WebPEncodeError(
                "oversized_webp_dimensions",
                f"BMP dimensions {width}x{height} outside WebP 1..{WEBP_MAX_DIMENSION} limit: {source.name}",
            )
        return {"format": "bmp", "width": width, "height": height, "bit_depth": 8}
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        info = verify_webp_bytes(raw)
        return {"format": "webp", "width": info["width"], "height": info["height"], "bit_depth": 8}
    if suffix == ".tga" and len(raw) >= 18:
        width = int.from_bytes(raw[12:14], "little")
        height = int.from_bytes(raw[14:16], "little")
        if width <= 0 or height <= 0 or width > WEBP_MAX_DIMENSION or height > WEBP_MAX_DIMENSION:
            raise WebPEncodeError(
                "oversized_webp_dimensions",
                f"TGA dimensions {width}x{height} outside WebP 1..{WEBP_MAX_DIMENSION} limit: {source.name}",
            )
        return {"format": "tga", "width": width, "height": height, "bit_depth": raw[16]}
    raise WebPEncodeError("invalid_or_unsupported_image", f"unrecognized or unsupported image header: {source.name}")


def verify_webp_bytes(data: bytes, *, require_lossless: bool = True) -> dict[str, Any]:
    """Validate RIFF/WEBP container, chunk bounds, and lossless VP8L stream."""
    if len(data) < 20 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise WebPEncodeError("invalid_webp_signature", "missing RIFF/WEBP header")
    riff_size = struct.unpack_from("<I", data, 4)[0]
    if riff_size + 8 != len(data):
        raise WebPEncodeError(
            "invalid_webp_length",
            f"RIFF length {riff_size + 8} does not match byte length {len(data)}",
        )
    pos = 12
    has_vp8l = False
    has_vp8_lossy = False
    width = height = 0
    alpha = False
    chunks: list[str] = []
    while pos < len(data):
        if pos + 8 > len(data):
            raise WebPEncodeError("invalid_webp_chunk", "truncated RIFF chunk header")
        fourcc = data[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", data, pos + 4)[0]
        pos += 8
        if pos + chunk_size > len(data):
            raise WebPEncodeError("invalid_webp_chunk", f"chunk {fourcc!r} exceeds RIFF bounds")
        payload = data[pos : pos + chunk_size]
        chunks.append(fourcc.decode("latin1", errors="replace"))
        if fourcc == b"VP8L":
            if len(payload) < 5 or payload[0] != 0x2F:
                raise WebPEncodeError("invalid_vp8l_header", "VP8L chunk missing 0x2f signature")
            bits = struct.unpack_from("<I", payload, 1)[0]
            vp8l_w = (bits & 0x3FFF) + 1
            vp8l_h = ((bits >> 14) & 0x3FFF) + 1
            vp8l_alpha = bool((bits >> 28) & 1)
            vp8l_ver = (bits >> 29) & 0x7
            if vp8l_ver != 0:
                raise WebPEncodeError("invalid_vp8l_header", f"unsupported VP8L version {vp8l_ver}")
            width = width or vp8l_w
            height = height or vp8l_h
            alpha = alpha or vp8l_alpha
            has_vp8l = True
        elif fourcc == b"VP8X":
            if len(payload) != 10:
                raise WebPEncodeError("invalid_vp8x_header", f"VP8X chunk size {len(payload)} != 10")
            flags = payload[0]
            alpha = alpha or bool(flags & 0x10)
            width = int.from_bytes(payload[4:7], "little") + 1
            height = int.from_bytes(payload[7:10], "little") + 1
        elif fourcc == b"VP8 ":
            has_vp8_lossy = True
        padded = chunk_size + (chunk_size & 1)
        if pos + padded > len(data):
            raise WebPEncodeError("invalid_webp_chunk", f"missing RIFF pad byte after {fourcc!r}")
        pos += padded
    if pos != len(data):
        raise WebPEncodeError("invalid_webp_chunk", "trailing bytes after RIFF chunks")
    if require_lossless and (has_vp8_lossy or not has_vp8l):
        raise WebPEncodeError(
            "non_lossless_webp",
            f"expected lossless VP8L WebP stream, found chunks {chunks}",
        )
    if width <= 0 or height <= 0 or width > WEBP_MAX_DIMENSION or height > WEBP_MAX_DIMENSION:
        raise WebPEncodeError(
            "oversized_webp_dimensions",
            f"WebP dimensions {width}x{height} outside 1..{WEBP_MAX_DIMENSION}",
        )
    return {
        "width": width,
        "height": height,
        "alpha": alpha,
        "lossless": has_vp8l and not has_vp8_lossy,
        "chunks": chunks,
        "bytes": len(data),
    }


def verify_webp_file(path: str | Path, *, require_lossless: bool = True) -> dict[str, Any]:
    return verify_webp_bytes(Path(path).read_bytes(), require_lossless=require_lossless)


def quantize_16to8_png_bytes(raw_bytes: bytes) -> tuple[bytes, dict[str, str | int | float]]:
    """Explicitly quantize 16-bit RGBA PNG bytes to an 8-bit copy preserving unassociated alpha and transparent RGB."""
    pos = 8
    ancillary_chunks: list[tuple[bytes, bytes]] = []
    idat_chunks: list[bytes] = []
    ihdr_info: tuple[int, int, int, int, int] | None = None
    color_interpretation = "sRGB IEC61966-2.1 default"
    while pos < len(raw_bytes):
        if pos + 8 > len(raw_bytes):
            raise WebPEncodeError("invalid_or_unsupported_image", "truncated PNG chunk header")
        length = struct.unpack_from(">I", raw_bytes, pos)[0]
        ctype = raw_bytes[pos + 4 : pos + 8]
        if pos + 12 + length > len(raw_bytes):
            raise WebPEncodeError("invalid_or_unsupported_image", "truncated PNG chunk payload")
        cdata = raw_bytes[pos + 8 : pos + 8 + length]
        if ctype == b"IHDR":
            if len(cdata) < 13:
                raise WebPEncodeError("invalid_or_unsupported_image", "truncated IHDR chunk")
            w, h, bit_depth, color_type, comp, filt, interlace = struct.unpack_from(">IIBBBBB", cdata, 0)
            if bit_depth != 16 or color_type != 6 or interlace != 0:
                raise WebPEncodeError(
                    "unsupported_16bit_png_precision",
                    f"unsupported 16-bit PNG format: depth={bit_depth}, color_type={color_type}, interlace={interlace}",
                )
            ihdr_info = (w, h, comp, filt, interlace)
        elif ctype == b"IDAT":
            idat_chunks.append(cdata)
        elif ctype == b"IEND":
            pass
        elif ctype in (b"iCCP", b"sRGB", b"cHRM", b"gAMA", b"pHYs"):
            ancillary_chunks.append((ctype, cdata))
            if ctype == b"iCCP":
                profile_name = cdata.split(b"\x00", 1)[0].decode("latin1", errors="replace")
                color_interpretation = f"iCCP: {profile_name}"
            elif ctype == b"sRGB" and not color_interpretation.startswith("iCCP"):
                color_interpretation = "sRGB standard chunk"
        pos += 12 + length

    if not ihdr_info:
        raise WebPEncodeError("invalid_or_unsupported_image", "PNG missing IHDR chunk")

    w, h, comp, filt, interlace = ihdr_info
    raw_idat = zlib.decompress(b"".join(idat_chunks))
    bpp_16 = 8
    stride_16 = 1 + w * bpp_16
    expected_decompressed_bytes = h * stride_16
    if len(raw_idat) != expected_decompressed_bytes:
        raise WebPEncodeError("invalid_or_unsupported_image", f"decompressed IDAT size mismatch: {len(raw_idat)} != {expected_decompressed_bytes}")

    def paeth(a: int, b: int, c: int) -> int:
        p = a + b - c
        pa = abs(p - a)
        pb = abs(p - b)
        pc = abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        if pb <= pc:
            return b
        return c

    unfiltered_rows: list[bytearray] = []
    prev_row = bytearray(w * bpp_16)
    for y in range(h):
        row_start = y * stride_16
        filter_type = raw_idat[row_start]
        row_data = bytearray(raw_idat[row_start + 1 : row_start + stride_16])
        if filter_type == 0:
            pass
        elif filter_type == 1:
            for i in range(bpp_16, len(row_data)):
                row_data[i] = (row_data[i] + row_data[i - bpp_16]) & 0xFF
        elif filter_type == 2:
            for i in range(len(row_data)):
                row_data[i] = (row_data[i] + prev_row[i]) & 0xFF
        elif filter_type == 3:
            for i in range(len(row_data)):
                left = row_data[i - bpp_16] if i >= bpp_16 else 0
                row_data[i] = (row_data[i] + ((left + prev_row[i]) >> 1)) & 0xFF
        elif filter_type == 4:
            for i in range(len(row_data)):
                left = row_data[i - bpp_16] if i >= bpp_16 else 0
                up = prev_row[i]
                up_left = prev_row[i - bpp_16] if i >= bpp_16 else 0
                row_data[i] = (row_data[i] + paeth(left, up, up_left)) & 0xFF
        else:
            raise WebPEncodeError("invalid_or_unsupported_image", f"unknown PNG filter type {filter_type}")
        unfiltered_rows.append(row_data)
        prev_row = row_data

    out_8bit_rows: list[bytearray] = []
    max_norm_err = 0.0
    sum_sq_err = 0.0
    total_samples = w * h * 4
    transparent_rgb_preserved_samples = 0
    zero_alpha_samples = 0

    for y in range(h):
        row_16 = unfiltered_rows[y]
        row_8 = bytearray(w * 4)
        for x in range(w):
            alpha_16 = (row_16[(x * 4 + 3) * 2] << 8) | row_16[(x * 4 + 3) * 2 + 1]
            if alpha_16 == 0:
                zero_alpha_samples += 1
            for c in range(4):
                val_16 = (row_16[(x * 4 + c) * 2] << 8) | row_16[(x * 4 + c) * 2 + 1]
                val_8 = (val_16 + 128) // 257
                row_8[x * 4 + c] = val_8
                err = abs(val_16 / 65535.0 - val_8 / 255.0)
                if err > max_norm_err:
                    max_norm_err = err
                sum_sq_err += err * err
                if alpha_16 == 0 and c < 3 and val_8 != 0:
                    transparent_rgb_preserved_samples += 1
        out_8bit_rows.append(row_8)

    rms_norm_err = math.sqrt(sum_sq_err / total_samples)

    raw_8_idat = bytearray()
    for row in out_8bit_rows:
        raw_8_idat.append(0)
        raw_8_idat.extend(row)

    compressed_8 = zlib.compress(bytes(raw_8_idat), 9)

    out_png = bytearray([137, 80, 78, 71, 13, 10, 26, 10])
    ihdr_data = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    ihdr_crc = zlib.crc32(b"IHDR" + ihdr_data)
    out_png.extend(struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", ihdr_crc))

    for ctype, cdata in ancillary_chunks:
        chunk_crc = zlib.crc32(ctype + cdata)
        out_png.extend(struct.pack(">I", len(cdata)) + ctype + cdata + struct.pack(">I", chunk_crc))

    idat_crc = zlib.crc32(b"IDAT" + compressed_8)
    out_png.extend(struct.pack(">I", len(compressed_8)) + b"IDAT" + compressed_8 + struct.pack(">I", idat_crc))

    iend_crc = zlib.crc32(b"IEND")
    out_png.extend(struct.pack(">I", 0) + b"IEND" + struct.pack(">I", iend_crc))

    metrics: dict[str, str | int | float] = {
        "width": w,
        "height": h,
        "bit_depth_in": 16,
        "bit_depth_out": 8,
        "color_type": 6,
        "max_normalized_error": max_norm_err,
        "rms_normalized_error": rms_norm_err,
        "zero_alpha_pixels": zero_alpha_samples,
        "transparent_rgb_preserved_non_zero_channels": transparent_rgb_preserved_samples,
        "rounding_policy": "stored sRGB channel value rounding q=(v+128)//257 unassociated RGBA (no premultiply)",
        "color_interpretation": color_interpretation,
    }
    return bytes(out_png), metrics
