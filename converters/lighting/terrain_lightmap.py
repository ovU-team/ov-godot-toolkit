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
Orientation is the original's rule, read at its addresses: the renderer's texture
coordinate generation (planes written at 0x610528-0x6105ac) maps terrain x to u and
y to v as u = x / (256 * squareSize), v = y / (256 * squareSize), with no offset and
no flip, and the page is a straight copy in row order: the lightmap texture is created by 0x66a720 (called at 0x60e3dc), bound at
0x6104af-0x6104dd and filled by the copy at 0x60e240 (0x66a030 uploads the blended ground texture, not the lightmap). Column therefore
grows with source +x and row with source +y, which is what source_to_page_uv returns
for a block whose corner is at -128 * squareSize.

How the renderer combines the page with the terrain layers is recorded under
"combine": TerrainRender::renderBlock 0x60f260 puts the page on texture unit 1
with a COMBINE MODULATE and RGB scale 2.0 (constant 0x753778) and world-space
object-linear texture coordinates. The shader that does it is
runtime/resources/shaders/source_terrain.gdshader.

Every terrain block owns a page in the original: a world whose cache does not match
its mission is relit and the result saved (0x654550, 0x65b550, 0x657c80). One record
per world: terrain_lightmap.json is written whether the page came from the cache or
from the relight. Status "unavailable" is only for a world whose relight could not run
for a named missing input; it never stands for a neutral ground.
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
    """The record and PNG of the terrain page a matching cache holds (origin "cache")."""
    from converters.lighting.interior_lightmaps import png_rgb
    chunk = terrain_chunk(decoded)
    page = chunk["pages"][0]
    raw = decoded.artifacts[page["rgb_file"]]
    if (page["width"], page["height"]) != (PAGE_SIZE, PAGE_SIZE) or len(raw) != PAGE_SIZE * PAGE_SIZE * 3:
        raise ValueError("terrain page is not 512 x 512 RGB8")
    source = {"origin": "cache", "cache": cache_name, "sha256": cache_sha256, "chunk": chunk["ordinal"], "span": chunk["span"],
              "terrain_file": terrain_file}
    return _document(source, raw, page["rgb_sha256"], square_size), png_rgb(PAGE_SIZE, PAGE_SIZE, expand_page(raw))


def describe_relight(relit, square_size: float, terrain_file: str) -> tuple[dict, bytes]:
    """The record and PNG of a page the original's relight produced for a world with no matching cache (origin "relight").

    `relit` is a terrain_relight.RelightResult; its page holds B, G, R bytes of 5-bit values exactly as a cache's terrain chunk does.
    """
    import hashlib
    from converters.lighting.interior_lightmaps import png_rgb
    raw = relit.page
    if len(raw) != PAGE_SIZE * PAGE_SIZE * 3:
        raise ValueError("terrain page is not 512 x 512 RGB8")
    source = {"origin": "relight", "terrain_file": terrain_file, "generate_level": relit.generate_level, "seconds": round(relit.seconds, 3),
              "relight": relit.inputs,
              "reference": "no matching cache: the original relights and saves (lightScene 0x46d4cb, 0x654550, 0x65b550, 0x657c80)"}
    return _document(source, raw, hashlib.sha256(raw).hexdigest(), square_size), png_rgb(PAGE_SIZE, PAGE_SIZE, expand_page(raw))


def _document(source: dict, raw: bytes, raw_sha256: str, square_size: float) -> dict:
    corner = grid_corner(square_size)
    document = {
        "schema": "ov.terrain-lightmap/v1",
        "source": source,
        "page": {"file": "page.png", "width": PAGE_SIZE, "height": PAGE_SIZE,
                 "raw_channel_max": max(raw), "raw_channel_sha256": raw_sha256,
                 "encoding": "byte = round(c * 255 / 31) for the 5-bit channel value c; c / 31 is the light factor"},
        "mapping": {"square_size": float(square_size), "squares": BLOCK_SQUARES,
                    "source_corner": [corner, corner], "source_extent": BLOCK_SQUARES * float(square_size),
                    "texel_metres": BLOCK_SQUARES * float(square_size) / PAGE_SIZE,
                    "u": "(source_x - corner) / extent", "v": "(source_y - corner) / extent, v = 0 is the first row",
                    "godot": "godot_x = source_x, godot_z = -source_y",
                    "orientation_status": "original rule: texgen u = x / (256 * squareSize), v = y / (256 * squareSize), no offset, no flip (0x610528-0x6105ac); lightmap texture created by 0x66a720 (0x60e3dc), bound 0x6104af-0x6104dd, filled by the straight copy at 0x60e240"},
        "packing": {"reference": "0x657a00 pack, 0x65b8b0 unpack", "bits_per_channel": 5, "word": "B << 11 | G << 6 | R << 1 | 1; page bytes are B, G, R"},
        "status": "available",
        "combine": {"status": "established",
                    "formula": "final = clamp(2 * lightmap * blended ground) in gamma space; lightmap = c / 31 per channel; no sun or ambient on terrain",
                    "reference": "TerrainRender::renderBlock 0x60f260 (unit 1, COMBINE MODULATE, RGB scale constant 0x753778 = 2.0)",
                    "blend_lumel": "the layers are blended against the constant neutral lumel 15 (0x7bdf written at 0x60e31c)",
                    "texgen": "S = x / (256 * squareSize), T = y / (256 * squareSize), repeating, linear filtering (0x610528-0x6105ac)",
                    "shader": "runtime/resources/shaders/source_terrain_unlit.gdshaderinc"},
    }
    return document


def write_page(folder, png: bytes):
    """Write page.png and pin its Godot import to lossless, so every platform decodes the exact 8-bit page.

    The shader samples the page with plain linear filtering, no mip level and no lod bias, so the import
    keeps no mipmaps (mipmaps/generate=false) and never switches to VRAM compression when a 3D material uses it
    (compress/mode=0, detect_3d/compress_to=0). Memory is 512 * 512 * 3 = 786,432 bytes (768 KiB) per world as
    RGB8, O(P) in the P = 262,144 texels; a lossy VRAM import was about 171 KiB with mips.
    """
    from pathlib import Path
    from converters.images.webp_export import write_lossless_webp_import_sidecar
    page = Path(folder) / "page.png"
    page.write_bytes(png)
    return write_lossless_webp_import_sidecar(page, mipmaps=False)


def unavailable(reason: str, cache_name: str | None = None) -> dict:
    """The record of a world whose terrain page could not be produced; `reason` names the missing input.

    The original has no such state (a block always owns a page), so nothing stands in for the page: the consumer must
    report the world as incomplete.
    """
    document = {"schema": "ov.terrain-lightmap/v1", "status": "unavailable", "reason": reason}
    if cache_name:
        document["source"] = {"cache": cache_name}
    return document