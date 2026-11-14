#!/usr/bin/env python3
"""Offline world conversion, package, overlay, and transport helpers.

The module intentionally has no networking or engine dependency. Torque ``.mis``
objects are converted into a deterministic, source-traceable World IR. Unknown
objects remain visible as diagnostics and are never silently treated as supported.
"""
from __future__ import annotations

import argparse
import binascii
import struct
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from converters.content_names import PACKAGES, resolve_layer, strip_magic, with_magic  # noqa: E402

SUPPORTED = {
    "ClientEditTerrainBlock": "terrain",
    "ClientEditTSStatic": "static",
    "ClientEditInteriorInstance": "static",
    "ClientEditWaterBlock": "static",
    "ClientEditFoliageReplicator": "static",
    "ClientEditShapeReplicator": "static",
    "ClientEditParticleEmitterNode": "static",
    "ClientEditLightObject": "static",
    "sgLightObject": "static",
    "ClientEditSun": "static",
    "ClientEditSunLight": "static",
    "ClientEditSky": "static",
    "ClientEditPoiPoint": "poi",
    "ClientEditHomeArea": "home",
    "ClientEditHomePoint": "home",
    "ClientEditPlayerBlocker": "placement",
    "ClientEditVehicleBlocker": "placement",
    "ClientEditCameraBlocker": "placement",
    "ClientEditTrigger": "placement",
    "ClientEditInteractiveObject": "placement",
    "ClientEditGameScriptObject": "placement",
}

# Torque identifiers include path punctuation; values are quoted in real fixtures.
_TOKEN_RE = re.compile(
    r"(?P<ws>\s+)|(?P<linecomment>//[^\n]*(?:\n|$))|(?P<blockcomment>/\*.*?\*/)|"
    r"(?P<string>\"(?:\\.|[^\"\\])*\")|(?P<symbol>[{}();=\[\]])|"
    r"(?P<ident>[A-Za-z_][A-Za-z0-9_$:%~./\\-]*|[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?)",
    re.DOTALL,
)

@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    start: int
    end: int
    line: int
    column: int


def _tokenize(text: str) -> list[Token]:
    out: list[Token] = []
    pos = 0
    line = 1
    col = 1
    while pos < len(text):
        match = _TOKEN_RE.match(text, pos)
        if not match:
            # Keep malformed bytes visible to the parser as an explicit token.
            out.append(Token("unknown", text[pos], pos, pos + 1, line, col))
            pos += 1
            col += 1
            continue
        value = match.group(0)
        kind = match.lastgroup or "unknown"
        start_line, start_col = line, col
        newlines = value.count("\n")
        if kind not in {"ws", "linecomment", "blockcomment"}:
            out.append(Token(kind, value, pos, match.end(), start_line, start_col))
        pos = match.end()
        if newlines:
            line += newlines
            col = len(value.rsplit("\n", 1)[-1]) + 1
        else:
            col += len(value)
    return out


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value[1:-1]
    return value


