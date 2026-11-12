"""Convert a mission's Sky object into a per-world sky record and its textures.

The Sky object names a material list (.dml). Sky::loadDml (0x5fe040) loads entries
0..5 as clamped sky-box textures, skips entry 6 and loads entries 7.. as repeating
cloud textures. Sky::calcPoints (0x5fbe50), Sky::setRenderPoints (0x5fb520) and
Sky::renderSkyBox (0x5fb6d0) fix which world face each box entry covers; the face
table below was checked against the data: every box-face edge continues into its
neighbour's edge in the recovered dawn images (adjacent-edge mean difference <= 1.0
of 255 for all eight shared edges, 12-22 for the other pairings).
"""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from converters.images.texture_import_sidecar import write_mipmapped_texture_import_sidecar

SCHEMA = "ovu.sky-record/v1"
LIVE_ASSETS_PREFIX = "~/data/live_assets/"
BITMAP_EXTENSIONS = (".jpg", ".png", ".gif", ".bmp")
# Torque frame (x right, y forward, z up). Side faces are quads top[i], top[i+1],
# bottom[i+1], bottom[i] of a cube whose top ring is (-a,-a),(a,-a),(a,a),(-a,a).
BOX_FACES = {0: "y-", 1: "x+", 2: "y+", 3: "x-", 4: "top", 5: "bottom"}
SKIPPED_ENTRY = 6
FIRST_CLOUD_ENTRY = 7
PROPERTY_KEYS = (
    "cloudHeightPer1", "cloudHeightPer2", "cloudHeightPer3",
    "cloudSpeed1", "cloudSpeed2", "cloudSpeed3",
    "visibleDistance", "fogDistance", "fogColor", "SkySolidColor",
    "useSkyTextures", "renderBottomTexture", "windVelocity", "dynamicWeather",
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_dml(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _resolve_entry(directory: Path, name: str) -> Path | None:
    by_lower = {p.name.lower(): p for p in directory.iterdir() if p.is_file()}
    candidates = [name.lower()] + [name.lower() + ext for ext in BITMAP_EXTENSIONS]
    for candidate in candidates:
        if candidate in by_lower:
            return by_lower[candidate]
    return None


def export_sky(record: dict[str, Any], archive_root: Path, world_dir: Path) -> dict[str, Any]:
    """Copy the sky textures and write ``sky/sky.json``; missing entries are diagnostics."""
    props = record.get("properties") or {}
    ref = props.get("materialList")
    diagnostics: list[dict[str, Any]] = []
    out = {"schema": SCHEMA, "world_id": record.get("world_id"), "object_id": record.get("object_id"),
           "material_list": ref, "properties": {k: props[k] for k in PROPERTY_KEYS if k in props},
           "entries": [], "diagnostics": diagnostics}
    if not isinstance(ref, str) or not ref.startswith(LIVE_ASSETS_PREFIX):
        diagnostics.append({"level": "error", "code": "sky_material_list_missing", "message": "Sky has no usable materialList"})
        return out
    assets = (archive_root / "data/live_assets").resolve()
    dml = (assets / ref.removeprefix(LIVE_ASSETS_PREFIX)).resolve()
    if not dml.is_file() or not dml.is_relative_to(assets):
        diagnostics.append({"level": "error", "code": "sky_material_list_not_found", "message": ref})
        return out
    sky_dir = world_dir / "sky"
    sky_dir.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(parse_dml(dml.read_text(encoding="utf-8", errors="replace"))):
        if index == SKIPPED_ENTRY:
            role, face = "unused", None
        elif index < SKIPPED_ENTRY:
            role, face = ("bottom" if index == 5 else "box_face"), BOX_FACES[index]
        else:
            role, face = "cloud", None
        entry = {"index": index, "name": name, "role": role, "face": face, "file": None, "sha256": None}
        source = _resolve_entry(dml.parent, name)
        if source is None:
            diagnostics.append({"level": "error", "code": "sky_texture_missing", "index": index, "message": name})
        elif role != "unused":
            digest = _sha(source)
            target = sky_dir / (digest + source.suffix.lower())
            if not target.exists():
                shutil.copyfile(source, target)
            write_mipmapped_texture_import_sidecar(target)
            entry.update(file="sky/" + target.name, sha256=digest, source=source.name)
        out["entries"].append(entry)
    (sky_dir / "sky.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return out
