"""Per-placement object light for a whole world (see object_light for the rule and its addresses).

Inputs are what the converter already holds at the end of a world: the placement records, the terrain page, the heightfield, the
interior placements with their per-vertex colours, and the shape bounds. Output is one light per renderable placement plus the
counts of what could not be sampled.

Cost: O(R) for R placements, each O(1) against the terrain and O(T_i) against every interior whose x, y box holds the ray; the
interior shells cost O(sum T_i) memory once per world. The heightfield decode is O(S) for S = 256 * 256 squares.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Callable

from converters.lighting import object_light as ol


def _source_bounds(record: dict[str, Any], shape_bounds: Callable[[dict[str, Any]], tuple[float, ...] | None]) -> tuple[tuple[float, ...] | None, str]:
    """The shape's DTS header box in source axes; falls back to the exported mesh box (Godot axes back to source) when absent."""
    header = shape_bounds(record)
    if header is not None:
        return header, "dts_header"
    box = record.get("bounds")
    if not box:
        return None, "none"
    lo, hi = box["min"], box["max"]  # Godot asset-local: (x, z, -y) of source
    return (lo[0], -hi[2], lo[1], hi[0], -lo[2], hi[1]), "exported_mesh"


def compute(records: list[dict[str, Any]], *, field: ol.TerrainField | None, shells: list[ol.InteriorShell],
            sun_ambient: tuple[float, float, float], sun_colour: tuple[float, float, float],
            shape_bounds: Callable[[dict[str, Any]], tuple[float, ...] | None]) -> tuple[dict[str, dict | None], dict[str, Any]]:
    """Light for every record with a drawn shape. Returns ({object_id: light or None}, statistics).

    A placement whose light is None carries no `object_light`; the statistics count why: "no_ray_hit" (the original's sample is
    then uninitialised memory), "interior_colours_unavailable", "terrain_page_unavailable", "no_shape_box", and the placements
    taken as outdoors without computing zones ("zone_not_computed"). Hits are counted by what was struck.
    """
    lights: dict[str, dict | None] = {}
    stats: dict[str, Any] = {"placements": 0, "terrain_hits": 0, "interior_hits": 0, "no_ray_hit": 0, "interior_colours_unavailable": 0,
                             "terrain_page_unavailable": 0, "no_shape_box": 0, "no_light_installed": 0, "zone_not_computed": 0,
                             "box_source": {}, "recipes": {}, "classes": {}}
    for r in records:
        renderable = r.get("renderable")
        if not renderable or renderable.get("collision_only") or not r.get("source_transform"):
            continue
        stats["placements"] += 1
        stats["classes"][r["class"]] = stats["classes"].get(r["class"], 0) + 1
        stats["zone_not_computed"] += 1
        bounds, origin = _source_bounds(r, shape_bounds)
        stats["box_source"][origin] = stats["box_source"].get(origin, 0) + 1
        object_id = r["object_id"]
        if bounds is None:
            stats["no_shape_box"] += 1
            lights[object_id] = None
            continue
        t = r["source_transform"]
        x, y, z = ol.box_centre(bounds, t["position"], t["rotation"][:3], t["rotation"][3], t["scale"])
        props = r.get("properties") or {}
        sample: tuple[float, float, float] | None = None
        best_z = -math.inf
        undefined = ""
        if field is not None:
            hit = field.ray_down(x, y, z)
            if hit is not None:
                best_z, sample = hit, field.lightmap(x, y)
                kind = "terrain"
        for shell in shells:
            hit_i = shell.ray_down(x, y, z)
            if hit_i is not None and hit_i[0] > best_z:
                best_z, kind = hit_i[0], "interior"
                sample = hit_i[1]
                undefined = "interior_colours_unavailable" if hit_i[1] is None else ""
        if best_z == -math.inf:
            undefined = "no_ray_hit" if field is not None else "terrain_page_unavailable"
        if not undefined:
            stats["terrain_hits" if kind == "terrain" else "interior_hits"] += 1
        try:
            light = ol.install_light(r["class"], props, sample if not undefined else None, sun_ambient, sun_colour)
        except ValueError:
            stats[undefined or "no_ray_hit"] += 1
            lights[object_id] = None
            continue
        if light is None:
            stats["no_light_installed"] += 1
            lights[object_id] = None
            continue
        light["sample"] = [round(c, 6) for c in sample] if sample is not None else None
        light["ambient"] = [round(c, 6) for c in light["ambient"]]
        light["diffuse"] = [round(c, 6) for c in light["diffuse"]]
        light["box_centre"] = [round(x, 4), round(y, 4), round(z, 4)]
        stats["recipes"][light["recipe"]] = stats["recipes"].get(light["recipe"], 0) + 1
        lights[object_id] = light
    return lights, stats
