"""Lightmapped visual mesh for one DIF detail level (UNB-057).

Pure of any mission or lighting cache: it uses only the base lightmap pages
stored in the DIF itself, which is what the 2015 client binds when no cached
per-instance page exists (Interior pages are read per detail at 0x58f9b0 and
uploaded at 0x59b780; see UNB-057 evidence). Per-instance cache pages are a
separate step.
"""
from __future__ import annotations

from pathlib import Path

from converters.interiors.dif.geometry import MeshData, build_mesh
from converters.interiors.dif.reader import Interior
from converters.lighting.interior_glb import build_glb
from converters.lighting.lightmap import LightmapError, Reader, read_png

SHADER_RESOURCE = "res://addons/ov_toolkit/resources/shaders/original_interior_lightmap.gdshader"
MESH_NAME = "InteriorMesh"


class LightmapUnsupported(ValueError):
    """The DIF's lighting data is outside the proven variant; keep the legacy path."""


def _png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    from converters.lighting.interior_lightmaps import png_rgb
    return png_rgb(width, height, rgb)


def decode_pages(it: Interior) -> list[tuple[int, int, bytes]]:
    """Decode every stored base page to (width, height, top-first RGB8)."""
    pages = []
    for index, png in enumerate(it.lightmap_pngs):
        try:
            reader = Reader(png, f"DIF lightmap page {index}")
            meta, _, rgb = read_png(reader)
            reader.finish()
        except LightmapError as exc:
            raise LightmapUnsupported(f"page {index}: {exc}") from exc
        pages.append((meta["width"], meta["height"], rgb))
    return pages


def check_supported(it: Interior) -> None:
    if not it.lightmap_count or len(it.lightmap_pngs) != it.lightmap_count:
        raise LightmapUnsupported("no stored lightmap pages")
    if it.has_alarm or it.animated_light_count:
        raise LightmapUnsupported("alarm or animated light state is not converted")
    if len(it.normal_lightmap_indices) != len(it.surfaces):
        raise LightmapUnsupported("per-surface page index count differs from surface count")
    if any(p >= it.lightmap_count for p in it.normal_lightmap_indices):
        raise LightmapUnsupported("surface page index outside the stored pages")


def build_visual(it: Interior) -> tuple[MeshData, list[tuple[int, int]], dict]:
    """Return (mesh with UV2, ordered (material slot, page) groups, page facts)."""
    check_supported(it)
    try:
        mesh = build_mesh(it, include_lightmaps=True)
    except ValueError as exc:
        raise LightmapUnsupported(str(exc)) from exc
    order: list[tuple[int, int]] = []
    for (slot, _), (_, page) in zip(mesh.triangles, mesh.triangle_sources, strict=True):
        if (slot, page) not in order:
            order.append((slot, page))
    return mesh, order, {"page_count": it.lightmap_count}


def write_visual(it: Interior, out_dir: Path) -> dict:
    """Write lightmaps/page_NNN.png and mesh_lightmapped.glb under `out_dir`."""
    mesh, order, _ = build_visual(it)
    pages = decode_pages(it)
    (out_dir / "lightmaps").mkdir(parents=True, exist_ok=True)
    page_files = []
    for index, (width, height, rgb) in enumerate(pages):
        name = f"lightmaps/page_{index:03d}.png"
        (out_dir / name).write_bytes(_png_rgb(width, height, rgb))
        page_files.append({"page": index, "file": name, "width": width, "height": height})
    surfaces = []
    for slot, page in order:
        triangles = [t for (s, t), (_, p) in zip(mesh.triangles, mesh.triangle_sources, strict=True)
                     if s == slot and p == page]
        surfaces.append((f"material_{slot}_page_{page}", triangles))
    glb = build_glb(mesh.positions, mesh.normals, mesh.uvs, mesh.uv2, surfaces, MESH_NAME)
    (out_dir / "mesh_lightmapped.glb").write_bytes(glb)
    return {"glb": "mesh_lightmapped.glb", "groups": [{"material_slot": s, "page": p} for s, p in order],
            "pages": page_files, "uv2": "2015 packed lightmap texgen (0x5947d0/0x5a6260), float32, no V flip"}