def _typed_value(raw: str) -> Any:
    """Decode common Torque scalar/vector fields while retaining unknown text."""
    value = raw.strip()
    if not value:
        return ""
    parts = value.split()
    try:
        if len(parts) in (2, 3, 4) and all(re.fullmatch(r"[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?", p) for p in parts):
            nums = [float(p) for p in parts]
            if all(n.is_integer() for n in nums):
                nums = [int(n) for n in nums]
            return nums
        if re.fullmatch(r"[-+]?\d+", value):
            return int(value)
        if re.fullmatch(r"[-+]?(?:\d+\.\d*|\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", value):
            return float(value)
    except (TypeError, ValueError):
        pass
    return value


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.tokens = _tokenize(text)
        self.pos = 0
        self.diagnostics: list[dict[str, Any]] = []

    def peek(self, offset: int = 0) -> Token | None:
        index = self.pos + offset
        return self.tokens[index] if index < len(self.tokens) else None

    def pop(self) -> Token | None:
        token = self.peek()
        if token is not None:
            self.pos += 1
        return token

    def skip_to(self, value: str) -> None:
        while self.peek() and self.peek().value != value:
            self.pop()
        if self.peek() and self.peek().value == value:
            self.pop()

    def parse(self) -> list[dict[str, Any]]:
        objects: list[dict[str, Any]] = []
        while self.peek():
            if self.peek().kind == "ident" and self.peek().value == "new":
                obj = self.object([], None)
                if obj:
                    objects.append(obj)
            else:
                self.pop()
        return objects

    def object(self, parent_path: list[str], parent: dict[str, Any] | None) -> dict[str, Any] | None:
        start = self.pop()
        if not start:
            return None
        cls = self.pop()
        if not cls or cls.kind not in {"ident", "string"}:
            self.diagnostics.append({"level": "error", "code": "malformed_object", "message": "new must be followed by a class", "line": start.line})
            self.skip_to(";")
            return None
        name = ""
        if self.peek() and self.peek().value == "(":
            self.pop()
            name_tok = self.pop()
            if name_tok and name_tok.value != ")":
                name = _unquote(name_tok.value)
                if self.peek() and self.peek().value == ")":
                    self.pop()
        if not self.peek() or self.peek().value != "{":
            self.diagnostics.append({"level": "error", "code": "missing_object_body", "class": cls.value, "line": start.line})
            return None
        self.pop()
        path_name = name or f"{cls.value}@{start.line}"
        path = parent_path + [path_name]
        props: dict[str, Any] = {}
        assignments: list[dict[str, Any]] = []
        children: list[dict[str, Any]] = []
        end = start.end
        while self.peek() and self.peek().value != "}":
            token = self.peek()
            if token.kind == "ident" and token.value == "new":
                child = self.object(path, None)
                if child:
                    children.append(child)
                    end = child.get("_end_offset", end)
                continue
            key = self.pop()
            if not key or key.kind not in {"ident", "string"}:
                self.diagnostics.append({"level": "error", "code": "malformed_assignment", "line": token.line if token else -1, "path": "/".join(path)})
                self.pop()
                continue
            # Torque dynamic fields use keys such as Arg[0]. Preserve the index in the canonical key.
            if self.peek() and self.peek().value == "[":
                self.pop()
                index_token = self.pop()
                if self.peek() and self.peek().value == "]":
                    self.pop()
                if index_token:
                    key = Token(key.kind, f"{_unquote(key.value)}[{_unquote(index_token.value)}]", key.start, index_token.end, key.line, key.column)
            if not self.peek() or self.peek().value != "=":
                # Bare fields are legal Torque booleans only when followed by ';'.
                if self.peek() and self.peek().value == ";":
                    semi = self.pop()
                    raw = "1"
                    entry = {"property": _unquote(key.value), "raw_value": raw, "value": True, "line": key.line, "column": key.column}
                    assignments.append(entry)
                    props[entry["property"]] = entry
                    end = semi.end
                    continue
                self.diagnostics.append({"level": "error", "code": "missing_assignment", "property": key.value, "line": key.line, "path": "/".join(path)})
                self.skip_to(";")
                continue
            self.pop()  # equals
            value_tokens: list[Token] = []
            value_start = self.peek().start if self.peek() else key.end
            while self.peek() and self.peek().value != ";":
                value_tokens.append(self.pop())
            semi = self.pop()
            if semi is None:
                self.diagnostics.append({"level": "error", "code": "missing_semicolon", "property": key.value, "line": key.line, "path": "/".join(path)})
                end = value_tokens and value_tokens[-1].end or key.end
            else:
                end = semi.end
            raw = " ".join(_unquote(token.value) for token in value_tokens)
            prop = _unquote(key.value)
            entry = {"property": prop, "raw_value": self.text[value_start:(semi.start if semi else end)].strip(), "value": _typed_value(raw), "line": key.line, "column": key.column, "value_start": value_start, "value_end": semi.start if semi else end}
            assignments.append(entry)
            props[prop] = entry  # deterministic last-wins effective map
        close = self.pop()
        if close is None:
            # A mission cut off at end of file (HubNight, UNB-204) is closed at end of file: a recorded deviation approved by
            # the maintainer, kept as a warning so the loss is visible. Every object is complete up to the cut.
            self.diagnostics.append({"level": "warning", "code": "unclosed_object_auto_closed", "class": cls.value, "line": start.line, "path": "/".join(path)})
        else:
            end = close.end
            if self.peek() and self.peek().value == ";":
                end = self.pop().end
        # Offset is removed by parent after span calculation; nested object still gets one.
        obj = {"class": _unquote(cls.value), "name": name, "path": "/".join(path), "properties": {k: v["value"] for k, v in sorted(props.items())}, "assignments": assignments, "children": children, "_start_offset": start.start, "_end_offset": end}
        return obj


