"""Convert source blocker dimensions into feet-based, invisible box resources.

2015 VehicleBlocker::onAdd (0x5104d0) uses [-dx,-dy,0]..[dx,dy,dz].
PlayerBlocker adds 0x04000000 to the inherited 0x00010000 type mask
(constructors 0x497cf0/0x510360). These are Torque type bits, never Godot
physics layer numbers. Emitted scenes are inactive until consumers assign
actor-specific query layers; a vehicle blocker must not block every player.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

from converters.packages.semantic_records import canonical, raw_fields, validate_schema

SCHEMA = "ovu.source-blockers.v1"
CLASSES = {"ClientEditPlayerBlocker": ("player", 0x04010000),
           "ClientEditVehicleBlocker": ("vehicle", 0x00010000)}


def _vector(value: str, count: int) -> list[float]:
    values = [float(v) for v in value.split()]
    if len(values) != count or not all(math.isfinite(v) for v in values):
        raise ValueError("GEO-blocker-vector")
    return values


def _rotate(q: list[float], v: list[float]) -> list[float]:
    x, y, z, w = q
    t = [2 * (y*v[2]-z*v[1]), 2 * (z*v[0]-x*v[2]), 2 * (x*v[1]-y*v[0])]
    return [v[0]+w*t[0]+y*t[2]-z*t[1], v[1]+w*t[1]+z*t[0]-x*t[2], v[2]+w*t[2]+x*t[1]-y*t[0]]


def convert_blocker(record: dict[str, Any]) -> dict[str, Any]:
    """Bake signed source scale into box size/center, keeping body scale identity.

    This avoids Godot's nonuniform CollisionShape scaling approximation. Center
    sign is retained under reflected Z scale; dimensions must be strictly positive
    and scale nonzero. Malformed inputs fail closed without authored defaults.
    """
    kind, type_mask = CLASSES[record["class"]]
    fields = raw_fields(record.get("ordered_assignments", record.get("assignments", [])))
    if not all(k in fields for k in ("dimensions", "position", "rotation", "scale")):
        raise ValueError("GEO-blocker-missing-field")
    d = _vector(fields["dimensions"], 3)
    p = _vector(fields["position"], 3)
    s = _vector(fields["scale"], 3)
    rot = _vector(fields["rotation"], 4)
    if any(v <= 0 for v in d) or any(v == 0 for v in s):
        raise ValueError("GEO-blocker-degenerate")
    angle = -math.radians(rot[3])
    norm = math.sqrt(sum(v*v for v in rot[:3]))
    if abs(angle) > 1e-12 and norm < 1e-12:
        raise ValueError("GEO-blocker-rotation-axis")
    axis = [rot[0]/norm, rot[2]/norm, -rot[1]/norm] if norm else [0, 1, 0]
    q = [v*math.sin(angle/2) for v in axis] + [math.cos(angle/2)]
    position = [p[0], p[2], -p[1]]
    center = [0, d[2]*s[2]/2, 0]
    size = [2*d[0]*abs(s[0]), d[2]*abs(s[2]), 2*d[1]*abs(s[1])]
    vertices = []
    for x in (-d[0], d[0]):
        for y in (-d[1], d[1]):
            for z in (0, d[2]):
                v = _rotate(q, [x*s[0], z*s[2], -y*s[1]])
                vertices.append([v[i]+position[i] for i in range(3)])
    return {"object_id": record["object_id"], "class": record["class"], "kind": kind,
            "source_file": record["source_file"], "source_hash": record["source_hash"],
            "source_span": record["source_span"], "source_type_mask": type_mask,
            "query_actor": kind, "source_dimensions": d,
            "source_transform": {"position": p, "rotation_axis_angle_degrees": rot, "scale": s},
            "source_local_bounds": {"min": [-d[0], -d[1], 0], "max": d},
            "body_transform": {"position": position, "quaternion": q},
            "shape": {"type": "BoxShape3D", "size": size, "center": center},
            "world_vertices": vertices,
            "world_aabb": {"min": [min(v[i] for v in vertices) for i in range(3)],
                           "max": [max(v[i] for v in vertices) for i in range(3)]},
            "activation": "consumer_actor_layer_required"}


def emit_blockers(records: list[dict[str, Any]], directory: Path, world_id: str) -> dict[str, Any]:
    """Emit one separate, inactive PackedScene and source record file for both consumers."""
    rows, diagnostics = [], []
    for record in records:
        if record["class"] not in CLASSES:
            continue
        try:
            rows.append(convert_blocker(record))
        except (ValueError, KeyError, TypeError, OverflowError) as error:
            diagnostics.append({"level": "error", "code": "GEO-blocker-invalid", "object_id": record["object_id"],
                                "source_span": record["source_span"], "message": str(error)})
    result = {"schema": SCHEMA, "world_id": world_id, "records": rows, "diagnostics": diagnostics,
              "source_count": sum(r["class"] in CLASSES for r in records), "converted_count": len(rows),
              "scene": "blockers/blockers.tscn", "activation": "consumer_actor_layer_required"}
    validate_blockers(result)
    target = directory / "blockers"
    target.mkdir(parents=True, exist_ok=True)
    shapes = {}
    for row in rows:
        size = tuple(row["shape"]["size"])
        shapes.setdefault(size, f"Box{len(shapes)}")
    lines = ['[gd_scene format=3]', '']
    def vec(values: list[float] | tuple[float, ...]) -> str:
        return ", ".join(format(v, ".17g") for v in values)
    for size, key in shapes.items():
        lines.extend([f'[sub_resource type="BoxShape3D" id="{key}"]', f'size = Vector3({vec(size)})', ''])
    lines.extend(['[node name="SourceBlockers" type="Node3D"]', ''])
    for row in rows:
        name = "Blocker_" + row["object_id"]
        tr, shape = row["body_transform"], row["shape"]
        lines.extend([f'[node name="{name}" type="StaticBody3D" parent="." groups=["ovu_source_blocker"]]',
                      f'position = Vector3({vec(tr["position"])})', f'quaternion = Quaternion({vec(tr["quaternion"])})',
                      'collision_layer = 0', 'collision_mask = 0',
                      f'metadata/object_id = "{row["object_id"]}"', f'metadata/query_actor = "{row["query_actor"]}"',
                      f'metadata/source_type_mask = {row["source_type_mask"]}', f'metadata/source_hash = "{row["source_hash"]}"',
                      'metadata/activation = "consumer_actor_layer_required"', '',
                      f'[node name="Shape" type="CollisionShape3D" parent="{name}"]',
                      f'position = Vector3({vec(shape["center"])})', f'shape = SubResource("{shapes[tuple(shape["size"])]}")', ''])
    scene = target / "blockers.tscn"
    scene_bytes = "\n".join(lines).encode("utf-8")
    result["scene_sha256"] = hashlib.sha256(scene_bytes).hexdigest()
    validate_schema(result, "source_blockers")
    scene.write_bytes(scene_bytes)
    (target / "blockers.json").write_bytes(canonical(result))
    return result


def validate_blockers(document: dict[str, Any]) -> None:
    if document["source_count"] != len(document["records"]) + len(document["diagnostics"]):
        raise ValueError("GEO-blocker-accounting")
    for row in document["records"]:
        if len(row["world_vertices"]) != 8 or any(v <= 0 for v in row["shape"]["size"]):
            raise ValueError("GEO-blocker-geometry")