def write_glb_import_sidecar(path: Path) -> None:
    """Keep UV2 and positions at full precision on import."""
    path.with_name(path.name + ".import").write_text(
        "[remap]\n\nimporter=\"scene\"\nimporter_version=1\ntype=\"PackedScene\"\n\n[params]\n\n"
        "nodes/root_type=\"\"\nnodes/apply_root_scale=true\nnodes/root_scale=1.0\n"
        "meshes/ensure_tangents=false\nmeshes/generate_lods=false\nmeshes/create_shadow_meshes=false\n"
        "meshes/light_baking=0\nmeshes/force_disable_compression=true\n"
        "gltf/naming_version=2\nimport_script/path=\"\"\n", encoding="utf-8")


def lightmap_material_text(shader_ref: str, material_texture: str, lightmap_texture: str) -> str:
    return "\n".join([
        '[gd_resource type="ShaderMaterial" load_steps=4 format=3]', '',
        f'[ext_resource type="Shader" path="{shader_ref}" id="1"]',
        f'[ext_resource type="Texture2D" path="{material_texture}" id="2"]',
        f'[ext_resource type="Texture2D" path="{lightmap_texture}" id="3"]', '',
        '[resource]', 'shader = ExtResource("1")',
        'shader_parameter/material_texture = ExtResource("2")',
        'shader_parameter/lightmap_texture = ExtResource("3")', ''])


def restore_instance_pages(details: list[Interior], chunk: dict, artifacts: dict[str, bytes]) -> list[tuple[int, int, bytes]]:
    """Per-instance pages of detail 0 from one decoded cache chunk (2015 restore 0x655f50).

    The cache stores, for each detail level, the changed pages as RGB
    differences from that detail's base page: `opaque_words_0c[d]` is how many
    pages detail d changed and `opaque_words_18` holds their base-page indices,
    detail after detail, matching the chunk's pages in order (measured on the
    shipped Volcano_Island cache, 119 of 119 chunks). Restore adds the bytes
    modulo 256 over the whole image before any sampling. Pages a detail does
    not list keep their base bytes. Alarm state is not supported.
    """
    counts, indices = chunk["opaque_words_0c"], chunk["opaque_words_18"]
    if (len(counts) != len(details) or sum(counts) != len(indices) or len(indices) != len(chunk["pages"])
            or chunk["alarm_present"]):
        raise LightmapUnsupported("cache chunk page binding does not match the DIF's detail levels")
    first, result = 0, None
    for detail, count in zip(details, counts, strict=True):
        base = decode_pages(detail)
        mine = indices[first:first + count]
        if len(set(mine)) != len(mine) or any(i >= len(base) for i in mine):
            raise LightmapUnsupported("cache page index outside the detail's base pages")
        restored = [rgb for _, _, rgb in base]
        for page_index, page in zip(mine, chunk["pages"][first:first + count], strict=True):
            width, height, original = base[page_index]
            delta = artifacts[page["rgb_file"]]
            if (page["width"], page["height"]) != (width, height) or len(delta) != len(original):
                raise LightmapUnsupported("cache page size differs from the DIF base page")
            restored[page_index] = bytes((b + d) & 255 for b, d in zip(original, delta, strict=True))
        if result is None:
            result = [(w, h, rgb) for (w, h, _), rgb in zip(base, restored, strict=True)]
        first += count
    return result


def bind_cache(lightmap: bytes, expected_sha256: str, ordered_interiors: list[tuple[str, bytes]]):
    """Authenticate a lighting cache against the ordered interior placements.

    `ordered_interiors` is [(object_id, DIF bytes)] in mission order. The 2015
    loader (0x654310) pairs chunks by position and checks each resource CRC
    (0x6543c0..0x6543e7); the CRC alone cannot bind repeated instances, so the
    cache SHA-256, the count and every CRC must all agree or nothing binds.
    Returns {object_id: chunk} and the decoded cache.
    """
    import zlib
    from converters.lighting.lightmap import decode_lightmap, sha256
    if sha256(lightmap) != expected_sha256:
        raise LightmapError("lighting cache SHA-256 differs from the expected value")
    decoded = decode_lightmap(lightmap)
    chunks = [c for c in decoded.inventory["chunks"] if c["kind"] == "interior"]
    if len(chunks) != len(ordered_interiors):
        raise LightmapError(f"cache has {len(chunks)} interior chunks, mission has {len(ordered_interiors)}")
    bound = {}
    for (object_id, data), chunk in zip(ordered_interiors, chunks, strict=True):
        if zlib.crc32(data) ^ 0xffffffff != chunk["identity_word"]:
            raise LightmapError(f"ordered interior CRC mismatch at chunk {chunk['ordinal']}")
        if object_id in bound:
            raise LightmapError("duplicate mission object identity")
        bound[object_id] = chunk
    return bound, decoded
