#!/usr/bin/env python3
"""Convert source ClientEditWaterBlock records to traceable Godot surfaces."""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
from pathlib import Path
from typing import Any


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _godot_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def water_block_render_transform(record: dict[str, Any]) -> dict[str, Any]:
    """Reproduce native fluid grid placement (source x/y/z -> Godot x/-z/y).

    Native grid cells are 8 units. The recorded XY is the snapped lower corner;
    the rendered plane is centered over the quantized grid dimensions at z+scale.z.
    """
    source = record.get("source_transform") or {}
    position = source.get("position")
    scale = source.get("scale")
    if not isinstance(position, (list, tuple)) or len(position) != 3 or not isinstance(scale, (list, tuple)) or len(scale) != 3:
        props = record.get("properties") or {}
        position, scale = props.get("position"), props.get("scale")
    pos = [float(v) for v in position]
    size = [float(v) for v in scale]
    if not all(math.isfinite(v) for v in pos + size) or any(v <= 0 for v in size[:2]):
        raise ValueError("water_block_grid_transform_invalid")
    # The engine shifts source XY into the 0..2048 fluid domain, rounds to the
    # nearest cell, and clamps the origin to [0, 2048-8] units, i.e. cells 0..255.
    origin_cells = [max(0, min(255, math.trunc((pos[i] + 1024.0) / 8.0 + 0.5))) for i in (0, 1)]
    dimensions_cells = [math.trunc(size[i] / 8.0 + 0.5) for i in (0, 1)]
    if all(v <= 128 for v in dimensions_cells):
        dimensions_cells = [max(4, int(math.ceil(v / 4.0) * 4)) for v in dimensions_cells]
    else:
        dimensions_cells = [min(256, max(8, int(math.ceil(v / 8.0) * 8))) for v in dimensions_cells]
    origin = [v * 8.0 - 1024.0 for v in origin_cells]
    dimensions = [v * 8.0 for v in dimensions_cells]
    center_x = origin[0] + dimensions[0] * 0.5
    center_y = origin[1] + dimensions[1] * 0.5
    return {
        "position": [center_x, pos[2] + size[2], -center_y],
        "rotation": [0.0, 1.0, 0.0, 0.0],
        # Unit PlaneMesh (1x1 in Godot XZ) scaled to the snapped grid extent:
        # source X -> Godot X, source Y -> Godot -Z.
        "scale": [dimensions[0], 1.0, dimensions[1]],
        "grid_origin_source_xy": origin,
        "grid_dimensions_source_xy": dimensions,
        "grid_origin_cells": origin_cells,
        "grid_dimensions_cells": dimensions_cells,
        "surface_z_source": pos[2] + size[2],
    }


def _copy_liquid_texture(ref: Any, archive_root: Path, world_dir: Path, label: str) -> tuple[str, Path]:
    """Copy one liquid texture named by a mission property into `liquids/<sha256>/`.

    Returns (sha256, copied path). Raises ValueError with a `<label>_...` code when the
    reference is not a `~/data/live_assets/` path, escapes that folder, or has a format Godot
    cannot import; a missing file raises FileNotFoundError. The copy is byte-identical.
    """
    if not isinstance(ref, str) or not ref.startswith("~/data/live_assets/"):
        raise ValueError(label + "_missing_or_unsupported")
    relative = Path(ref.removeprefix("~/data/live_assets/"))
    if relative.is_absolute() or any(part in ("", ".", "..") for part in relative.parts):
        raise ValueError(label + "_reference_unsafe")
    source_texture = (archive_root / "data/live_assets" / relative).resolve(strict=True)
    asset_root = (archive_root / "data/live_assets").resolve()
    if not source_texture.is_file() or not source_texture.is_relative_to(asset_root):
        raise ValueError(label + "_not_under_live_assets")
    suffix = source_texture.suffix.lower()
    if suffix not in {".jpg", ".png", ".bmp"}:
        raise ValueError(label + "_format_not_godot_importable")
    texture_hash = _sha(source_texture)
    asset_dir = world_dir / "liquids" / texture_hash
    asset_dir.mkdir(parents=True, exist_ok=True)
    texture_path = asset_dir / (texture_hash + suffix)
    if not texture_path.exists():
        shutil.copyfile(source_texture, texture_path)
    return texture_hash, texture_path