def _flatten(objects: Iterable[dict[str, Any]], text: str, source_name: str, raw_bytes: bytes, diagnostics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    char_to_byte: list[int] = [0]
    for char in text:
        char_to_byte.append(char_to_byte[-1] + len(char.encode("utf-8")))
    ids: dict[int, str] = {}

    def assign_ids(obj: dict[str, Any]) -> None:
        start_byte = char_to_byte[obj["_start_offset"]]
        ids[id(obj)] = hashlib.sha256(f"{source_name}#{obj['path']}@{start_byte}".encode()).hexdigest()[:20]
        for child in obj.get("children", []):
            assign_ids(child)

    for root in objects:
        assign_ids(root)

    def walk(obj: dict[str, Any], parent: dict[str, Any] | None = None) -> None:
        cls = obj["class"]
        start_char = obj["_start_offset"]
        end_char = obj["_end_offset"]
        start_byte = char_to_byte[start_char]
        end_byte = char_to_byte[end_char]
        source_bytes = raw_bytes[start_byte:end_byte]
        start_line = text.count("\n", 0, start_char) + 1
        end_line = text.count("\n", 0, end_char) + 1
        kind = SUPPORTED.get(cls)
        if cls in {"SimGroup", "SimSet"}:
            kind = "hierarchy"
        disposition = "unsupported" if kind is None else ("converted_candidate" if kind in {"terrain", "static"} else "converted_source_metadata")
        span = {"start_line": start_line, "end_line": end_line, "start_offset": start_byte, "end_offset": end_byte, "char_start": start_char, "char_end": end_char, "sha256": hashlib.sha256(source_bytes).hexdigest()}
        assignments: list[dict[str, Any]] = []
        for original in obj["assignments"]:
            item = dict(original)
            if "value_start" in item:
                item["value_byte_start"] = char_to_byte[item.pop("value_start")]
            if "value_end" in item:
                item["value_byte_end"] = char_to_byte[item.pop("value_end")]
            assignments.append(item)
        props = obj["properties"]
        record: dict[str, Any] = {"id": ids[id(obj)], "path": obj["path"], "parent_id": ids[id(parent)] if parent else None, "child_ids": [ids[id(child)] for child in obj.get("children", [])], "class": cls, "kind": kind or "unsupported", "disposition": disposition, "name": obj["name"], "properties": props, "assignments": assignments, "source_span": span}
        for field in ("position", "rotation", "scale"):
            if field in props:
                record[field] = props[field]
        asset_fields = ("shapeName", "shapeFile", "interiorFile", "terrainFile", "textureName")
        refs = [{"property": field, "value": props[field]} for field in asset_fields if field in props]
        if refs:
            record["asset_references"] = refs
        if cls == "ClientEditHomeArea":
            record["area_bounds"] = {"center": props.get("position"), "rotation": props.get("rotation"), "size": props.get("scale"), "permission_policy": "manual_local_grant_default_deny"}
        if disposition == "unsupported":
            diagnostics.append({"level": "warning", "code": "unsupported_object", "class": cls, "path": obj["path"], "source_span": span, "message": f"No SLI-005 converter for {cls}; full source properties retained"})
        records.append(record)
        for child in obj.get("children", []):
            walk(child, obj)

    for root in objects:
        walk(root)
    records.sort(key=lambda record: (record["source_span"]["start_offset"], record["path"]))
    return records


def parse_builder_mis(source: str | Path) -> dict[str, Any]:
    """Parse a physical Torque builder file into canonical source-traceable IR."""
    path = Path(source)
    if not path.is_file():
        raise FileNotFoundError(f"MIS source does not exist: {path.name}")
    raw_bytes = path.read_bytes()
    try:
        text = raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as error:
        raise ValueError(f"MIS source is not valid UTF-8 at byte {error.start}") from error
    source_name = path.name
    parser = _Parser(text)
    roots = parser.parse()
    diagnostics = list(parser.diagnostics)
    records = _flatten(roots, text, source_name, raw_bytes, diagnostics)
    depth = 0
    for token in parser.tokens:
        if token.kind != "symbol":
            continue
        depth += token.value == "{"
        depth -= token.value == "}"
        if depth < 0:
            diagnostics.append({"level": "error", "code": "unbalanced_braces", "message": "closing brace appears before an opening brace", "line": token.line})
            depth = 0
    auto_closed = sum(item.get("code") == "unclosed_object_auto_closed" for item in diagnostics)
    if depth != 0:
        level = "warning" if depth == auto_closed else "error"
        diagnostics.append({"level": level, "code": "unbalanced_braces" if level == "error" else "unbalanced_braces_auto_closed", "message": f"brace depth {depth}"})
    unsupported_count = sum(record["disposition"] == "unsupported" for record in records)
    return {"schema": "ovu.world-ir.v2", "source": {"path": source_name, "name": source_name, "sha256": hashlib.sha256(raw_bytes).hexdigest(), "bytes": len(raw_bytes)}, "records": records, "diagnostics": diagnostics, "stats": {"objects": len(records), "supported": len(records) - unsupported_count, "unsupported": unsupported_count}}

def _png16_grayscale(width: int, height: int, samples: list[int]) -> bytes:
    if width <= 0 or height <= 0 or len(samples) != width * height:
        raise ValueError("invalid heightmap dimensions")
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # PNG filter: None
        for x in range(width):
            raw.extend(struct.pack(">H", int(samples[y * width + x])))
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", binascii.crc32(kind + data) & 0xffffffff)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 16, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")


def _float32_height_bytes(samples: list[int]) -> bytes:
    """Emit exact source-unit heights for Terrain3D RF import (little-endian)."""
    return b"".join(struct.pack("<f", float(sample) / 32.0) for sample in samples)


# TER v4/v5 carry 13 material-name slots and v3 carries 8 (Win 2015 0x6055c6 sets 0xd, 0x6055e6 sets 8;
# Mac 0.7.3 constructTerrainFile 0x22bab5 and 0x22bac0). Each slot is a length byte plus text and an
# empty slot is dropped; one 65536-byte layer map follows per kept name, in kept order (Win 0x605705-0x60574a).
TER_MATERIAL_SLOTS = 13
TER_SAMPLES = 256 * 256


