#!/usr/bin/env python3
"""Terrain source records and recovered Torque v5 terrain resources.

This module is deliberately offline.  It reads the two recovered mission files
and their referenced assets, and emits source-traceable JSON/binary resources.
It never evaluates Torque fields (including script, command, and URL fields)
and never writes to the recovered archive.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path
from typing import Any, Iterable

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from converters.content_names import TERRAIN, TERRAIN_RUNTIME_SCRIPTS  # noqa: E402
from converters.packages.world_packages import decode_legacy_ter_heightmap as _decode_legacy_ter_heightmap, parse_builder_mis as _parse_builder_mis  # noqa: E402

SCHEMA = "ovu.world-records.v2"
RECORD_SCHEMA = "onverse://schemas/world-object-record/v1"
ALLOWED_DISPOSITIONS = {"converted", "converted_source_metadata", "converted_candidate", "unsupported", "blocked"}
SOURCE_PATH_RE = re.compile(r"(?:^|/)data/live_assets/(.*)$")

# Terrain3D's region grid is 256 vertices wide.  The recovered TER blocks are
# 256x256 samples centered at (-1024, -1024) in Torque space (TerrainBlock::onAdd
# at 0x08370e3c).  The adapter places the 256x256 source footprint onto a 512x512
# Terrain3D canvas imported at (-2048, 0, -2048) and marks out-of-footprint
# pixels as explicit Terrain3D holes.
TERRAIN_REGION_SIZE = 256
TERRAIN_SOURCE_WIDTH = 256
TERRAIN_SOURCE_HEIGHT = 256
TERRAIN_IMPORT_WIDTH = 512
TERRAIN_IMPORT_HEIGHT = 512
TERRAIN_IMPORT_ORIGIN = [-2048.0, 0.0, -2048.0]  # squareSize 8; see terrain_grid_origins for other sizes


def terrain_grid_origins(square_size: float) -> tuple[list[float], list[float]]:
    """Return (source grid origin XY, Terrain3D import origin XYZ) for one squareSize.

    The 256-sample block is centred on the world origin, so its corner sits at
    -128 squares; the 512-sample canvas starts a further 128 squares out. The
    values were once fixed at -1024/-2048, which is only right for squareSize 8;
    RolePlay uses squareSize 6 and its objects fit a -768 corner (UNB-058/BASE-024 alignment check).
    """
    corner = -(TERRAIN_SOURCE_WIDTH // 2) * square_size
    canvas = -(TERRAIN_IMPORT_WIDTH // 2) * square_size
    return [corner, corner], [canvas, 0.0, canvas]
TERRAIN_SOURCE_OFFSET_X = 128
TERRAIN_SOURCE_OFFSET_Y = 129
TERRAIN_HOLE_BIT = 2


def _canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _jsonable(value: Any) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return repr(value)


def _vector(value: Any, size: int, default: list[float]) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != size:
        return list(default)
    try:
        result = [float(item) for item in value]
    except (TypeError, ValueError):
        return list(default)
    if not all(math.isfinite(item) for item in result):
        return list(default)
    return result


def _source_vector(value: Any, size: int) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != size:
        return None
    try:
        result = [float(item) for item in value]
    except (TypeError, ValueError, OverflowError):
        return None
    return result if all(math.isfinite(item) for item in result) else None


def _canonical_transform(props: dict[str, Any]) -> tuple[dict[str, list[float]], dict[str, Any], list[dict[str, Any]]]:
    source = {key: _jsonable(props.get(key)) for key in ("position", "rotation", "scale") if key in props}
    diagnostics: list[dict[str, Any]] = []
    source_position = _source_vector(props.get("position"), 3)
    source_rotation = _source_vector(props.get("rotation"), 4)
    source_scale = _source_vector(props.get("scale"), 3)
    valid = True
    if source_position is None:
        diagnostics.append({"level": "warning", "code": "missing_or_malformed_position", "message": "Canonical position uses an inert placeholder; geometry placement is not authorized"})
        valid = False
        source_position = [0.0, 0.0, 0.0]
    if source_scale is None:
        diagnostics.append({"level": "warning", "code": "missing_or_malformed_scale", "message": "Canonical scale uses an inert placeholder; geometry placement is not authorized"})
        valid = False
        source_scale = [1.0, 1.0, 1.0]
    if source_rotation is None:
        diagnostics.append({"level": "warning", "code": "missing_or_malformed_rotation", "message": "Canonical rotation uses an inert placeholder; geometry placement is not authorized"})
        valid = False
        source_rotation = [0.0, 1.0, 0.0, 0.0]
    # Torque parses "ax ay az deg" (TypeMatrixRotation setData 0x8316bc0),
    # builds QuatF(+sin(t/2)*axis, cos(t/2)) at 0x8313df0 and expands it with
    # m_quatF_set_matrixF 0x8310820, which stores m[1]=xy+wz (row-major,
    # column vectors). That matrix is the right-handed rotation by -t, so the
    # Godot axis is M*axis = (ax, az, -ay) with angle -radians(deg).
    axis = [source_rotation[0], source_rotation[2], -source_rotation[1]]
    axis_length = math.sqrt(sum(value * value for value in axis))
    angle = 0.0 - math.radians(source_rotation[3])  # avoid serializing -0.0
    if axis_length <= 1e-12:
        if abs(angle) > 1e-12:
            diagnostics.append({"level": "warning", "code": "malformed_axis_angle", "message": "Nonzero rotation angle has a zero axis; geometry placement is not authorized"})
            valid = False
            canonical_rotation = [0.0, 1.0, 0.0, 0.0]
        else:
            canonical_rotation = [0.0, 1.0, 0.0, 0.0]
    else:
        canonical_rotation = [axis[0] / axis_length, axis[1] / axis_length, axis[2] / axis_length, angle]
    transform = {
        "position": [source_position[0], source_position[2], -source_position[1]],
        "rotation": canonical_rotation,
        "scale": [source_scale[0], source_scale[2], source_scale[1]],
    }
    source["valid"] = valid
    return transform, source, diagnostics


def _world_root_from_mis(path: Path) -> Path | None:
    """Find the recovered ``onverse`` root for a server/data mission file."""
    resolved = path.resolve()
    for parent in (resolved, *resolved.parents):
        if parent.name == "data" and parent.parent.name == "server" and (parent.parent.parent / "data/live_assets").is_dir():
            return parent.parent.parent
    # A caller may provide a copied fixture tree whose parent is already the
    # archive root.  Keep this fallback path-only and deterministic.
    for parent in (resolved, *resolved.parents):
        if (parent / "data/live_assets").is_dir():
            return parent
    return None


def resolve_asset_reference(reference: str, archive_root: Path | None) -> Path | None:
    """Resolve a recovered virtual asset path without following scripts/URLs."""
    if not isinstance(reference, str) or not reference or archive_root is None:
        return None
    root = archive_root.resolve()
    candidates: list[Path] = []
    match = SOURCE_PATH_RE.search(reference.replace("\\", "/"))
    if match:
        relative = Path(match.group(1))
        candidates.extend((root / "data/live_assets" / relative, root / "server/data/live_assets" / relative))
    if reference.startswith("~/data/live_assets/"):
        candidates.append(root / "data/live_assets" / reference.removeprefix("~/data/live_assets/"))
    candidates.append(root / reference.removeprefix("onverse/"))
    for candidate in candidates:
        try:
            if candidate.is_file() and candidate.resolve().is_relative_to(root.parent if root.name == "onverse" else root):
                return candidate.resolve()
        except (OSError, RuntimeError):
            continue
    return None


def decode_ter_v5(source: str | Path) -> dict[str, Any]:
    """Decode the proven v5 sections and expose exact source accounting."""
    path = Path(source)
    decoded = _decode_legacy_ter_heightmap(path)
    count = decoded["size"] * decoded["size"]
    material_table_offset = 1 + count * 2 + count
    material_table_bytes = sum(1 + len(name.encode("utf-8")) for name in decoded["materials"])
    alpha_offset = material_table_offset + material_table_bytes
    result = dict(decoded)
    result.update({
        "source_file": path.name,
        "source_bytes": path.stat().st_size,
        "height_sample_count": count,
        "height_offset": 1,
        "height_bytes": count * 2,
        "base_material_map_offset": 1 + count * 2,
        "base_material_map_bytes": count,
        "material_table_offset": material_table_offset,
        "material_table_bytes": material_table_bytes,
        "alpha_maps_offset": alpha_offset,
        "alpha_maps_bytes": decoded["layer_count"] * count,
        "control_map_dimensions": [decoded["size"], decoded["size"]],
        "control_map_readback": {"bytes": count, "sha256": decoded["base_material_map_sha256"]},
    })
    return result


# Public terrain name retained for callers familiar with the world package helper;
# this wrapper includes the additional byte-offset and readback accounting.
decode_legacy_ter_heightmap = decode_ter_v5


def _terrain_asset_properties(record: dict[str, Any]) -> dict[str, Any]:
    properties = record.get("properties", {})
    return {key: properties[key] for key in ("terrainFile", "detailTexture", "bumpTexture", "squareSize", "emptySquares", "tile", "bumpScale", "bumpOffset", "zeroBumpScale") if key in properties}


def _write_texture_import_sidecar(destination: Path, terrain_dir: Path) -> Path:
    """Write stable Godot texture import settings with mipmaps enabled."""
    world_id = terrain_dir.parent.parent.name
    relative = destination.relative_to(terrain_dir).as_posix()
    source_url = f"res://generated/{TERRAIN}/{world_id}/terrain/{terrain_dir.name}/{relative}"
    import_key = hashlib.md5(source_url.encode("utf-8")).hexdigest()
    imported_path = f"res://.godot/imported/{destination.name}-{import_key}.ctex"
    sidecar = destination.with_name(destination.name + ".import")
    sidecar.write_text(
        "[remap]\n"
        'importer="texture"\n'
        'type="CompressedTexture2D"\n'
        f'path="{imported_path}"\n\n'
        "[deps]\n"
        f'source_file="{source_url}"\n'
        f'dest_files=["{imported_path}"]\n\n'
        "[params]\n"
        "compress/mode=0\n"
        "compress/high_quality=false\n"
        "compress/lossy_quality=0.7\n"
        "compress/uastc_level=0\n"
        "compress/rdo_quality_loss=0.0\n"
        "compress/hdr_compression=1\n"
        "compress/normal_map=0\n"
        "compress/channel_pack=0\n"
        "mipmaps/generate=true\n"
        "mipmaps/limit=-1\n"
        "roughness/mode=0\n"
        'roughness/src_normal=""\n'
        "process/channel_remap/red=0\n"
        "process/channel_remap/green=1\n"
        "process/channel_remap/blue=2\n"
        "process/channel_remap/alpha=3\n"
        "process/fix_alpha_border=true\n"
        "process/premult_alpha=false\n"
        "process/normal_map_invert_y=false\n"
        "process/hdr_as_srgb=false\n"
        "process/hdr_clamp_exposure=false\n"
        "process/size_limit=0\n"
        "detect_3d/compress_to=1\n",
        encoding="utf-8",
    )
    return sidecar


def _permission_area_map(records: list[dict[str, Any]]) -> dict[str, str]:
    areas: dict[str, str] = {}
    for record in records:
        if record.get("class") != "ClientEditHomeArea":
            continue
        props = record.get("properties", {})
        area_id = str(props.get("editorName") or record.get("name") or record.get("id"))
        areas[record["path"]] = area_id
    result: dict[str, str] = {}
    for record in records:
        path = record.get("path", "")
        parents = path.split("/") if path else []
        while parents:
            candidate = "/".join(parents)
            if candidate in areas:
                result[record["id"]] = areas[candidate]
                break
            parents.pop()
    return result


def _record_from_builder_mission(raw: dict[str, Any], world_id: str, source_hash: str, permission_map: dict[str, str]) -> dict[str, Any]:
    props = raw.get("properties", {})
    cls = str(raw.get("class", "unknown"))
    disposition = str(raw.get("disposition", "unsupported"))
    if disposition not in ALLOWED_DISPOSITIONS:
        disposition = "unsupported"
    transform, source_transform, transform_diagnostics = _canonical_transform(props)
    span = raw.get("source_span", {})
    source_span = {key: span[key] for key in ("start_line", "end_line", "start_offset", "end_offset", "sha256") if key in span}
    # The frozen interface permits a null bounds object.  Home areas retain
    # their source dimensions; terrain bounds are filled by convert_world once
    # the TER dimensions and square size are proven.
    bounds: dict[str, Any] | None = None
    asset_id: str | None = None
    for field in ("terrainFile", "shapeName", "shapeFile", "interiorFile", "textureName"):
        if props.get(field):
            asset_id = str(props[field])
            break
    diagnostics = [{**item, "source_span": source_span} for item in transform_diagnostics]
    if disposition == "unsupported":
        diagnostics.append({"level": "warning", "code": "unsupported_object", "source_span": source_span, "class": cls, "message": "Source object retained without converter semantics"})
    if any(key.lower() in {"script", "command", "url", "exec", "eval"} or key.lower().endswith("script") for key in props):
        diagnostics.append({"level": "info", "code": "inert_torque_metadata", "source_span": source_span, "message": "Script/command/URL metadata retained as text and never evaluated"})
    assignments = [_jsonable(item) for item in raw.get("assignments", [])]
    # Chunk keys are source-coordinate metadata only.  Objects without an
    # authored position remain in the explicit origin bucket; no placement is
    # inferred for them.
    chunk_key = "origin"
    if isinstance(props.get("position"), (list, tuple)) and len(props["position"]) >= 2:
        try:
            chunk_key = f"{math.floor(float(props['position'][0]) / 256.0)}:{math.floor(float(props['position'][1]) / 256.0)}"
        except (TypeError, ValueError, OverflowError):
            chunk_key = "origin"
    record = {
        "world_id": world_id,
        "object_id": str(raw.get("id", "")),
        "source_file": str(raw.get("source_file") or f"{world_id}.builder.mis"),
        "source_span": source_span,
        "source_hash": source_hash,
        "class": cls,
        "disposition": disposition,
        "transform": transform,
        "source_transform": source_transform,
        "transform_valid": source_transform["valid"],
        "bounds": bounds,
        "asset_id": asset_id,
        "chunk_key": chunk_key,
        "collision_profile": "unknown",
        "permission_area_id": permission_map.get(str(raw.get("id"))),
        "diagnostics": diagnostics,
        "name": str(raw.get("name", "")),
        "path": str(raw.get("path", "")),
        "parent_id": raw.get("parent_id"),
        "child_ids": list(raw.get("child_ids", [])),
        "properties": _jsonable(props),
        "assignments": assignments,
        "ordered_assignments": assignments,
        "asset_references": _jsonable(raw.get("asset_references", [])),
    }
    if raw.get("id") and not re.fullmatch(r"[a-f0-9]{20,64}", str(raw["id"])):
        record["diagnostics"].append({"level": "error", "code": "invalid_stable_object_id", "source_span": source_span})
        record["disposition"] = "blocked"
    return record


def parse_world_records(source: str | Path) -> dict[str, Any]:
    """Parse a mission into the frozen terrain WorldObjectRecord interface."""
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(path)
    raw_bytes = path.read_bytes()
    world_id = path.name.removesuffix(".builder.mis")
    source_hash = hashlib.sha256(raw_bytes).hexdigest()
    parsed = _parse_builder_mis(path)
    raw_records = parsed.get("records", [])
    for item in raw_records:
        item["source_file"] = path.name
    permission_map = _permission_area_map(raw_records)
    records = [_record_from_builder_mission(item, world_id, source_hash, permission_map) for item in raw_records]
    # Existing parser diagnostics are source-located and intentionally retained.
    diagnostics = [_jsonable(item) for item in parsed.get("diagnostics", [])]
    return {
        "schema": SCHEMA,
        "record_schema": RECORD_SCHEMA,
        "world_id": world_id,
        "source": {"source_file": path.name, "source_hash": source_hash, "bytes": len(raw_bytes)},
        "records": records,
        "diagnostics": diagnostics,
        "stats": {"objects": len(records), "converted": sum(r["disposition"].startswith("converted") for r in records), "unsupported": sum(r["disposition"] == "unsupported" for r in records), "blocked": sum(r["disposition"] == "blocked" for r in records)},
        "coordinate_adaptation": {"source": "Torque mission grid", "target": "Terrain3D source-order grid", "origin": [0.0, 0.0, 0.0], "axis_mapping": ["source_x", "source_y", "source_z"], "status": "declared_source_order_no_unproven_rotation"},
    }


# Frozen terrain records are the default parser surface for this module.
parse_builder_mis_world_records = parse_world_records
parse_builder_mis = parse_world_records


def _float_height_bytes(samples: list[int]) -> bytes:
    return b"".join(struct.pack("<f", float(sample) / 32.0) for sample in samples)


def _source_to_import_row(source_y: int, source_height: int = TERRAIN_SOURCE_HEIGHT) -> int:
    """Return the Terrain3D import row for one source TER row."""
    return TERRAIN_SOURCE_OFFSET_X + source_height - source_y


def _source_to_import_col(source_x: int) -> int:
    """Return the Terrain3D import column for one source TER column."""
    return TERRAIN_SOURCE_OFFSET_X + source_x


def _canvas_source_row(canvas_y: int, source_height: int, canvas_height: int) -> tuple[int, bool]:
    """Map an import row to a source row and whether it is hole padding."""
    top_row = TERRAIN_SOURCE_OFFSET_Y
    bottom_row = TERRAIN_SOURCE_OFFSET_X + source_height
    if top_row <= canvas_y <= bottom_row:
        return bottom_row - canvas_y, False
    return (source_height - 1 if canvas_y < top_row else 0), True


def _float_height_map_bytes(
    samples: list[int],
    size: int,
    *,
    canvas_width: int = TERRAIN_IMPORT_WIDTH,
    canvas_height: int = TERRAIN_IMPORT_HEIGHT,
) -> tuple[bytes, dict[str, Any]]:
    """Encode source heights into the centered 512x512 Terrain3D region canvas."""
    if size != TERRAIN_SOURCE_WIDTH or canvas_width < size or canvas_height < size or len(samples) != size * size:
        raise ValueError("TER heights do not match the 512x512 centered import canvas")
    rows: list[bytes] = []
    padding_rows: list[int] = []
    source_minimum = min(samples)
    min_bytes = struct.pack("<f", float(source_minimum) / 32.0)
    left_pad = min_bytes * TERRAIN_SOURCE_OFFSET_X
    right_pad = min_bytes * (canvas_width - TERRAIN_SOURCE_OFFSET_X - size)
    full_pad_row = min_bytes * canvas_width
    for canvas_y in range(canvas_height):
        source_y, padding = _canvas_source_row(canvas_y, size, canvas_height)
        if padding:
            padding_rows.append(canvas_y)
            rows.append(full_pad_row)
        else:
            start = source_y * size
            source_row = b"".join(struct.pack("<f", float(value) / 32.0) for value in samples[start:start + size])
            rows.append(left_pad + source_row + right_pad)
    return b"".join(rows), {
        "width": canvas_width,
        "height": canvas_height,
        "source_width": size,
        "source_height": size,
        "source_offset": [TERRAIN_SOURCE_OFFSET_X, TERRAIN_SOURCE_OFFSET_Y],
        "padding_rows": padding_rows,
        "padding_row_count": len(padding_rows),
        "padding_pixel_count": canvas_width * canvas_height - size * size,
        "row_mapping": "canvas_x=128+source_x, canvas_y=384-source_y; source (0,0) maps to (-1024, +1024) under the -2048 m import origin; out-of-footprint pixels are explicit hole support",
    }


def encode_terrain3d_controls(
    base_map: bytes,
    alpha_maps: bytes,
    width: int = TERRAIN_IMPORT_WIDTH,
    height: int = TERRAIN_IMPORT_HEIGHT,
    layer_count: int = 8,
    source_width: int | None = None,
    source_height: int | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Pack source layers into Terrain3D's RF uint32 import canvas.

    Empty-square runs are decoded and retained in metadata. Out-of-footprint
    padding pixels are marked with the Terrain3D hole bit.
    """
    source_width = source_width or TERRAIN_SOURCE_WIDTH
    source_height = source_height or TERRAIN_SOURCE_HEIGHT
    source_pixels = source_width * source_height
    if width < source_width or height < source_height or len(base_map) != source_pixels or len(alpha_maps) != source_pixels * layer_count:
        raise ValueError("TER control inputs do not match declared source dimensions")
    canvas_pixels = width * height
    packed = bytearray(canvas_pixels * 4)
    raw_base_histogram: dict[int, int] = {}
    high_bit_count = 0
    no_alpha_count = 0
    over_255_count = 0
    padding_rows: list[int] = []
    padding_hole_pixels = 0
    for target_y in range(height):
        source_y, row_padding = _canvas_source_row(target_y, source_height, height)
        if row_padding:
            padding_rows.append(target_y)
        for x in range(width):
            col_padding = not (TERRAIN_SOURCE_OFFSET_X <= x < TERRAIN_SOURCE_OFFSET_X + source_width)
            padding = row_padding or col_padding
            if padding:
                padding_hole_pixels += 1
                control = 1 << TERRAIN_HOLE_BIT
                struct.pack_into("<I", packed, (target_y * width + x) * 4, control)
                continue
            source_x = x - TERRAIN_SOURCE_OFFSET_X
            index = source_y * source_width + source_x
            raw_base = base_map[index]
            raw_base_histogram[raw_base] = raw_base_histogram.get(raw_base, 0) + 1
            high_bit_count += bool(raw_base & 0x80)
            weights = [alpha_maps[layer * source_pixels + index] for layer in range(layer_count)]
            total = sum(weights)
            over_255_count += total > 255
            ranked = sorted(range(layer_count), key=lambda layer: (-weights[layer], layer))
            base_id = ranked[0]
            over_id = ranked[1] if len(ranked) > 1 and weights[ranked[1]] > 0 else base_id
            if total <= 0:
                no_alpha_count += 1
                # Deterministic visual fallback; source base-map low bits are
                # retained separately because their legacy index meaning has
                # not been proven against the material table.
                base_id = over_id = 0
                blend = 0
            elif over_id == base_id:
                blend = 0
            else:
                top_total = weights[base_id] + weights[over_id]
                blend = int(math.floor((weights[over_id] / top_total) * 255.0 + 0.5)) if top_total else 0
            control = ((base_id & 0x1F) << 27) | ((over_id & 0x1F) << 22) | ((blend & 0xFF) << 14)
            struct.pack_into("<I", packed, (target_y * width + x) * 4, control)
    return bytes(packed), {
        "format": "Terrain3D control uint32 bitcast to Image.FORMAT_RF",
        "shader_layout_evidence": {"base_id_bits": "27..31", "overlay_id_bits": "22..26", "overlay_blend_bits": "14..21", "hole_bit": TERRAIN_HOLE_BIT, "auto_bit": 0, "source": "pinned Terrain3D v1.0.2 lightweight/minimum shader"},
        "adaptation": "manual_top_two_alpha_normalization",
        "adaptation_is_parity": False,
        "top_two_alpha_blend": "overlay alpha / (top alpha + overlay alpha), rounded to 0..255",
        "zero_alpha_fallback_layer": 0,
        "zero_alpha_pixels": no_alpha_count,
        "alpha_sums_over_255": over_255_count,
        "source_base_map_histogram": dict(sorted(raw_base_histogram.items())),
        "source_base_map_high_bit_flag_count": high_bit_count,
        "source_base_map_flag_semantics": "unknown; raw map retained unchanged",
        "runtime_rows_flipped": True,
        "canvas_dimensions": [width, height],
        "source_dimensions": [source_width, source_height],
        "source_offset": [TERRAIN_SOURCE_OFFSET_X, TERRAIN_SOURCE_OFFSET_Y],
        "padding_rows": padding_rows,
        "padding_hole_pixels": padding_hole_pixels,
        "padding_hole_bit": TERRAIN_HOLE_BIT,
        "runtime_control_sha256": hashlib.sha256(packed).hexdigest(),
    }


