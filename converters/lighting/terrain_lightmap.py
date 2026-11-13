"""Terrain lightmap page from the original lighting cache, emitted as data (UNB-057).

The cache's terrain chunk holds one 512 x 512 page. Each byte is a 5-bit
channel value 0..31. Byte 0 is BLUE, byte 1 green, byte 2 red: 2015 packs the
16-bit word as B << 11 | G << 6 | R << 1 | 1 (0x657a00 scales by 31, adds 0.5,
shifts by 11, 6 and 1 and sets bit 0; TerrainChunk::write 0x65b9c0, the cache
reader unpacks the same word, 0x65b8b0) and GL expands a 5-bit channel c to
c / 31. The page is therefore written as 8-bit RGB (bytes swapped from the
cache's B, G, R order) with byte = round(c * 255 / 31), which is exactly
invertible.

The page covers the whole 256 x 256 square terrain block (two texels per
square). Its source-space corner is -128 * squareSize on both axes, the same
centred origin the terrain converter uses (TerrainBlock::onAdd 0x08370e3c).
Orientation (row index grows with source +y, column with source +x) was chosen
as the best of the 8 axis flips against the placed objects, not read from an
address; the data file says so.

This module only emits data. How the renderer combines the page with the
terrain layers is NOT established here.
"""
from __future__ import annotations

PAGE_SIZE = 512
BLOCK_SQUARES = 256


def expand5(value: int) -> int:
    """5-bit channel value to the 8-bit byte GL would produce (c / 31 of full scale)."""
    if not 0 <= value <= 31:
        raise ValueError("terrain lightmap channel outside 0..31")
    return (value * 255 + 15) // 31


def expand_page(bgr: bytes) -> bytes:
    """Cache bytes (B, G, R per texel) to an 8-bit RGB page."""
    if len(bgr) % 3:
        raise ValueError("terrain page length is not a multiple of three")
    out = bytearray(len(bgr))
    out[0::3] = bytes(expand5(v) for v in bgr[2::3])
    out[1::3] = bytes(expand5(v) for v in bgr[1::3])
    out[2::3] = bytes(expand5(v) for v in bgr[0::3])
    return bytes(out)


def grid_corner(square_size: float) -> float:
    return -(BLOCK_SQUARES // 2) * float(square_size)


def source_to_page_uv(x: float, y: float, square_size: float) -> tuple[float, float]:
    """Source (Torque) x, y in metres to page (u, v) in 0..1; v = 0 is the first row."""
    corner = grid_corner(square_size)
    extent = BLOCK_SQUARES * float(square_size)
    return ((x - corner) / extent, (y - corner) / extent)


def terrain_chunk(decoded) -> dict:
    chunks = [c for c in decoded.inventory["chunks"] if c["kind"] == "terrain"]
    if len(chunks) != 1:
        raise ValueError("cache has no single terrain chunk")
    return chunks[0]


def describe(decoded, cache_name: str, cache_sha256: str, square_size: float, terrain_file: str) -> tuple[dict, bytes]:
    from converters.lighting.interior_lightmaps import png_rgb
    chunk = terrain_chunk(decoded)
    page = chunk["pages"][0]
    raw = decoded.artifacts[page["rgb_file"]]
    if (page["width"], page["height"]) != (PAGE_SIZE, PAGE_SIZE) or len(raw) != PAGE_SIZE * PAGE_SIZE * 3:
        raise ValueError("terrain page is not 512 x 512 RGB8")
    corner = grid_corner(square_size)
    document = {
        "schema": "ov.terrain-lightmap/v1",
        "source": {"cache": cache_name, "sha256": cache_sha256, "chunk": chunk["ordinal"], "span": chunk["span"],
                   "terrain_file": terrain_file},
        "page": {"file": "page.png", "width": PAGE_SIZE, "height": PAGE_SIZE,
                 "raw_channel_max": max(raw), "raw_channel_sha256": page["rgb_sha256"],
                 "encoding": "byte = round(c * 255 / 31) for the 5-bit channel value c; c / 31 is the light factor"},
        "mapping": {"square_size": float(square_size), "squares": BLOCK_SQUARES,
                    "source_corner": [corner, corner], "source_extent": BLOCK_SQUARES * float(square_size),
                    "texel_metres": BLOCK_SQUARES * float(square_size) / PAGE_SIZE,
                    "u": "(source_x - corner) / extent", "v": "(source_y - corner) / extent, v = 0 is the first row",
                    "godot": "godot_x = source_x, godot_z = -source_y",
                    "orientation_status": "empirical: best of 8 axis flips against placed objects; not read from an address"},
        "packing": {"reference": "0x657a00 pack, 0x65b8b0 unpack", "bits_per_channel": 5, "word": "B << 11 | G << 6 | R << 1 | 1; page bytes are B, G, R"},
        "combine": {"status": "not established", "note": "how the renderer applies the page to terrain layers has no cited address yet"},
    }
    return document, png_rgb(PAGE_SIZE, PAGE_SIZE, expand_page(raw))