def decode_legacy_ter_heightmap(source: str | Path) -> dict[str, Any]:
    """Decode a Torque v4/v5 terrain: heights, flag bytes, named layers with their layer maps and the two scripts.

    Layout (UNB-058 research): version byte, 65536 u16 heights, 65536 flag bytes, 13 name slots,
    one layer map per non-empty name, then u32 length plus texture script and u32 length plus
    heightfield script (Win 0x60574c-0x6057d2). Bytes after the scripts are stale and kept as the opaque suffix.
    """
    path = Path(source)
    data = path.read_bytes()
    if not data or data[0] not in (4, 5):
        raise ValueError(f"unsupported TER version: {data[0] if data else 'empty'}")
    count = TER_SAMPLES
    height_start = 1
    height_end = height_start + count * 2
    base_map_end = height_end + count
    if len(data) < base_map_end:
        raise ValueError("truncated TER height/flag section")
    samples = list(struct.unpack_from("<" + "H" * count, data, height_start))
    base_material_map = data[height_end:base_map_end]
    offset = base_map_end
    materials: list[str] = []
    for _slot in range(TER_MATERIAL_SLOTS):
        if offset >= len(data):
            raise ValueError("truncated TER material table")
        length = data[offset]
        offset += 1
        if offset + length > len(data):
            raise ValueError("invalid TER material name length")
        if length:
            materials.append(data[offset:offset + length].decode("utf-8", errors="strict"))
        offset += length
    layer_count = len(materials)
    alpha_end = offset + layer_count * count
    if alpha_end > len(data):
        raise ValueError("truncated TER layer maps")
    alpha_maps = data[offset:alpha_end]
    script_fields = "parsed"
    scripts_end = alpha_end
    try:
        if alpha_end + 4 > len(data):
            raise ValueError("truncated TER script-length fields")
        texture_script_len = struct.unpack_from("<I", data, alpha_end)[0]
        height_script_len_offset = alpha_end + 4 + texture_script_len
        if height_script_len_offset + 4 > len(data):
            raise ValueError("invalid TER texture script length")
        height_script_len = struct.unpack_from("<I", data, height_script_len_offset)[0]
        scripts_end = height_script_len_offset + 4 + height_script_len
        if scripts_end > len(data):
            raise ValueError("invalid TER height script length")
    except ValueError:
        script_fields, scripts_end = "unparsed", alpha_end
    opaque_suffix = data[scripts_end:]
    return {"version": data[0], "size": 256, "samples": samples, "base_material_map": base_material_map, "alpha_maps": alpha_maps, "materials": materials, "layer_count": layer_count, "source_sha256": hashlib.sha256(data).hexdigest(), "min_fixed": min(samples), "max_fixed": max(samples), "min_height": min(samples) / 32.0, "max_height": max(samples) / 32.0, "base_material_map_sha256": hashlib.sha256(base_material_map).hexdigest(), "alpha_maps_sha256": hashlib.sha256(alpha_maps).hexdigest(), "material_conversion": "source_maps_preserved_terrain3d_control_mapping_deferred", "opaque_suffix_offset": scripts_end, "script_fields": script_fields, "opaque_suffix_bytes": len(opaque_suffix), "opaque_suffix_sha256": hashlib.sha256(opaque_suffix).hexdigest()}


def _canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _godot_project_root(path: Path) -> Path:
    """Find the prepared consumer project containing a generated output path."""
    resolved = path.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / "project.godot").is_file():
            return candidate
    raise ValueError(f"generated output must be inside a prepared Godot consumer project: {resolved}")


def build_chunk_index(records: Iterable[dict[str, Any]], chunk_size: int = 256) -> dict[str, list[str]]:
    index: dict[str, list[str]] = {}
    for record in records:
        pos = record.get("position")
        if not isinstance(pos, list) or len(pos) < 2:
            key = "origin"
        else:
            try:
                key = f"{int(float(pos[0]) // chunk_size)}:{int(float(pos[1]) // chunk_size)}"
            except (TypeError, ValueError):
                key = "origin"
        index.setdefault(key, []).append(record["id"])
    return {key: sorted(ids) for key, ids in sorted(index.items())}