def _texture_path_for_material(reference: str, archive_root: Path | None, output_dir: Path, index: int) -> dict[str, Any]:
    resolved = resolve_asset_reference(reference, archive_root)
    if resolved is None and isinstance(reference, str) and reference and not reference.lower().endswith((".jpg", ".png", ".gif", ".bmp")):
        # A .ter may name a material without an extension (Enchanted_Megaplots: ".../terrain/grid08_B");
        # the client's texture loader tries the same extension table as DTS materials: '', .jpg, .png, .gif, .bmp.
        for extension in (".jpg", ".png", ".gif", ".bmp"):
            resolved = resolve_asset_reference(reference + extension, archive_root)
            if resolved is not None:
                break
    if resolved is None:
        return {"index": index, "source_reference": reference, "exists": False, "sha256": None, "resource_path": None}
    name = f"{index:02d}-{resolved.name}"
    destination = output_dir / "textures" / name
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(resolved.read_bytes())
    sidecar = _write_texture_import_sidecar(destination, output_dir)
    return {"index": index, "source_reference": reference, "exists": True, "source_sha256": _sha(resolved), "sha256": _sha(destination), "resource_path": str(destination.relative_to(output_dir)), "import_sidecar": str(sidecar.relative_to(output_dir)), "import_mipmaps": True, "source_file": resolved.name}


