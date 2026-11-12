"""Deterministic binary glTF writer for lightmapped interior meshes.

Godot's OBJ importer cannot carry a second UV set, so interiors that have
original lightmaps ship their visual mesh as a GLB with TEXCOORD_0 (material
texgen) and TEXCOORD_1 (lightmap texgen). Geometry, normals and UVs are the
values `converters.interiors.dif.geometry.build_mesh` already produced; this
module only serialises them.

Winding: Godot front faces are clockwise and Godot's glTF importer swaps the
second and third index of every triangle on import. A Torque-clockwise
triangle (a, b, c) is therefore written as (a, c, b), the same convention the
OBJ path uses (export_dts / export_dif write (a, c, b)).
"""
from __future__ import annotations

import json
import struct

ARRAY_BUFFER = 34962
ELEMENT_ARRAY_BUFFER = 34963
FLOAT = 5126
UNSIGNED_INT = 5125


def _pad4(data: bytes, filler: bytes) -> bytes:
    return data + filler * (-len(data) % 4)


def build_glb(positions, normals, uv, uv2, surfaces, node_name="InteriorMesh") -> bytes:
    """Return GLB bytes.

    `surfaces` is a list of (name, [(a, b, c), ...]) with Torque-clockwise
    triangles indexing the shared vertex arrays. Each surface becomes one
    primitive, so Godot sees one mesh surface per entry in the given order.
    """
    count = len(positions)
    if not (count == len(normals) == len(uv) == len(uv2)) or not count:
        raise ValueError("vertex arrays must be non-empty and equal in length")
    chunks: list[bytes] = []
    views: list[dict] = []
    accessors: list[dict] = []

    def add(data: bytes, target: int) -> int:
        offset = sum(len(c) for c in chunks)
        chunks.append(_pad4(data, b"\0"))
        views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(data), "target": target})
        return len(views) - 1

    def vec(values, components: int, kind: str) -> int:
        flat = [c for v in values for c in v]
        view = add(struct.pack(f"<{len(flat)}f", *flat), ARRAY_BUFFER)
        accessor = {"bufferView": view, "componentType": FLOAT, "count": len(values), "type": kind}
        if kind == "VEC3" and values is positions:
            accessor["min"] = [min(v[i] for v in values) for i in range(3)]
            accessor["max"] = [max(v[i] for v in values) for i in range(3)]
        accessors.append(accessor)
        return len(accessors) - 1

    attributes = {"POSITION": vec(positions, 3, "VEC3"), "NORMAL": vec(normals, 3, "VEC3"),
                  "TEXCOORD_0": vec(uv, 2, "VEC2"), "TEXCOORD_1": vec(uv2, 2, "VEC2")}
    primitives = []
    for _, triangles in surfaces:
        flat = [i for a, b, c in triangles for i in (a, c, b)]
        if not flat or any(i < 0 or i >= count for i in flat):
            raise ValueError("surface has no triangles or an index outside the vertex arrays")
        view = add(struct.pack(f"<{len(flat)}I", *flat), ELEMENT_ARRAY_BUFFER)
        accessors.append({"bufferView": view, "componentType": UNSIGNED_INT, "count": len(flat), "type": "SCALAR"})
        primitives.append({"attributes": dict(attributes), "indices": len(accessors) - 1, "mode": 4})
    binary = b"".join(chunks)
    document = {"asset": {"version": "2.0", "generator": "ov-godot-toolkit interior_glb"},
                "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": node_name, "mesh": 0}],
                "meshes": [{"name": node_name, "primitives": primitives,
                            "extras": {"surface_names": [name for name, _ in surfaces]}}],
                "buffers": [{"byteLength": len(binary)}], "bufferViews": views, "accessors": accessors}
    text = _pad4(json.dumps(document, sort_keys=True, separators=(",", ":")).encode(), b" ")
    total = 12 + 8 + len(text) + 8 + len(binary)
    return (struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(text), b"JSON") + text
            + struct.pack("<I4s", len(binary), b"BIN\0") + binary)