def package_world(ir: dict[str, Any], output_dir: str | Path, source_path: str | Path | None = None) -> dict[str, Any]:
    """Write a deterministic package, spatial chunks, and real Godot base PCK."""
    errors = [item for item in ir.get("diagnostics", []) if item.get("level") == "error"]
    if errors:
        raise ValueError(f"cannot package malformed world: {len(errors)} error diagnostics")
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    world_name = Path(ir["source"]["name"]).name.removesuffix(".builder.mis")
    from converters.worlds.world_poi_data import packageable_world_names  # lazy: that module imports this one
    if world_name not in packageable_world_names():
        raise ValueError(f"unapproved world package name: {world_name}")
    world_dir = root / world_name
    world_dir.mkdir(parents=True, exist_ok=True)
    terrain_assets: list[dict[str, Any]] = []
    if source_path is not None:
        source_file = Path(source_path).resolve()
        data_dir = next((parent for parent in source_file.parents if parent.name == "data" and (parent.parent / "data").is_dir()), None)
        if data_dir is None:
            raise ValueError("cannot locate the recovered data/live_assets root from the MIS source")
        onverse_root = data_dir.parent.parent
        for record in ir["records"]:
            if record["kind"] != "terrain":
                continue
            source_ref = str(record.get("properties", {}).get("terrainFile", ""))
            relative = source_ref.removeprefix("~/data/live_assets/")
            candidate = onverse_root / "data/live_assets" / relative
            if not source_ref.startswith("~/data/live_assets/") or not candidate.is_file():
                record["terrain_import_diagnostic"] = {"status": "blocked", "code": "terrain_source_missing", "source_reference": source_ref}
                continue
            try:
                terrain = decode_legacy_ter_heightmap(candidate)
                stem = "terrain-%s" % record["id"]
                float_name = f"{stem}-height.rf32"
                float_path = world_dir / float_name
                float_path.write_bytes(_float32_height_bytes(terrain["samples"]))
                alpha_name = f"{stem}-alpha.bin"
                (world_dir / alpha_name).write_bytes(terrain["alpha_maps"])
                base_name = f"{stem}-base-map.bin"
                (world_dir / base_name).write_bytes(terrain["base_material_map"])
                opaque_name = f"{stem}-opaque-suffix.bin"
                opaque_data = candidate.read_bytes()[terrain["opaque_suffix_offset"]:]
                (world_dir / opaque_name).write_bytes(opaque_data)
                texture_refs = []
                for field in ("detailTexture", "bumpTexture"):
                    ref = record.get("properties", {}).get(field)
                    if not ref:
                        continue
                    texture_path = onverse_root / "data/live_assets" / str(ref).removeprefix("~/data/live_assets/")
                    texture_refs.append({"property": field, "source_reference": ref, "exists": texture_path.is_file(), "sha256": hashlib.sha256(texture_path.read_bytes()).hexdigest() if texture_path.is_file() else None})
                asset = {key: value for key, value in terrain.items() if key not in {"samples", "base_material_map", "alpha_maps"}}
                asset.update({"source_reference": source_ref, "float_heightmap": float_name, "float_heightmap_sha256": hashlib.sha256(float_path.read_bytes()).hexdigest(), "base_material_map": base_name, "alpha_maps": alpha_name, "opaque_suffix": opaque_name, "materials": terrain["materials"], "texture_references": texture_refs, "height_units": "fixed_u16_div_32", "origin_policy": "explicit_preview_centering_assumption_minus_1024_x_and_minus_1024_y_not_source_fact"})
                record["terrain_import_diagnostic"] = {"status": "height_and_source_material_data_converted", "float_heightmap": float_name, "height_range": [terrain["min_height"], terrain["max_height"]], "material_control_mapping": "unresolved_Terrain3D_layer_mapping"}
                terrain_assets.append(asset)
            except (OSError, ValueError, UnicodeError, struct.error) as error:
                record["terrain_import_diagnostic"] = {"status": "blocked", "code": "terrain_decode_failed", "message": str(error), "source_reference": source_ref}
        # The avatar conversion sits beside the world folders when --output is
        # <consumer>/generated/packages, and under <output>/generated/packages otherwise; a consumer that still
        # uses the retired folder name is read too (converters/content_names.py).
        avatar_source = next((c for c in (root / "avatar/male-bind-pose.json", resolve_layer(root / "generated", PACKAGES) / "avatar/male-bind-pose.json") if c.is_file()), root / "avatar/male-bind-pose.json")
        if not avatar_source.is_file():
            raise ValueError("representative AvatarMale DTS conversion output is missing")
        avatar_dir = world_dir / "avatar"
        avatar_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(avatar_source, avatar_dir / avatar_source.name)
        # Decode source DTS statics once per source hash; unsupported DIF or
        # malformed shapes remain explicit diagnostics instead of proxy success.
        from converters.shapes.dts_static import convert_shape
        static_dir = world_dir / "static"
        static_dir.mkdir(parents=True, exist_ok=True)
        static_by_source: dict[str, str] = {}
        for record in ir["records"]:
            if record.get("class") != "ClientEditTSStatic":
                continue
            source_ref = str(record.get("properties", {}).get("shapeName", ""))
            if not source_ref.startswith("~/data/live_assets/"):
                record["static_import_diagnostic"] = {"status": "blocked", "code": "static_source_missing", "source_reference": source_ref}
                continue
            source_file = onverse_root / "data/live_assets" / source_ref.removeprefix("~/data/live_assets/")
            if not source_file.is_file() or source_file.suffix.lower() != ".dts":
                record["static_import_diagnostic"] = {"status": "blocked", "code": "static_source_missing", "source_reference": source_ref}
                continue
            source_hash = hashlib.sha256(source_file.read_bytes()).hexdigest()
            if source_hash not in static_by_source:
                target_name = f"{source_hash}.json"
                try:
                    convert_shape(source_file, static_dir / target_name)
                    static_by_source[source_hash] = target_name
                except Exception as error:
                    record["static_import_diagnostic"] = {"status": "blocked", "code": "static_decode_failed", "message": str(error), "source_reference": source_ref}
                    continue
            if source_hash in static_by_source:
                record["static_import_diagnostic"] = {"status": "converted_static_dts", "resource": f"static/{static_by_source[source_hash]}", "source_reference": source_ref, "source_sha256": source_hash}
    ir_bytes = _canonical_bytes(ir)
    ir_path = world_dir / "world.ir.json"
    ir_path.write_bytes(ir_bytes)
    content_hash = hashlib.sha256(ir_bytes).hexdigest()
    chunk_records: dict[str, list[dict[str, Any]]] = {}
    for record in ir["records"]:
        pos = record.get("position")
        if not isinstance(pos, list) or len(pos) < 2:
            key = "origin"
        else:
            try:
                key = f"{int(float(pos[0]) // 256)}:{int(float(pos[1]) // 256)}"
            except (TypeError, ValueError):
                key = "origin"
        chunk_records.setdefault(key, []).append(record)
    chunks_root = world_dir / "chunks"
    chunk_payloads: list[dict[str, Any]] = []
    chunks_root.mkdir(parents=True, exist_ok=True)
    for key in sorted(chunk_records):
        payload = _canonical_bytes({"schema": "ovu.chunk-payload.v2", "world": world_name, "chunk": key, "records": sorted(chunk_records[key], key=lambda item: item["id"])})
        chunk_stem = key.replace(":", "_")
        json_name = f"chunks/{chunk_stem}.json"
        zstd_name = f"chunks/{chunk_stem}.zst"
        (world_dir / json_name).write_bytes(payload)
        encoded = encode_zstd(payload)
        (world_dir / zstd_name).write_bytes(encoded)
        chunk_payloads.append({"chunk": key, "payload": json_name, "transport": zstd_name, "uncompressed_sha256": hashlib.sha256(payload).hexdigest(), "uncompressed_bytes": len(payload), "transport_sha256": hashlib.sha256(encoded).hexdigest()})
    chunk_index = {"schema": "ovu.chunk-index.v3", "world": world_name, "source_hash": content_hash, "chunk_size": 256, "chunks": chunk_payloads}
    chunk_index_path = world_dir / "chunk-index.json"
    chunk_index_path.write_bytes(_canonical_bytes(chunk_index))
    # Include the actual avatar package at a stable virtual resource path.
    pack_path, pack_entries = _run_pck_builder(world_name, root)
    pck_hash = hashlib.sha256(pack_path.read_bytes()).hexdigest()
    artifact_hashes = {path.relative_to(world_dir).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(world_dir.rglob("*")) if path.is_file() and path.name not in {"base.pck", "manifest.json", "world_manifest.json"}}
    package_manifest = {"schema": "ovu.world-package.v3", "world": world_name, "source": ir["source"], "ir_sha256": content_hash, "base_hash": pck_hash, "base_pck": "base.pck", "record_count": len(ir["records"]), "chunk_index_sha256": hashlib.sha256(chunk_index_path.read_bytes()).hexdigest(), "chunks": chunk_payloads, "terrain_assets": terrain_assets, "resource_hashes": artifact_hashes, "mount_root": f"res://world_packages/{world_name}/", "pck_sha256": pck_hash, "pck_resources": [entry["path"] for entry in pack_entries], "capabilities": {"terrain_height": "source_unit_rf32", "terrain_material_control": "blocked_unresolved_mapping", "terrain_opaque_suffix": "preserved_opaque_bytes", "static_dts": "not_yet_compiled", "avatar": "converted_static_bind_pose", "package": "compiled_godot_pck"}, "transport": {"codec": "zstd", "networking": "disabled", "integrity": "uncompressed_size_and_sha256"}}
    manifest_path = world_dir / "manifest.json"
    manifest_path.write_bytes(_canonical_bytes(package_manifest))
    project_root = _godot_project_root(Path(output_dir))
    converter_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    pin_root = resolve_layer(project_root / "generated", PACKAGES) / "dependency"
    terrain_pin = pin_root / "terrain3d-pin.json"
    dts_pin = pin_root / "dtslib-provenance.json"
    world_manifest = {"schema": "ovu.world-manifest.v2", "world": world_name, "base_pck": "base.pck", "base_pck_sha256": pck_hash, "base_hash": pck_hash, "mount_root": f"res://world_packages/{world_name}/", "source": ir["source"], "compiler": {"tool": "converters/packages/world_packages.py", "sha256": converter_hash}, "dependencies": {"terrain3d_pin_sha256": hashlib.sha256(terrain_pin.read_bytes()).hexdigest() if terrain_pin.is_file() else None, "dtslib_pin_sha256": hashlib.sha256(dts_pin.read_bytes()).hexdigest() if dts_pin.is_file() else None}, "resource_hashes": artifact_hashes, "capabilities": package_manifest["capabilities"]}
    world_manifest_path = world_dir / "world_manifest.json"
    world_manifest_path.write_bytes(_canonical_bytes(world_manifest))
    return {"world": world_name, "world_dir": str(world_dir), "manifest": str(manifest_path), "world_manifest": str(world_manifest_path), "base_pck": str(pack_path), "ir": str(ir_path), "chunk_index": str(chunk_index_path), "base_hash": pck_hash, "record_count": len(ir["records"]), "ir_sha256": content_hash}

