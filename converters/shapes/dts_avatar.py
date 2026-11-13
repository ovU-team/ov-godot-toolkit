#!/usr/bin/env python3
"""Convert one Torque DTS body shape to deterministic static bind-pose mesh JSON."""
from __future__ import annotations
import argparse
import hashlib
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from converters.dtslib_loader import require_dtslib  # noqa: E402
require_dtslib()
from dtslib import PRIM_FAN, PRIM_STRIP, PRIM_TYPE_MASK, read_shape_file  # noqa: E402


def _primitive_surfaces(mesh) -> list[dict]:
    surfaces: list[dict] = []
    for primitive in mesh.primitives:
        start = int(primitive.start)
        count = int(primitive.num_elements)
        source = mesh.indices[start:start + count]
        kind = int(primitive.mat_index) & PRIM_TYPE_MASK
        output: list[int] = []
        if kind == PRIM_STRIP:
            for i in range(len(source) - 2):
                a, b, c = source[i], source[i + 1], source[i + 2]
                if i & 1:
                    a, b = b, a
                if a != b and b != c and a != c:
                    output.extend((a, b, c))
        elif kind == PRIM_FAN:
            for i in range(1, len(source) - 1):
                output.extend((source[0], source[i], source[i + 1]))
        else:
            if len(source) % 3:
                raise ValueError("triangle primitive has non-multiple-of-three index count")
            output.extend(source)
        if any(index < 0 or index >= len(mesh.initial_verts) for index in output):
            raise ValueError("DTS primitive references a vertex outside the selected mesh")
        material_index = int(primitive.mat_index) & 0x0FFFFFFF
        surfaces.append({"material_index": material_index, "indices": output})
    return surfaces


def convert_avatar(source: str | Path, output: str | Path) -> dict:
    source_path = Path(source)
    shape = read_shape_file(source_path)
    if shape.source_version is None or not shape.details or not shape.objects:
        raise ValueError("DTS shape has no supported detail or object table")
    highest_lod = max(range(len(shape.details)), key=lambda index: shape.details[index].size)
    detail = shape.details[highest_lod]
    # Each DTS Object stores mesh variants from highest to lower detail in a
    # contiguous range. Select the first mesh for every object for the static LOD.
    meshes = []
    for object_index, obj in enumerate(shape.objects):
        mesh_index = int(obj.start_mesh_index)
        if obj.num_meshes <= 0 or mesh_index < 0 or mesh_index >= len(shape.meshes):
            continue
        mesh = shape.meshes[mesh_index]
        if mesh is None:
            continue
        if mesh.mesh_type != 1:
            raise ValueError(f"unsupported representative body mesh type {mesh.mesh_type}")
        if not mesh.initial_verts or len(mesh.vertex_index) != len(mesh.bone_index) or len(mesh.bone_index) != len(mesh.weight):
            raise ValueError("DTS skin mesh is missing vertices or weight tables")
        meshes.append({
            "source_mesh_index": mesh_index,
            "source_object_index": object_index,
            "source_object_name": shape.name(obj.name_index),
            "vertices": [[float(c) for c in vertex] for vertex in mesh.initial_verts],
            "normals": [[float(c) for c in normal] for normal in mesh.initial_norms],
            "uvs": [[float(c) for c in uv] for uv in mesh.tverts],
            "surfaces": _primitive_surfaces(mesh),
            "source_skin_weights": len(mesh.weight),
        })
    if not meshes:
        raise ValueError("highest-detail DTS objects have no mesh geometry")
    document = {
        "schema": "sli005.static-avatar.v1",
        "source": {"name": source_path.name, "sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(), "dts_version": shape.source_version, "datablock_binding": "AvatarMale.shapeFile", "highest_detail": {"index": highest_lod, "size": float(detail.size), "object_count": int(detail.object_detail_num)}},
        "pose": "source_bind_pose_static",
        "deferred": ["animation", "runtime skeleton", "collision", "traversal", "clothing customization"],
        "bounds": [float(value) for value in shape.bounds],
        "materials": [material.name for material in shape.materials],
        "mesh_count": len(meshes),
        "meshes": meshes,
    }
    target = Path(output)
    target.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()
    target.write_bytes(data)
    return {"output": str(target), "sha256": hashlib.sha256(data).hexdigest(), "source_sha256": document["source"]["sha256"], "mesh_count": len(meshes), "vertex_count": sum(len(m["vertices"]) for m in meshes), "triangle_count": sum(len(surface["indices"]) // 3 for m in meshes for surface in m["surfaces"])}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(convert_avatar(args.source, args.output), sort_keys=True, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