def read_control_map(path: str | Path, width: int = TERRAIN_IMPORT_WIDTH, height: int | None = None) -> dict[str, Any]:
    """Read packed Terrain3D uint32 controls stored as RF32 bit patterns."""
    data = Path(path).read_bytes()
    if height is None:
        row_bytes = width * 4
        if len(data) % row_bytes:
            raise ValueError(f"control map byte count {len(data)} is not divisible by row size {row_bytes}")
        height = len(data) // row_bytes
    expected = width * height * 4
    if len(data) != expected:
        raise ValueError(f"control map byte count {len(data)} != {expected}")
    values = list(struct.unpack(f"<{width * height}I", data))
    return {"width": width, "height": height, "channels": 1, "format": "terrain3d_uint32_bitcast_rf", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "values": values}


def _texture_record(reference: str, archive_root: Path | None) -> dict[str, Any]:
    path = resolve_asset_reference(reference, archive_root)
    return {"source_reference": reference, "resolved_file": path.name if path else None, "exists": bool(path), "sha256": _sha(path) if path else None}


def decode_empty_squares(empty_values: Iterable[int]) -> list[dict[str, int]]:
    """Decode TerrainBlock::unpackEmptySquares (0x0837116c) run-length entries."""
    runs: list[dict[str, int]] = []
    for entry in empty_values:
        start_offset = int(entry) & 0xFFFF
        runs.append({
            "entry": int(entry),
            "start_offset": start_offset,
            "x": start_offset & 0xFF,
            "y": (start_offset >> 8) & 0xFF,
            "count": int(entry) >> 16,
        })
    return runs