def convert_world(source: str | Path, output_dir: str | Path) -> dict[str, Any]:
    ir = parse_builder_mis(source)
    package = package_world(ir, output_dir, source_path=source)
    package["ir_document"] = ir
    return package


def convert_worlds(sources: Iterable[str | Path], output_dir: str | Path) -> dict[str, Any]:
    results = [convert_world(source, output_dir) for source in sorted((Path(s) for s in sources), key=lambda p: p.name)]
    index = {"schema": "ovu.world-index.v3", "packages": [{"world": result["world"], "base_hash": result["base_hash"], "record_count": result["record_count"], "manifest": f"{result['world']}/manifest.json", "world_manifest": f"{result['world']}/world_manifest.json", "base_pck": f"{result['world']}/base.pck", "ir": f"{result['world']}/world.ir.json", "chunk_index": f"{result['world']}/chunk-index.json"} for result in results]}
    path = Path(output_dir) / "index.json"
    path.write_bytes(_canonical_bytes(index))
    return {"index": str(path), "packages": results}


def _candidate_home_area_bounds(base: dict[str, Any], area_id: str) -> dict[str, Any] | None:
    records = base.get("records", base.get("ir", {}).get("records", []))
    matches = [r for r in records if r.get("class") == "ClientEditHomeArea" and (r.get("id") == area_id or r.get("name") == area_id or r.get("properties", {}).get("editorName") == area_id)]
    return matches[0].get("area_bounds") if len(matches) == 1 else None


