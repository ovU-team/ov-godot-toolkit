#!/usr/bin/env python3
"""Export every collider a world loads, with converter provenance and flags.

Reads the world catalog and the world asset directory the client and
the authority load, and writes <world>_collision_provenance.json and .csv. One
row per collider:

  terrain        the terrain heightfield
  interior_hull  a placed DIF interior (its InteriorConvex hulls)
  static_mesh    a placed DTS shape with converter Collision-* geometry
  legacy_box     the oriented visual-bounds box OVStaticObjectBoxes built for a
                 DTS object before the repair (OVStaticObjectBoxes
                 legacy_visual_boxes = true); no longer loaded
  volume         a trigger or blocker object; neither client nor authority
                 loads these

Columns loaded_before and loaded_after say whether the runtime loads the
collider without and with the UNB-024 repair. Flags: no_visible_mesh (the
object's asset has no rendered mesh), no_original_source (the geometry does not
come from a source collision record), legacy_box, unclear_source (a DTS shape
whose Collision-* details include blocked or skipped empty parts, listed for the
maintainer).

Example:
  python3 tools/native/world_collision_provenance.py \\
      --catalog generated/sli010/world_catalog/Hub2012.json \\
      --world-root generated/sli008/Hub2012 --out out/
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import math
from pathlib import Path
from typing import Any

INTERIOR_CLASSES = {"ClientEditInteriorInstance", "InteriorInstance"}
VOLUME_CLASSES = {"ClientEditTrigger", "ClientEditPlayerBlocker", "ClientEditVehicleBlocker", "Trigger", "PlayerBlocker"}
DTS_PROFILES = {"source", "unknown", "blocked"}
# The provenance per collider kind: the converter step label and, separately, the ledger component ID
# that owns the code producing that collision (docs/reference/onverse-unbounded.md): the converters
# write hull, mesh, blocker and catalog volume geometry; the runtime samples the terrain heightfield
# and draws the legacy visual box (toolkit.godot.content).
# runtime/resources/debug/world_collision_index.gd STEPS holds the same pairs for the debug panel and
# tests/native/test_world_collision_provenance.py fails when the two differ.
STEPS = {
    "terrain": ("terrain heightfield", "toolkit.godot.content"),
    "interior_hull": ("dif hull", "toolkit.converters"),
    "static_mesh": ("dts collision mesh", "toolkit.converters"),
    "legacy_box": ("legacy visual box", "toolkit.godot.content"),
    "volume": ("catalog volume", "toolkit.converters"),
}
FIELDS = ["kind", "object_id", "class", "asset", "source_sha256", "step", "component", "collision_profile", "collision_status",
          "loaded_before", "loaded_after", "no_visible_mesh", "no_original_source", "legacy_box", "unclear_source",
          "godot_x", "godot_y", "godot_z", "torque_x", "torque_y", "torque_z", "aabb_min", "aabb_max",
          "shape_resource", "shape_sha256", "triangles", "hulls", "skipped_empty_details", "source_file", "source_lines", "source_span_sha256"]


def _finite3(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 3 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in value)


def _rotation(axis: list[float], angle: float) -> list[list[float]]:
    length = math.sqrt(sum(a * a for a in axis))
    if length < 1e-6:
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    x, y, z = (a / length for a in axis)
    c, s, t = math.cos(angle), math.sin(angle), 1.0 - math.cos(angle)
    return [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]


def _box_aabb(obj: dict[str, Any]) -> tuple[list[float], list[float]] | None:
    """World AABB of the oriented visual-bounds box, as OVStaticObjectBoxes builds it."""
    bounds, tr = obj.get("bounds"), obj.get("transform")
    if not isinstance(bounds, dict) or not isinstance(tr, dict) or bounds.get("space") != "asset_local":
        return None
    if not (_finite3(bounds.get("godot_min")) and _finite3(bounds.get("godot_max")) and _finite3(tr.get("position"))):
        return None
    scale = tr["scale"] if _finite3(tr.get("scale")) else [1.0, 1.0, 1.0]
    if any(abs(s) < 1e-6 for s in scale):
        return None
    rotation = tr.get("rotation")
    matrix = _rotation(rotation[:3], rotation[3]) if isinstance(rotation, list) and len(rotation) == 4 else _rotation([0, 0, 0], 0)
    low = [min(a, b) for a, b in zip(bounds["godot_min"], bounds["godot_max"])]
    high = [max(a, b) for a, b in zip(bounds["godot_min"], bounds["godot_max"])]
    corners = []
    for index in range(8):
        local = [(high if index >> axis & 1 else low)[axis] * scale[axis] for axis in range(3)]
        corners.append([sum(matrix[row][k] * local[k] for k in range(3)) + tr["position"][row] for row in range(3)])
    return [min(c[i] for c in corners) for i in range(3)], [max(c[i] for c in corners) for i in range(3)]


def _metadata(world_root: Path, asset: dict[str, Any]) -> dict[str, Any]:
    relative = str((asset.get("resource") or {}).get("metadata", ""))
    path = world_root / relative
    if not relative or ".." in relative or not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _base_row(kind: str, obj: dict[str, Any], asset: dict[str, Any]) -> dict[str, Any]:
    position = (obj.get("transform") or {}).get("position") or [None] * 3
    source = (obj.get("source_transform") or {}).get("position") or [None] * 3
    span = obj.get("source_span") or {}
    return {"kind": kind, "object_id": obj.get("object_id", ""), "class": obj.get("class", ""), "asset": obj.get("asset_id") or "",
            "source_sha256": asset.get("source_sha256", ""), "step": STEPS[kind][0], "component": STEPS[kind][1], "collision_profile": obj.get("collision_profile", ""),
            "collision_status": "", "loaded_before": True, "loaded_after": True, "no_visible_mesh": False,
            "no_original_source": False, "legacy_box": False, "unclear_source": False,
            "godot_x": position[0], "godot_y": position[1], "godot_z": position[2],
            "torque_x": source[0], "torque_y": source[1], "torque_z": source[2], "aabb_min": "", "aabb_max": "",
            "shape_resource": "", "shape_sha256": "", "triangles": "", "hulls": "", "skipped_empty_details": "",
            "source_file": obj.get("source_file", ""), "source_lines": f"{span.get('start_line', '')}-{span.get('end_line', '')}",
            "source_span_sha256": span.get("sha256", "")}


def export(catalog: dict[str, Any], world_root: Path) -> dict[str, Any]:
    objects: dict[str, Any] = catalog.get("objects", {})
    assets: dict[str, Any] = catalog.get("assets", {})
    rows: list[dict[str, Any]] = []
    terrain_assets = [a for a in assets.values() if str(a.get("asset_id", "")).startswith("terrain:")]
    for asset in terrain_assets:
        rows.append({**_base_row("terrain", {"object_id": str(asset["asset_id"]).split(":", 1)[1], "class": "ClientEditTerrainBlock",
                                             "asset_id": asset.get("source_path", "")}, asset), "collision_status": asset.get("status", "")})
    for object_id in sorted(objects):
        obj = objects[object_id]
        asset = assets.get(obj.get("asset_id") or "", {})
        cls = obj.get("class", "")
        profile = obj.get("collision_profile", "")
        mesh = (asset.get("resource") or {}).get("mesh") or {}
        visible = int(mesh.get("triangle_count", 0) or 0) > 0
        if cls in VOLUME_CLASSES:
            row = _base_row("volume", obj, asset)
            row.update(loaded_before=False, loaded_after=False, no_visible_mesh=True, no_original_source=False)
            rows.append(row)
            continue
        interior = cls in INTERIOR_CLASSES or asset.get("kind") == "interior"
        if interior:
            collision = (asset.get("resource") or {}).get("collision") or {}
            if profile == "none" or collision.get("status") != "source" or int(collision.get("shape_count", 0) or 0) <= 0:
                continue
            row = _base_row("interior_hull", obj, asset)
            row.update(collision_status=collision.get("status", ""), hulls=collision.get("shape_count", ""), no_visible_mesh=not visible)
            rows.append(row)
            continue
        if profile not in DTS_PROFILES:
            continue
        meta = _metadata(world_root, asset)
        collision = meta.get("collision") or {}
        details = collision.get("details") or []
        skipped = collision.get("skipped_empty_details") or [d.get("name", "") for d in details if d.get("status") == "empty"]
        blocked_parts = [d.get("name", "") for d in details if d.get("status") == "blocked"]
        unclear = profile == "blocked" or bool(skipped) or bool(blocked_parts)
        box = _box_aabb(obj)
        if box is not None:
            row = _base_row("legacy_box", obj, asset)
            row.update(collision_status=collision.get("status", ""), loaded_after=False, legacy_box=True, no_original_source=True,
                       no_visible_mesh=not visible, unclear_source=unclear, aabb_min=" ".join(f"{v:.3f}" for v in box[0]),
                       aabb_max=" ".join(f"{v:.3f}" for v in box[1]), skipped_empty_details=" ".join(skipped or blocked_parts))
            rows.append(row)
        if profile == "source":
            row = _base_row("static_mesh", obj, asset)
            row.update(collision_status=collision.get("status", ""), loaded_before=False, no_visible_mesh=not visible,
                       unclear_source=unclear, shape_resource=collision.get("shape_resource", ""),
                       shape_sha256=collision.get("shape_sha256", ""), triangles=collision.get("triangle_count", ""),
                       skipped_empty_details=" ".join(skipped), no_original_source=not collision.get("shape_resource"))
            rows.append(row)
    summary: dict[str, Any] = {
        "loaded_before": dict(collections.Counter(r["kind"] for r in rows if r["loaded_before"])),
        "loaded_after": dict(collections.Counter(r["kind"] for r in rows if r["loaded_after"])),
        "not_loaded_volumes": sum(1 for r in rows if r["kind"] == "volume"),
        "legacy_boxes_by_profile": dict(collections.Counter(r["collision_profile"] for r in rows if r["legacy_box"])),
        "legacy_boxes_no_visible_mesh": sum(1 for r in rows if r["legacy_box"] and r["no_visible_mesh"]),
        "no_original_source": sum(1 for r in rows if r["no_original_source"]),
        "no_original_source_loaded_after": sum(1 for r in rows if r["no_original_source"] and r["loaded_after"]),
        "no_visible_mesh_loaded_after": sum(1 for r in rows if r["no_visible_mesh"] and r["loaded_after"]),
        "unclear_source_objects": sorted({r["object_id"] for r in rows if r["unclear_source"]}),
    }
    return {"schema": "ov.world-collision-provenance.v1", "world_id": catalog.get("world_id", ""),
            "catalog_sha256": catalog.get("catalog_sha256", ""), "summary": summary, "colliders": rows}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--catalog", required=True, type=Path, help="world catalog JSON")
    parser.add_argument("--world-root", required=True, type=Path, help="generated sli008/<World> directory")
    parser.add_argument("--out", required=True, type=Path, help="output directory")
    args = parser.parse_args()
    catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
    document = export(catalog, args.world_root)
    args.out.mkdir(parents=True, exist_ok=True)
    stem = f"{document['world_id'] or args.catalog.stem}_collision_provenance"
    (args.out / f"{stem}.json").write_text(json.dumps(document, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    with (args.out / f"{stem}.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(document["colliders"])
    print(json.dumps({"json": str(args.out / f"{stem}.json"), "csv": str(args.out / f"{stem}.csv"), **document["summary"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