def convert_water_block(record: dict[str, Any], archive_root: Path, world_dir: Path, project_root: Path, square_size: float | None = None) -> dict[str, Any]:
    """Copy source texture and emit one explicit shader material per WaterBlock."""
    props = record.get("properties") or {}
    texture_hash, texture_path = _copy_liquid_texture(props.get("surfaceTexture"), archive_root, world_dir, "surface_texture")
    ref = props["surfaceTexture"]
    asset_dir = texture_path.parent
    # Two client shaders: the original's simple path (UseDepthMask 0) and the depth-mask path.
    # The original's default for a missing UseDepthMask is not established in the research, so a
    # block without the field takes the depth-mask shader (the shader the client had before).
    classic = "UseDepthMask" in props and not float(props["UseDepthMask"])
    shader_path = project_root / ("scripts/source_liquids/" + ("water_block.gdshader" if classic else "water_block_depth_mask.gdshader"))
    material_path = asset_dir / ("material-" + str(record["object_id"]) + ".tres")
    opacity = float(props.get("surfaceOpacity", 1.0))
    clamp_diagnostics = []
    if not math.isfinite(opacity):
        raise ValueError("surface_opacity_out_of_range")
    if not 0.0 <= opacity <= 1.0:
        # Ancient_Cultures has a block with surfaceOpacity = "2". How the 2015 fluid renderer
        # consumes the field was not established, so the value is clamped to a valid alpha
        # and reported (UNB-071 DECISION).
        clamp_diagnostics.append({"level": "warning", "code": "surface_opacity_clamped", "source_span": record.get("source_span"), "source_value": opacity, "message": "surfaceOpacity is outside 0..1; clamped for the shader. The original use of the field is unresolved."})
        opacity = min(1.0, max(0.0, opacity))
    flow_rate = float(props.get("FlowRate", 0.0))
    flow_angle = float(props.get("FlowAngle", 0.0))
    if not math.isfinite(flow_rate) or not math.isfinite(flow_angle):
        raise ValueError("flow_fields_non_finite")
    radians = math.radians(flow_angle)
    flow = [math.cos(radians) * flow_rate, math.sin(radians) * flow_rate]
    render_transform = water_block_render_transform(record)
    texture_res = texture_path.relative_to(material_path.parent).as_posix()
    shader_res = "res://" + shader_path.relative_to(project_root).as_posix()
    env_diagnostics = []
    ext_lines = [
        f'[ext_resource type="Shader" path={_godot_quote(shader_res)} id="1_shader"]\n',
        f'[ext_resource type="Texture2D" path={_godot_quote(texture_res)} id="2_texture"]\n',
    ]
    env_params = []
    carried_env = []
    # envMapOverTexture / envMapUnderTexture: the additive env-map pass (0x5f8e87-0x5f8f4c).
    # A missing or unusable env texture drops only that parameter and reports it.
    for index, (prop, parameter) in enumerate((("envMapOverTexture", "env_map_over_texture"), ("envMapUnderTexture", "env_map_under_texture")), start=3):
        if prop not in props:
            continue
        try:
            _, env_path = _copy_liquid_texture(props[prop], archive_root, world_dir, parameter)
        except (ValueError, OSError) as error:
            env_diagnostics.append({"level": "warning", "code": "env_map_texture_not_carried", "source_span": record.get("source_span"), "property": prop, "message": str(error)})
            continue
        env_res = os.path.relpath(env_path, material_path.parent).replace(os.sep, "/")
        ext_lines.append(f'[ext_resource type="Texture2D" path={_godot_quote(env_res)} id="{index}_env"]\n')
        env_params.append(f'shader_parameter/{parameter} = ExtResource("{index}_env")\n')
        carried_env.append(prop)
    scalars = []
    for prop, parameter, default in (("envMapIntensity", "env_map_intensity", 0.0), ("SurfaceParallax", "surface_parallax", 0.0)):
        if prop in props:
            value = float(props[prop])
            if not math.isfinite(value):
                raise ValueError(parameter + "_non_finite")
            scalars.append(f"shader_parameter/{parameter} = {value:.9g}\n")
    if "UseDepthMask" in props:
        scalars.append(f'shader_parameter/use_depth_mask = {str(bool(float(props["UseDepthMask"]))).lower()}\n')
    if square_size is not None:
        if not math.isfinite(square_size) or square_size <= 0:
            raise ValueError("square_size_out_of_range")
        scalars.append(f"shader_parameter/square_size = {float(square_size):.9g}\n")
    material_path.write_text(
        '[gd_resource type="ShaderMaterial" format=3]\n\n'
        + "".join(ext_lines)
        + '\n[resource]\n'
        'shader = ExtResource("1_shader")\n'
        'shader_parameter/surface_texture = ExtResource("2_texture")\n'
        f'shader_parameter/surface_opacity = {opacity:.9g}\n'
        f'shader_parameter/flow_velocity = Vector2({flow[0]:.9g}, {flow[1]:.9g})\n'
        f'shader_parameter/tile_surface = {str(bool(props.get("tile", 1))).lower()}\n'
        + "".join(env_params) + "".join(scalars),
        encoding="utf-8",
    )
    carried = set(carried_env) | {p for p in ("envMapIntensity", "SurfaceParallax", "UseDepthMask") if p in props}
    unresolved = [
        "ShoreTexture", "envMapOverTexture", "envMapUnderTexture",
        "submergeTexture1", "submergeTexture2", "specularMaskTex", "ShoreDepth",
        "DepthGradient", "DistortGridScale", "DistortMag", "DistortTime",
        "TessSurface", "TessShore", "waveMagnitude",
        "liquidType", "FlowAngle", "FlowRate",
    ]
    unresolved = [name for name in unresolved if name not in carried]
    return {
        "schema": "ovu.source-liquid.v2",
        "source": {"source_file": record.get("source_file"), "source_hash": record.get("source_hash"), "source_span": record.get("source_span"), "object_id": record.get("object_id")},
        "source_class": "ClientEditWaterBlock",
        "source_properties": {key: props[key] for key in sorted(props)},
        "source_texture": {"reference": ref, "sha256": texture_hash, "resource_path": texture_path.relative_to(world_dir).as_posix()},
        "material_resource": material_path.relative_to(world_dir).as_posix(),
        "plane": {"mesh": "PlaneMesh", "source_transform": record.get("source_transform"), "transform": render_transform, "dimension_mapping": "native fluid grid: 8-unit cells; source XY rounded to nearest cell; rounded dimensions ceiled to 4-cell multiples through 128 cells, otherwise 8-cell multiples capped at 256; plane is centered over grid and placed at source z+scale.z; emitted as a unit PlaneMesh scaled to the snapped extent with identity rotation", "uv_mapping": "world-space XZ / 8 (one repeat per native fluid grid cell); compatibility approximation, native texture scale untraced", "native_basis": "WaterBlock ctor/update and fluid grid setup reverse-engineered in checkpoint 20261018T012856Z-native-liquid-bounds-and-ani-7b7a66"},
        "material_mapping": {"surfaceOpacity": "shader_parameter/surface_opacity", "surfaceTexture": "shader_parameter/surface_texture", "FlowRate_and_FlowAngle": "UV velocity per second; source angle is degrees; scroll sign and UV scale remain unresolved", "tile": "texture repeat toggle", "liquidType": "retained source label; no color/type remapping", "envMapOverTexture": "shader_parameter/env_map_over_texture", "envMapUnderTexture": "shader_parameter/env_map_under_texture", "envMapIntensity": "shader_parameter/env_map_intensity", "SurfaceParallax": "shader_parameter/surface_parallax", "UseDepthMask": "shader_parameter/use_depth_mask", "terrain squareSize": "shader_parameter/square_size"},
        "animation": {"status": "flow_scroll_approximation", "source_flow_rate_per_second": flow_rate, "source_flow_angle_degrees": flow_angle, "engine_parity": "texture scroll sign and UV scale unresolved"},
        "diagnostics": [*clamp_diagnostics, *env_diagnostics, {"level": "warning", "code": "water_block_engine_semantics_unresolved", "source_span": record.get("source_span"), "unresolved_source_fields": unresolved, "message": "A visible textured plane is emitted. Water volume, shoreline, depth, refraction, reflection, and exact flow semantics are not established by mission fields alone."}],
    }