def _point_in_home_bounds(point: Any, bounds: dict[str, Any], area: str) -> bool:
    center = bounds.get("center")
    size = bounds.get("size")
    rotation = bounds.get("rotation")
    if not isinstance(point, list) or not isinstance(center, list) or not isinstance(size, list) or min(len(point), len(center), len(size)) < 3:
        raise PermissionError(f"placement bounds cannot be proven for area: {area}")
    # Torque rotations are axis-angle values. Until their HomeArea transform
    # semantics are proven, accept only the explicitly unrotated source case.
    if rotation not in (None, [], [0, 0, 0], [0, 0, 0, 0], [0.0, 0.0, 0.0, 0.0]):
        raise PermissionError(f"rotated HomeArea bounds are not yet supported: {area}")
    try:
        values = [float(point[i]) for i in range(3)]
        origin = [float(center[i]) for i in range(3)]
        extents = [abs(float(size[i])) / 2.0 for i in range(3)]
    except (TypeError, ValueError, OverflowError) as error:
        raise PermissionError(f"placement bounds are not numeric for area: {area}") from error
    if any(not (abs(values[i] - origin[i]) <= extents[i]) for i in range(3)):
        return False
    return True


def create_overlay(base: dict[str, Any], placements: Iterable[dict[str, Any]], area: str, area_permission: bool = False) -> dict[str, Any]:
    bounds = _candidate_home_area_bounds(base, area)
    if bounds is None:
        raise PermissionError(f"no unique source-defined HomeArea candidate: {area}")
    if not area_permission:
        raise PermissionError(f"local area grant denied by default: {area}")
    placements = list(placements)
    for item in placements:
        if not _point_in_home_bounds(item.get("position"), bounds, area):
            raise PermissionError(f"placement falls outside source-defined HomeArea bounds: {area}")
    base_hash = base.get("base_hash") or base.get("manifest", {}).get("base_hash")
    if not base_hash:
        raise ValueError("base package has no base_hash")
    records = [dict(item) for item in placements]
    ids = [str(item.get("id", "")) for item in records]
    if any(not item for item in ids) or len(set(ids)) != len(ids):
        raise ValueError("overlay placement ids must be present and unique")
    records.sort(key=lambda item: item["id"])
    return {"schema": "ovu.world-overlay.v2", "area": area, "area_bounds": bounds, "permission_basis": "manual_local_grant", "base_hash": base_hash, "placements": records}