def _terrain_resource(record: dict[str, Any], ter_path: Path, archive_root: Path | None, output_dir: Path) -> dict[str, Any]:
    decoded = decode_ter_v5(ter_path)
    terrain_id = record["object_id"]
    terrain_dir = output_dir / "terrain" / terrain_id
    terrain_dir.mkdir(parents=True, exist_ok=True)
    height_path = terrain_dir / "height.rf32"
    control_path = terrain_dir / "control-map.bin"
    alpha_path = terrain_dir / "alpha-planes.bin"
    opaque_path = terrain_dir / "opaque-suffix.bin"
    height_bytes, height_encoding = _float_height_map_bytes(decoded["samples"], decoded["size"])
    height_path.write_bytes(height_bytes)
    controls, control_encoding = encode_terrain3d_controls(
        decoded["base_material_map"],
        decoded["alpha_maps"],
        TERRAIN_IMPORT_WIDTH,
        TERRAIN_IMPORT_HEIGHT,
        layer_count=decoded["layer_count"],
        source_width=decoded["size"],
        source_height=decoded["size"],
    )
    control_path.write_bytes(controls)
    alpha_path.write_bytes(decoded["alpha_maps"])
    opaque_path.write_bytes(ter_path.read_bytes()[decoded["opaque_suffix_offset"]:])
    properties = record["properties"]
    texture_refs = []
    for index, name in enumerate(decoded["materials"]):
        texture_refs.append(_texture_path_for_material(name, archive_root, terrain_dir, index))
    missing = [item["source_reference"] for item in texture_refs if not item.get("exists")]
    if missing:
        raise ValueError("required recovered terrain textures are missing: " + ", ".join(missing))
    extra_texture_refs: dict[str, dict[str, Any]] = {}
    for field in ("detailTexture", "bumpTexture"):
        if properties.get(field):
            reference = str(properties[field])
            resolved = resolve_asset_reference(reference, archive_root)
            if resolved is None:
                extra_texture_refs[field] = {"source_reference": reference, "exists": False, "source_sha256": None, "resource_path": None}
            else:
                destination = terrain_dir / "textures" / f"{field}-{resolved.name}"
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(resolved.read_bytes())
                sidecar = _write_texture_import_sidecar(destination, terrain_dir)
                extra_texture_refs[field] = {"source_reference": reference, "exists": True, "source_sha256": _sha(resolved), "sha256": _sha(destination), "resource_path": str(destination.relative_to(terrain_dir)), "import_sidecar": str(sidecar.relative_to(terrain_dir)), "import_mipmaps": True, "source_file": resolved.name}
            texture_refs.append({"property": field, **extra_texture_refs[field]})
    # The mission parser turns a run of numbers into a list; the source text is the
    # space-separated form (Icefall: "106206 117711 119712 187241").
    empty_source = properties.get("emptySquares", "")
    empty_raw = " ".join(str(item) for item in empty_source) if isinstance(empty_source, (list, tuple)) else str(empty_source)
    empty_tokens = [token for token in empty_raw.split() if token]
    empty_values: list[int] = []
    for token in empty_tokens:
        try:
            empty_values.append(int(token))
        except ValueError:
            record["diagnostics"].append({"level": "warning", "code": "malformed_empty_square", "source_span": record["source_span"], "value": token})
    decoded_runs = decode_empty_squares(empty_values)
    expanded_square_count = sum(run["count"] for run in decoded_runs)
    base_indices = sorted(set(decoded["base_material_map"]))
    unknown_base_indices = [index for index in base_indices if (index & 0x7F) >= len(decoded["materials"])]
    if any(index & 0x80 for index in base_indices):
        record["diagnostics"].append({"level": "warning", "code": "unknown_ter_base_map_flag", "source_span": record["source_span"], "flag_mask": "0x80", "count": control_encoding["source_base_map_high_bit_flag_count"], "message": "High bit is preserved; its source semantics remain unknown"})
    if unknown_base_indices:
        record["diagnostics"].append({"level": "warning", "code": "opaque_base_material_indices", "source_span": record["source_span"], "indices": unknown_base_indices, "message": "TER base-map values outside the material table are preserved without guessed meaning"})
    square_size = properties.get("squareSize", 1)
    try:
        square_size = float(square_size)
    except (TypeError, ValueError):
        square_size = 1.0
    source_base_path = terrain_dir / "source-base-map.bin"
    source_base_path.write_bytes(decoded["base_material_map"])
    terrain_layer_uv_scale = 2.0 / (8.0 * square_size)
    source_material_settings = {
        "source_values": {key: _jsonable(properties[key]) for key in ("squareSize", "tile", "bumpScale", "bumpOffset", "zeroBumpScale") if key in properties},
        "terrain_layer_uv_scale": terrain_layer_uv_scale,
        "terrain_layer_uv_scale_mapping": {
            "status": "binary_verified",
            "uv_scale": terrain_layer_uv_scale,
            "squares_per_tile": 8,
            "tile_world_meters": 8.0 * square_size,
            "reason": "Blender::addSourceTexture (0x08363fc0) tiles 1 repeat per 8 terrain squares; Terrain3D lightweight.gdshader multiplies uv_scale by 0.5.",
        },
        "bump_scale_mapping": {"status": "unresolved", "reason": "Source bumpScale, bumpOffset, and zeroBumpScale are preserved without guessed Terrain3D semantics."},
    }
    record["terrain"] = {
        "source_file": ter_path.name,
        "source_hash": decoded["source_sha256"],
        "materials": decoded["materials"],
        "base_material_indices": base_indices,
        "unknown_base_material_indices": unknown_base_indices,
        "control_encoding": control_encoding,
        "alpha_planes": decoded["layer_count"],
        "alpha_nonzero_bytes": sum(value > 0 for value in decoded["alpha_maps"]),
        "empty_squares": {"raw": empty_raw, "values": empty_values, "count": len(empty_values), "decoded_runs": decoded_runs, "expanded_square_count": expanded_square_count, "semantics": "binary_verified_unpackEmptySquares_0x0837116c_retained_metadata"},
        "texture_references": texture_refs,
        "source_material_settings": source_material_settings,
        "height_units": "fixed_u16_div_32",
        "height_min": decoded["min_height"],
        "height_max": decoded["max_height"],
        "source_dimensions": [decoded["size"], decoded["size"]],
        "import_dimensions": [TERRAIN_IMPORT_WIDTH, TERRAIN_IMPORT_HEIGHT],
        "control_map": {"path": str(control_path.relative_to(output_dir)), "width": TERRAIN_IMPORT_WIDTH, "height": TERRAIN_IMPORT_HEIGHT, "channels": 1, "format": "Terrain3D uint32 control bitcast to RF32", "sha256": _sha(control_path)},
        "source_base_material_map": {"path": str(source_base_path.relative_to(output_dir)), "width": decoded["size"], "height": decoded["size"], "format": "Torque raw u8 preserved source order", "sha256": hashlib.sha256(decoded["base_material_map"]).hexdigest()},
        "alpha_map": {"path": str(alpha_path.relative_to(output_dir)), "width": decoded["size"], "height": decoded["size"], "planes": decoded["layer_count"], "sha256": _sha(alpha_path)},
        "height_resource": {"path": str(height_path.relative_to(output_dir)), "samples": TERRAIN_IMPORT_WIDTH * TERRAIN_IMPORT_HEIGHT, "source_samples": decoded["size"] ** 2, "width": TERRAIN_IMPORT_WIDTH, "height": TERRAIN_IMPORT_HEIGHT, "sha256": _sha(height_path), "format": "little_endian_float32_fixed_u16_div_32_centered_512x512_canvas"},
        "padding": {"height_rows": height_encoding["padding_rows"], "height_row_count": height_encoding["padding_row_count"], "hole_bit": TERRAIN_HOLE_BIT, "control_hole_pixels": control_encoding["padding_hole_pixels"], "semantics": "deterministic edge heights marked Terrain3D holes; source emptySquares retained separately with unknown index space"},
        "opaque_suffix": {"path": str(opaque_path.relative_to(output_dir)), "bytes": opaque_path.stat().st_size, "sha256": _sha(opaque_path), "semantics": "unknown_preserved"},
        "origin_adaptation": {"source_grid_origin": terrain_grid_origins(square_size)[0], "target_grid_origin": terrain_grid_origins(square_size)[1], "source_square_size": square_size, "target_vertex_spacing": square_size, "region_size": TERRAIN_REGION_SIZE, "import_dimensions": [TERRAIN_IMPORT_WIDTH, TERRAIN_IMPORT_HEIGHT], "source_canvas_offset": [TERRAIN_SOURCE_OFFSET_X, TERRAIN_SOURCE_OFFSET_Y], "expected_regions": [[-1, -1], [0, -1], [-1, 0], [0, 0]], "axis_mapping": ["godot_x=source_x", "godot_y=source_height", "godot_z=-source_y"], "row_order": "canvas_x=128+source_x, canvas_y=384-source_y; source (0,0) maps to (-128*squareSize, +128*squareSize); padding pixels are explicit hole support", "origin_status": "binary_verified_TerrainBlock_onAdd_0x08370e3c_centered_origin"},
        "terrain3d_material_parity": "manual_approximation_no_historical_parity",
    }
    source_base_histogram = {str(value): decoded["base_material_map"].count(bytes([value])) for value in sorted(set(decoded["base_material_map"]))}
    control_words = struct.unpack(f"<{TERRAIN_IMPORT_WIDTH * TERRAIN_IMPORT_HEIGHT}I", controls)
    control_stats = {"control_pixels": len(control_words), "hole_pixels": sum(bool(value & (1 << TERRAIN_HOLE_BIT)) for value in control_words), "base_id_histogram": {}, "overlay_id_histogram": {}}
    for value in control_words:
        base_id = (value >> 27) & 0x1F
        overlay_id = (value >> 22) & 0x1F
        control_stats["base_id_histogram"][str(base_id)] = control_stats["base_id_histogram"].get(str(base_id), 0) + 1
        control_stats["overlay_id_histogram"][str(overlay_id)] = control_stats["overlay_id_histogram"].get(str(overlay_id), 0) + 1
    resource = {"schema": "ovu.terrain3d-resource.v2", "terrain_object_id": terrain_id, "source": {"mis_file": record["source_file"], "mis_source_hash": record["source_hash"], "ter_file": ter_path.name, "ter_source_hash": decoded["source_sha256"]}, "source_height_range": [decoded["min_height"], decoded["max_height"]], "source_dimensions": [decoded["size"], decoded["size"]], "height": record["terrain"]["height_resource"], "control_map": record["terrain"]["control_map"], "source_base_material_map": record["terrain"]["source_base_material_map"], "alpha_planes": record["terrain"]["alpha_map"], "materials": [{"index": index, "name": name, "texture": texture_refs[index] if index < len(texture_refs) else None} for index, name in enumerate(decoded["materials"])], "detail_texture": extra_texture_refs.get("detailTexture"), "bump_texture": extra_texture_refs.get("bumpTexture"), "source_material_settings": source_material_settings, "source_empty_squares": record["terrain"]["empty_squares"], "statistics": {"source_height_samples": len(decoded["samples"]), "source_height_min": decoded["min_height"], "source_height_max": decoded["max_height"], "source_base_material_histogram": source_base_histogram, **control_stats, "alpha_nonzero_bytes": sum(value > 0 for value in decoded["alpha_maps"]), "alpha_sums_over_255": control_encoding["alpha_sums_over_255"], "zero_alpha_pixels": control_encoding["zero_alpha_pixels"]}, "origin_adaptation": record["terrain"]["origin_adaptation"], "padding": record["terrain"]["padding"], "control_encoding": control_encoding, "diagnostics": [{"level": "warning", "code": "manual_alpha_blend_approximation", "source_span": record["source_span"], "message": "Top-two-alpha conversion targets Terrain3D's documented control layout but is not Torque material parity."}, {"level": "warning", "code": "unknown_ter_base_map_flag", "source_span": record["source_span"], "message": "Source base map high bit is preserved with unknown semantics."}, {"level": "info", "code": "opaque_ter_suffix_preserved", "source_span": record["source_span"], "bytes": decoded["opaque_suffix_bytes"]}], "status": "converted_candidate"}
    resource_path = terrain_dir / "terrain3d-resource.json"
    resource_path.write_bytes(_canonical(resource))
    record["terrain"]["resource"] = str(resource_path.relative_to(output_dir))
    return resource


