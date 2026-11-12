"""Authenticated v0 interior lightmap preservation, separate from world export.

2015 cache load uses positional proxy order and per-resource CRC (0x654310).
Mission and cache SHA identities are therefore mandatory: CRC alone cannot
bind repeated instances. PNG deltas restore with byte addition (0x655f50).
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import shutil
import struct
import zlib

from converters.interiors.dif.geometry import build_mesh, hull_shapes, lightmap_uv
from converters.interiors.dif.reader import read_dif_bytes
from converters.lighting.lightmap import LightmapError, Reader, decode_lightmap, read_png, sha256
from converters.terrain.sli007_terrain_materials import parse_world_records

SCHEMA = "ov.interior-lightmaps/v1"


def _fail(message: str) -> None:
    raise LightmapError("GEO-interior-lightmap: " + message)


def _resolve(root: Path, reference: str) -> Path:
    if not isinstance(reference, str) or not reference.startswith("~/"):
        _fail("require explicit ~/ source reference")
    relative = Path(reference[2:])
    if relative.is_absolute() or ".." in relative.parts:
        _fail("source reference escapes root")
    result = (root / relative).resolve(strict=True)
    if not result.is_relative_to(root):
        _fail("source symlink escapes root")
    return result


def png_rgb(width: int, height: int, rgb: bytes) -> bytes:
    """Lossless RGB8 PNG; numeric pixels remain top-first, without transfer tags."""
    if len(rgb) != width * height * 3:
        _fail("RGB byte count disagrees with page dimensions")
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    rows = b"".join(b"\0" + rgb[y * width * 3:(y + 1) * width * 3] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def prepare(lightmap: Path, mission: Path, source_root: Path, reference: str,
            expected_lightmap_sha256: str, expected_mission_sha256: str) -> tuple[dict, dict[str, bytes]]:
    """Validate all ordered bindings before returning any output bytes.

    Supports resource44/interior0, one detail, no alarm or animated lights.
    Geometry is shared by DIF SHA; page artifacts and bindings are per mission
    object identity, never cached only by a repeated resource CRC.
    """
    root = source_root.resolve(strict=True)
    lm_bytes, mission_bytes = lightmap.read_bytes(), mission.read_bytes()
    if sha256(lm_bytes) != expected_lightmap_sha256:
        _fail("lightmap SHA-256 mismatch")
    if sha256(mission_bytes) != expected_mission_sha256:
        _fail("mission SHA-256 mismatch")
    records = [r for r in parse_world_records(mission)["records"] if "interiorFile" in r.get("properties", {})]
    if mission.read_bytes() != mission_bytes:
        _fail("mission changed during parse")
    decoded = decode_lightmap(lm_bytes, lightmap.name)
    chunks = [c for c in decoded.inventory["chunks"] if c["kind"] == "interior"]
    if not records or len(records) != len(chunks):
        _fail("ordered interior count mismatch")
    associations, selected = [], []
    identities = set()
    selected_bytes = None
    for record, chunk in zip(records, chunks, strict=True):
        ref = record["properties"]["interiorFile"]
        data = _resolve(root, ref).read_bytes()
        crc = zlib.crc32(data) ^ 0xffffffff
        if crc != chunk["identity_word"]:
            _fail(f"ordered interior CRC mismatch at chunk {chunk['ordinal']} ({ref})")
        identity = record["object_id"]
        if not identity or identity in identities:
            _fail("ambiguous or missing mission object identity")
        identities.add(identity)
        row = {"chunk": chunk["ordinal"], "object_id": identity, "reference": ref,
               "crc": crc, "sha256": sha256(data), "source_span": record["source_span"]}
        associations.append(row)
        if ref == reference:
            if not record["transform_valid"]:
                _fail("invalid selected instance transform")
            if selected_bytes is not None and data != selected_bytes:
                _fail("selected source changed during association")
            selected_bytes = data
            selected.append((record, chunk, row))
    if not selected:
        _fail("selected DIF has no authenticated mission instance")
    resource = read_dif_bytes(selected_bytes)
    if (len(resource.detail_levels) != 1 or resource.sub_objects or resource.trailing_bytes
            or resource.detail_levels[0].version != 0):
        _fail("unsupported DIF variant: require v0/single detail/exact EOF/no subobjects")
    it = resource.detail_levels[0]
    if (it.detail_level != 0 or it.has_alarm or it.animated_light_count
            or not it.lightmap_count or it.sub_object_count):
        _fail("unsupported interior detail/alarm/animated-light variant")
    if len(it.normal_lightmap_indices) != len(it.surfaces) or len(it.alarm_lightmap_indices) != len(it.surfaces):
        _fail("surface page-index array count mismatch")
    if any(p >= it.lightmap_count for p in it.normal_lightmap_indices) or any(p != 255 for p in it.alarm_lightmap_indices):
        _fail("unsupported or invalid normal/alarm page index")
    bases = []
    for png, span in zip(it.lightmap_pngs, it.lightmap_png_spans, strict=True):
        cursor = Reader(png, "DIF base PNG")
        meta, _, rgb = read_png(cursor)
        cursor.finish()
        bases.append((meta, rgb, span))
    mesh = build_mesh(it, include_lightmaps=True)
    if mesh.invalid_surfaces or not mesh.triangles:
        _fail("invalid or empty interior geometry")
    groups = {}
    for (slot, triangle), (surface, page) in zip(mesh.triangles, mesh.triangle_sources, strict=True):
        group = groups.setdefault((slot, page), {"material_slot": slot, "page": page, "indices": [], "source_surfaces": []})
        group["indices"].extend(triangle)
        group["source_surfaces"].append(surface)
    source_surfaces = []
    for index, surface in enumerate(it.surfaces):
        winding = it.indices[surface.winding_start:surface.winding_start + surface.winding_count]
        source_surfaces.append({"surface": index, "source_span": surface.source_span,
            "material_slot": surface.texture_index, "page": it.normal_lightmap_indices[index],
            "alarm_page": it.alarm_lightmap_indices[index], "packed_texgen": surface.lightmap_texgen,
            "point_indices": winding, "lightmap_uv": [lightmap_uv(it.points[p], surface.lightmap_texgen) for p in winding]})
    artifacts, instances = {}, []
    for record, chunk, row in selected:
        counts, indices = chunk["opaque_words_0c"], chunk["opaque_words_18"]
        if (len(counts) != 1 or counts[0] != len(indices) or len(indices) != len(chunk["pages"])
                or len(set(indices)) != len(indices) or any(i >= len(bases) for i in indices)
                or chunk["alarm_present"] or len(chunk["group_counts"]) != 1
                or chunk["group_counts"][0] != len(it.indices)):
            _fail(f"unsupported detail/page/color-group binding at chunk {chunk['ordinal']}")
        restored = [rgb for _, rgb, _ in bases]
        deltas = {}
        for page_index, page in zip(indices, chunk["pages"], strict=True):
            meta, base, _ = bases[page_index]
            delta = decoded.artifacts[page["rgb_file"]]
            if (page["width"], page["height"]) != (meta["width"], meta["height"]) or len(delta) != len(base):
                _fail("base/delta page dimensions mismatch")
            restored[page_index] = bytes((b + d) & 255 for b, d in zip(base, delta, strict=True))
            deltas[page_index] = {"span": page["span"], "rgb_sha256": page["rgb_sha256"]}
        pages = []
        for index, ((meta, _, span), rgb) in enumerate(zip(bases, restored, strict=True)):
            name = f"pages/{row['object_id']}/page-{index:03d}.png"
            artifacts[name] = png_rgb(meta["width"], meta["height"], rgb)
            pages.append({"page": index, "file": name, "width": meta["width"], "height": meta["height"],
                          "rgb_sha256": sha256(rgb), "png_sha256": sha256(artifacts[name]),
                          "base_span": span, "delta": deltas.get(index)})
        instances.append({**row, "mesh_key": sha256(selected_bytes), "source_transform": record["source_transform"],
                          "transform": record["transform"], "cache_span": chunk["span"], "pages": pages})
    hulls, hull_diagnostics = hull_shapes(it)
    document = {"schema": SCHEMA, "scope": "standalone preservation; no rendering parity claim",
        "sources": {"mission": {"name": mission.name, "sha256": sha256(mission_bytes)},
                    "lightmap": {"name": lightmap.name, "sha256": sha256(lm_bytes)},
                    "dif": {"reference": reference, "sha256": sha256(selected_bytes), "span": [0, len(selected_bytes)]}},
        "ordered_associations": associations, "mesh_key": sha256(selected_bytes),
        "geometry": {"positions": mesh.positions, "normals": mesh.normals, "material_uv": mesh.uvs,
                     "lightmap_uv": mesh.uv2, "vertex_sources": mesh.vertex_sources, "groups": list(groups.values()),
                     "source_surfaces": source_surfaces},
        "material_names": it.material_names, "materials": [],
        "collision": {"hulls": hulls, "diagnostics": hull_diagnostics},
        "base_pages": [{**meta, "span": span} for meta, _, span in bases],
        "page_index_spans": it.lightmap_index_spans, "instances": instances}
    validate(document)
    return document, artifacts


def validate(document: dict) -> None:
    """Check the coupled geometry/binding invariants JSON Schema cannot express."""
    if document.get("schema") != SCHEMA:
        _fail("invalid IR schema")
    geometry = document["geometry"]
    count = len(geometry["positions"])
    if not count or any(len(geometry[name]) != count for name in ("normals", "material_uv", "lightmap_uv", "vertex_sources")):
        _fail("geometry array length mismatch")
    for name, width in (("positions", 3), ("normals", 3), ("material_uv", 2), ("lightmap_uv", 2)):
        if any(len(v) != width or not all(math.isfinite(c) for c in v) for v in geometry[name]):
            _fail("nonfinite or malformed geometry array")
    pages = set(range(len(document["base_pages"])))
    if not pages or not geometry["groups"] or not document["instances"]:
        _fail("empty geometry/page/instance binding")
    source_surfaces = geometry["source_surfaces"]
    group_keys = set()
    for group in geometry["groups"]:
        if (group["page"] not in pages or len(group["indices"]) % 3
                or len(group["indices"]) != 3 * len(group["source_surfaces"])
                or any(i < 0 or i >= count for i in group["indices"])):
            _fail("invalid material/page surface group")
        key = (group["material_slot"], group["page"])
        if key in group_keys or not 0 <= key[0] < len(document["material_names"]):
            _fail("invalid or duplicate material/page binding")
        group_keys.add(key)
        for triangle_index, surface_index in enumerate(group["source_surfaces"]):
            if not 0 <= surface_index < len(source_surfaces):
                _fail("source surface out of range")
            surface = source_surfaces[surface_index]
            if (surface["material_slot"], surface["page"]) != key:
                _fail("triangle material/page disagrees with source surface")
            for vertex in group["indices"][3 * triangle_index:3 * triangle_index + 3]:
                if geometry["vertex_sources"][vertex][0] != surface_index:
                    _fail("triangle vertex disagrees with source surface")
    identities = set()
    for instance in document["instances"]:
        if instance["object_id"] in identities or instance["mesh_key"] != document["mesh_key"]:
            _fail("ambiguous instance/shared geometry binding")
        identities.add(instance["object_id"])
        if {p["page"] for p in instance["pages"]} != pages or len(instance["pages"]) != len(pages):
            _fail("incomplete instance page bindings")


def convert(lightmap: Path, mission: Path, source_root: Path, reference: str, output: Path,
            expected_lightmap_sha256: str, expected_mission_sha256: str) -> dict:
    """Publish a new standalone directory only after authenticated preparation.

    Material lookup/resources and hull extraction reuse the unchanged DIF
    converter policies. Any failure removes only this newly created directory.
    """
    from converters.packages.sli008_static_assets import _discover_textures, _interior_material
    output = output.absolute()
    if output.exists() or output.is_symlink():
        _fail("output already exists")
    resolved = output.resolve()
    root = source_root.resolve(strict=True)
    if resolved.is_relative_to(root) or any(resolved == p.resolve() or resolved in p.resolve().parents for p in (lightmap, mission)):
        _fail("output overlaps source inputs")
    document, artifacts = prepare(lightmap, mission, root, reference, expected_lightmap_sha256, expected_mission_sha256)
    output.mkdir(parents=False, exist_ok=False)
    try:
        for name, payload in artifacts.items():
            target = output / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(payload)
        texture_index = _discover_textures(root)
        path = _resolve(root, reference)
        slots = {g["material_slot"] for g in document["geometry"]["groups"]}
        for slot, name in enumerate(document["material_names"]):
            material, blockers = _interior_material(slot, name, path, output, output, texture_index, slot in slots)
            if blockers:
                _fail(f"existing material conversion blocked: {blockers}")
            document["materials"].append(material)
        validate(document)
        (output / "interior-lightmaps.json").write_text(json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n")
    except BaseException:
        shutil.rmtree(output)
        raise
    return document