def apply_overlay(base: dict[str, Any], overlay: dict[str, Any], area_permission: bool | dict[str, bool] = True) -> dict[str, Any]:
    allowed = area_permission.get(overlay.get("area"), False) if isinstance(area_permission, dict) else area_permission
    if not allowed:
        raise PermissionError(f"area permission denied: {overlay.get('area', '<unknown>')}")
    expected = base.get("base_hash") or base.get("manifest", {}).get("base_hash")
    if overlay.get("base_hash") != expected:
        raise ValueError("overlay base_hash does not match base package")
    area = str(overlay.get("area", ""))
    source_bounds = _candidate_home_area_bounds(base, area)
    if source_bounds is None or overlay.get("area_bounds") != source_bounds:
        raise PermissionError(f"overlay does not match a unique source-defined HomeArea: {area or '<unknown>'}")
    base_records = list(base.get("records", base.get("ir", {}).get("records", [])))
    existing = {str(item.get("id")) for item in base_records}
    additions = list(overlay.get("placements", []))
    ids = [str(item.get("id", "")) for item in additions]
    if any(not item for item in ids) or len(set(ids)) != len(ids) or existing.intersection(ids):
        raise ValueError("overlay contains duplicate or base-conflicting placement ids")
    for item in additions:
        if not _point_in_home_bounds(item.get("position"), source_bounds, area):
            raise PermissionError(f"overlay placement falls outside source-defined HomeArea bounds: {area}")
    merged = base_records + additions
    merged.sort(key=lambda item: (str(item.get("kind", "")), str(item.get("path", item.get("id", ""))), str(item.get("id", ""))))
    result = dict(base)
    result["records"] = merged
    result["overlay_sha256"] = hashlib.sha256(_canonical_bytes(overlay)).hexdigest()
    return result


def encode_zstd(payload: bytes | bytearray | str) -> bytes:
    """Encode with the zstd CLI when present; deterministic zlib fallback is explicit."""
    data = payload.encode() if isinstance(payload, str) else bytes(payload)
    zstd = shutil.which("zstd")
    if not zstd:
        raise RuntimeError("zstd executable is required for world package transport")
    proc = subprocess.run([zstd, "-q", "-c", "--no-check", "--no-dictID", "-T1", "-3"], input=data, stdout=subprocess.PIPE, check=True)
    return with_magic(proc.stdout)


def decode_zstd(payload: bytes) -> bytes:
    body = strip_magic(payload)
    if body is None:
        raise ValueError("unknown world package transport header")
    zstd = shutil.which("zstd")
    if not zstd:
        raise RuntimeError("zstd transport payload requires zstd executable")
    return subprocess.run([zstd, "-q", "-d", "-c"], input=body, stdout=subprocess.PIPE, check=True).stdout


def encode_chunk(payload: bytes) -> dict[str, Any]:
    compressed = encode_zstd(payload)
    return {"codec": "zstd", "payload": compressed, "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}


def decode_chunk(chunk: dict[str, Any]) -> bytes:
    payload = decode_zstd(bytes(chunk.get("payload", b"")))
    if len(payload) != int(chunk.get("bytes", -1)) or hashlib.sha256(payload).hexdigest() != chunk.get("sha256"):
        raise ValueError("chunk integrity verification failed")
    return payload


def _run_pck_builder(world_name: str, output_dir: Path) -> tuple[Path, list[dict[str, str]]]:
    project_root = _godot_project_root(output_dir)
    world_dir = output_dir.resolve() / world_name
    stage_parent = resolve_layer(project_root / "generated", PACKAGES)
    stage_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".pck-stage-", dir=stage_parent) as stage_name:
        stage = Path(stage_name)
        staged_world = stage / world_name
        shutil.copytree(world_dir, staged_world, ignore=shutil.ignore_patterns("base.pck", "world_manifest.json", "manifest.json", "pck-entries.json"))
        entries: list[dict[str, str]] = []
        for path in sorted(item for item in staged_world.rglob("*") if item.is_file()):
            entries.append({"source": "res://" + path.relative_to(project_root).as_posix(), "path": path.relative_to(staged_world).as_posix()})
        entry_list = stage / "pck-entries.json"
        entry_list.write_bytes(_canonical_bytes(entries))
        staged_pack = stage / "base.pck"
        compiler_script = project_root / "tools/compile_world_package.gd"
        if not compiler_script.is_file():
            raise ValueError(f"prepared Godot consumer is missing the world package PCK compiler: {compiler_script}")
        command = ["godot", "--headless", "--path", str(project_root), "--script", "res://tools/compile_world_package.gd", "--", world_name, "res://" + entry_list.relative_to(project_root).as_posix(), "res://" + staged_pack.relative_to(project_root).as_posix()]
        completed = subprocess.run(command, cwd=project_root, capture_output=True, text=True)
        if completed.returncode != 0:
            raise RuntimeError(f"Godot PCK build failed ({completed.returncode}):\n{completed.stdout}\n{completed.stderr}")
        if not staged_pack.is_file() or staged_pack.stat().st_size <= 0:
            raise RuntimeError("Godot PCK builder exited without publishing base.pck")
        pack_path = world_dir / "base.pck"
        shutil.copyfile(staged_pack, pack_path)
    return pack_path, entries


def _cli() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = convert_worlds(args.sources, args.output)
    print(json.dumps({"index": result["index"], "packages": [{k: v for k, v in item.items() if k != "ir_document"} for item in result["packages"]]}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