def convert_world(source: str | Path, output_dir: str | Path, archive_root: str | Path | None = None,
                  *, project_root: str | Path | None = None) -> dict[str, Any]:
    """Convert one approved mission into a deterministic terrain artifact set."""
    source_path = Path(source)
    document = parse_world_records(source_path)
    errors = [item for item in document["diagnostics"] if item.get("level") == "error"]
    errors.extend(d for record in document["records"] for d in record["diagnostics"] if d.get("level") == "error")
    if errors:
        raise ValueError(f"malformed mission rejected: {len(errors)} error diagnostics")
    world_root = Path(output_dir) / document["world_id"]
    world_root.mkdir(parents=True, exist_ok=True)
    root = Path(archive_root) if archive_root else _world_root_from_mis(source_path)
    terrain_assets = []
    for record in document["records"]:
        if record["class"] != "ClientEditTerrainBlock":
            continue
        reference = record["properties"].get("terrainFile")
        ter_path = resolve_asset_reference(str(reference), root)
        if not ter_path:
            record["disposition"] = "blocked"
            record["diagnostics"].append({"level": "error", "code": "terrain_source_missing", "source_span": record["source_span"], "source_reference": reference})
            continue
        try:
            terrain_assets.append(_terrain_resource(record, ter_path, root, world_root))
        except (OSError, ValueError, UnicodeError, struct.error) as error:
            record["disposition"] = "blocked"
            record["diagnostics"].append({"level": "error", "code": "terrain_decode_failed", "source_span": record["source_span"], "message": str(error), "source_reference": reference})
    errors = [d for record in document["records"] for d in record["diagnostics"] if d.get("level") == "error"]
    if errors:
        raise ValueError(f"terrain conversion rejected: {len(errors)} error diagnostics")
    document["terrain_assets"] = terrain_assets
    document["stats"].update({"terrain_blocks": len(terrain_assets), "terrain_material_layers": sum(len(item.get("materials", [])) for item in terrain_assets), "terrain_control_maps": len(terrain_assets)})
    records_path = world_root / "world-records.json"
    records_path.write_bytes(_canonical(document))
    # The root node is the native OVTerrainRuntime that the script extends; a Node3D root cannot take that script.
    # The runtime and its Torque-split builder live under res://scripts/ so
    # client exports (which exclude tools/*) package them.
    resolved_output = Path(output_dir).resolve()
    consumer_root = Path(project_root).resolve() if project_root is not None else next(
        (parent for parent in (resolved_output, *resolved_output.parents) if (parent / "project.godot").is_file()), None)
    if consumer_root is None or not (consumer_root / "project.godot").is_file():
        raise ValueError(f"terrain scene generation requires an explicit prepared Godot consumer project: {resolved_output}")
    retired_script, current_script = TERRAIN_RUNTIME_SCRIPTS[0]
    runtime_script = consumer_root / current_script.removeprefix("res://")
    if not runtime_script.is_file() and not (consumer_root / retired_script.removeprefix("res://")).is_file():
        raise ValueError(f"prepared Godot consumer is missing the terrain runtime script: {runtime_script}")
    scene = (
        '[gd_scene load_steps=2 format=3]\n\n'
        f'[ext_resource type="Script" path="{current_script}" id="1_runtime"]\n\n'
        '[node name="TerrainWorld" type="OVTerrainRuntime"]\n'
        'script = ExtResource("1_runtime")\n'
        f'world_id = "{document["world_id"]}"\n'
        f'terrain_resource_path = "res://generated/{TERRAIN}/{document["world_id"]}/terrain/{document["terrain_assets"][0]["terrain_object_id"]}/terrain3d-resource.json"\n'
        f'world_root_path = "res://generated/{TERRAIN}/{document["world_id"]}"\n'
    ) if terrain_assets else ""
    if scene:
        (world_root / "terrain-world.tscn").write_text(scene, encoding="utf-8")
    artifact_hashes = {path.relative_to(world_root).as_posix(): _sha(path) for path in sorted(world_root.rglob("*")) if path.is_file()}
    manifest = {"schema": "ovu.artifact-set.v2", "world_id": document["world_id"], "source": document["source"], "record_count": len(document["records"]), "records": "world-records.json", "terrain_assets": terrain_assets, "artifact_hashes": artifact_hashes, "status": "partial" if any("unproven" in json.dumps(r.get("diagnostics", [])) or "unknown_ter_base_map_flag" in json.dumps(r.get("diagnostics", [])) or "manual_alpha_blend_approximation" in json.dumps(r.get("diagnostics", [])) for r in document["records"]) else "success", "capabilities": {"height": "converted_source_fixed_u16_div_32", "control_map": "terrain3d_uint32_bitcast_rf_readback", "terrain3d_material_parity": "manual_approximation_no_historical_parity", "opaque_ter_suffix": "preserved"}}
    manifest_path = world_root / "manifest.json"
    manifest_path.write_bytes(_canonical(manifest))
    blockers = [diagnostic for record in document["records"] for diagnostic in record.get("diagnostics", []) if "unproven" in str(diagnostic.get("code", "")) or "blocked" in str(diagnostic.get("code", "")) or diagnostic.get("code") in {"unknown_ter_base_map_flag", "manual_alpha_blend_approximation"}]
    return {"status": manifest["status"], "world_id": document["world_id"], "world_dir": str(world_root), "records": str(records_path), "manifest": str(manifest_path), "record_count": len(document["records"]), "terrain_count": len(terrain_assets), "artifact_set_sha256": artifact_set_hash(world_root), "changed_paths": sorted(path.relative_to(world_root).as_posix() for path in world_root.rglob("*") if path.is_file()), "blockers": blockers}


def artifact_set_hash(root: str | Path) -> str:
    """Hash paths and bytes in a package, independent of checkout location."""
    path = Path(root)
    digest = hashlib.sha256()
    for item in sorted(item for item in path.rglob("*") if item.is_file()):
        digest.update(item.relative_to(path).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(item.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def convert_worlds(sources: Iterable[str | Path], output_dir: str | Path, archive_root: str | Path | None = None) -> dict[str, Any]:
    results = [convert_world(source, output_dir, archive_root=archive_root) for source in sorted((Path(item) for item in sources), key=lambda item: item.name)]
    index = {"schema": "ovu.terrain-index.v2", "packages": [{"world_id": item["world_id"], "records": f"{item['world_id']}/world-records.json", "manifest": f"{item['world_id']}/manifest.json", "artifact_set_sha256": item["artifact_set_sha256"]} for item in results]}
    index_path = Path(output_dir) / "index.json"
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_bytes(_canonical(index))
    status = "blocked" if any(item["status"] == "blocked" for item in results) else ("partial" if any(item["status"] == "partial" for item in results) else "success")
    return {"status": status, "index": str(index_path), "packages": results, "artifact_set_sha256": artifact_set_hash(output_dir)}


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--archive-root", type=Path)
    args = parser.parse_args(argv)
    try:
        result = convert_worlds(args.sources, args.output, archive_root=args.archive_root)
    except (OSError, ValueError, UnicodeError, struct.error) as error:
        print(json.dumps({"status": "blocked", "error": str(error)}, sort_keys=True))
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
