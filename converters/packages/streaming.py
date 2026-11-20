#!/usr/bin/env python3
"""Deterministic offline world package and append-only overlay tools.

SQLite is an authoring/index format only. Runtime-facing chunk and transport
blocks are self-describing, content-checked byte formats; this module has no
Godot or live-network dependency.
"""
from __future__ import annotations

import argparse
from contextlib import closing
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import struct
import sys
import subprocess
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any, Iterable

try:
    from compression import zstd
except ImportError:  # pragma: no cover - supported hosts use Python 3.14+
    zstd = None

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from converters.content_names import STREAMING, TERRAIN, WORLD, receipt_prefixes  # noqa: E402


def _world_names() -> tuple[str, ...]:
    from converters.worlds.world_poi_data import packageable_world_names
    return packageable_world_names()


WORLD_NAMES = _world_names()
GRID_SIZE = 256
CHUNK_MAGIC = b"OVCH"
TRANSPORT_MAGIC = b"OVZ1"
CHUNK_VERSION = 1
OVERLAY_SCHEMA = Path(__file__).resolve().parent / "schemas/overlay_mutation.schema.json"
UID_REGISTRY_RECEIPT_PREFIXES = receipt_prefixes()
UID_REGISTRY_SCHEMA = "ov.resource-uid-registry/v1"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def canonical(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _zstd_compress(data: bytes) -> bytes:
    if zstd is not None:
        return zstd.compress(data, level=9)
    import subprocess
    import shutil
    exe = shutil.which("zstd")
    if not exe:
        raise RuntimeError("Zstandard support is required to produce transport blocks")
    proc = subprocess.run([exe, "-q", "-c", "--no-check", "--no-dictID", "-T1", "-9"], input=data, stdout=subprocess.PIPE, check=True)
    return proc.stdout


def _zstd_decompress(data: bytes) -> bytes:
    if zstd is not None:
        return zstd.decompress(data)
    import subprocess
    import shutil
    exe = shutil.which("zstd")
    if not exe:
        raise RuntimeError("Zstandard support is required to read transport blocks")
    return subprocess.run([exe, "-q", "-d", "-c"], input=data, stdout=subprocess.PIPE, check=True).stdout


def encode_transport(data: bytes) -> bytes:
    digest = bytes.fromhex(sha(data))
    return TRANSPORT_MAGIC + struct.pack(">Q", len(data)) + digest + _zstd_compress(data)


def decode_transport(block: bytes) -> bytes:
    if len(block) < 44 or block[:4] != TRANSPORT_MAGIC:
        raise ValueError("unknown or truncated streaming Zstandard transport block")
    size = struct.unpack(">Q", block[4:12])[0]
    expected = block[12:44]
    try:
        data = _zstd_decompress(block[44:])
    except Exception as error:
        raise ValueError("corrupt Zstandard transport block") from error
    if len(data) != size or hashlib.sha256(data).digest() != expected:
        raise ValueError("transport uncompressed size or SHA-256 mismatch")
    return data


def chunk_key(position: Any, godot: bool = False) -> str:
    if not isinstance(position, list) or len(position) < 2:
        return "origin"
    values = [float(position[0]), -float(position[2]) if godot and len(position) > 2 else float(position[1])]
    if not all(math.isfinite(x) for x in values):
        return "origin"
    return f"{math.floor(values[0] / GRID_SIZE)}:{math.floor(values[1] / GRID_SIZE)}"


def _asset_bounds_map(assets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(item["asset_id"]): item["bounds"] for item in assets if item.get("asset_id") and isinstance(item.get("bounds"), dict)}


def _world_asset_meta(world: str, records: list[dict[str, Any]], placement: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """One entry per converted DTS asset that the world asset converter actually placed.

    The world asset converter does not write a placement["assets"] table; its converted assets
    are the renderable records (asset_id = the shape reference: shapeName, or the datablock's shapeFile for an
    interactive object; renderable.asset_hash = SHA-256 of the DTS bytes; renderable.bounds = unscaled
    Godot asset-local AABB). A placement's textureFile never changes these: it travels in
    renderable.texture_override and only selects the drawn mesh variant in the world scene. The count must
    equal renderable_asset_count.
    """
    meta: dict[str, dict[str, Any]] = {}
    for record in records:
        renderable = record.get("renderable")
        asset_id = record.get("asset_id")
        if not isinstance(renderable, dict) or not asset_id:
            continue
        digest = renderable.get("asset_hash")
        if not (isinstance(digest, str) and len(digest) == 64):
            raise ValueError(f"renderable record has no asset hash: {record.get('object_id')}")
        entry: dict[str, Any] = {"asset_id": str(asset_id), "source_path": str(asset_id), "source_sha256": digest,
                                 "resource": f"generated/{WORLD}/{world}/{renderable.get('mesh', {}).get('obj') or renderable.get('collision', {}).get('shape_resource', '')}", "bounds": None}
        bounds = renderable.get("bounds") or {}
        lo, hi = bounds.get("min"), bounds.get("max")
        if bounds.get("coordinate_space") == "godot_asset_local" and isinstance(lo, list) and isinstance(hi, list) and len(lo) == 3 and len(hi) == 3 and all(math.isfinite(float(v)) for v in (*lo, *hi)):
            entry["bounds"] = {"space": "asset_local", "godot_min": [float(v) for v in lo], "godot_max": [float(v) for v in hi]}
        previous = meta.get(entry["asset_id"])
        if previous is not None and previous != entry:
            raise ValueError(f"asset {asset_id} has conflicting renderable metadata")
        meta[entry["asset_id"]] = entry
    expected = placement.get("renderable_asset_count")
    # The world asset converter counts converted assets by DTS hash; two references (for example tree_blossom_cherry.dts and
    # tree_blossom_cherry_owned.dts in Ancient_Cultures) can name byte-identical files, so count distinct hashes.
    distinct = len({entry["source_sha256"] for entry in meta.values()})
    if expected != distinct:
        raise ValueError(f"world asset renderable_asset_count {expected} disagrees with {distinct} placed assets")
    return dict(sorted(meta.items()))


def _resource_hashes(records: list[dict[str, Any]], asset_meta: dict[str, dict[str, Any]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for record in records:
        aid = record.get("asset_id")
        if not aid:
            continue
        meta = asset_meta.get(aid, {})
        digest = meta.get("source_sha256") or record.get("source_hash")
        if isinstance(digest, str) and len(digest) == 64:
            result[str(aid)] = digest
    return dict(sorted(result.items()))


def _bounds_extent(record: dict[str, Any], asset_bounds: dict[str, dict[str, Any]]) -> tuple[list[float], list[float]] | None:
    """World AABB enclosing all 8 transformed corners of the asset-local box."""
    corners = _world_corners(record, asset_bounds)
    if corners is None:
        return None
    return ([min(p[i] for p in corners) for i in range(3)], [max(p[i] for p in corners) for i in range(3)])


def _rotate_axis_angle(point: list[float], axis: list[float], angle: float) -> list[float]:
    length = math.sqrt(sum(v * v for v in axis))
    if length == 0.0 or angle == 0.0:
        return list(point)
    x, y, z = [v / length for v in axis]
    c, s = math.cos(angle), math.sin(angle)
    dot = x * point[0] + y * point[1] + z * point[2]
    cross = [y * point[2] - z * point[1], z * point[0] - x * point[2], x * point[1] - y * point[0]]
    return [point[i] * c + cross[i] * s + [x, y, z][i] * dot * (1.0 - c) for i in range(3)]


def _world_corners(record: dict[str, Any], asset_bounds: dict[str, dict[str, Any]]) -> list[list[float]] | None:
    """Godot-world corners: position + Basis(axis, angle) * (corner * scale).

    The canonical transform (terrain and world asset records) stores the axis-angle in radians in
    the standard right-handed Godot sense (Torque's -angle already applied),
    exactly what the generated scenes feed to Quaternion(axis, angle).
    """
    bounds = asset_bounds.get(str(record.get("asset_id")))
    tr = record.get("transform")
    if not isinstance(bounds, dict) or bounds.get("space") != "asset_local" or not isinstance(tr, dict):
        return None
    try:
        lo, hi = bounds["godot_min"], bounds["godot_max"]
        pos, scale, rot = tr["position"], tr["scale"], tr["rotation"]
        if len(lo) != 3 or len(hi) != 3 or len(pos) != 3 or len(scale) != 3 or len(rot) != 4:
            return None
        values = [float(x) for x in (*lo, *hi, *pos, *scale, *rot)]
        if not all(math.isfinite(x) for x in values):
            return None
        axis_length = math.sqrt(sum(float(v) ** 2 for v in rot[:3]))
        if axis_length < 1e-12 and abs(float(rot[3])) > 1e-12:
            return None
        result = []
        for x in (lo[0], hi[0]):
            for y in (lo[1], hi[1]):
                for z in (lo[2], hi[2]):
                    rotated = _rotate_axis_angle([float(x) * float(scale[0]), float(y) * float(scale[1]), float(z) * float(scale[2])], [float(v) for v in rot[:3]], float(rot[3]))
                    result.append([float(pos[i]) + rotated[i] for i in range(3)])
        return result
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _fits_area(record: dict[str, Any], bounds: dict[str, dict[str, Any]], area: dict[str, Any]) -> bool:
    corners = _world_corners(record, bounds)
    if corners is None:
        return False
    center = area["center"]
    half = [abs(float(v)) / 2.0 for v in area["size"]]
    rotation = area.get("rotation", [0, 0, 0, 0])
    axis_length = math.sqrt(sum(float(x) ** 2 for x in rotation[:3]))
    if (axis_length < 1e-12 and abs(float(rotation[3])) > 1e-9) or (axis_length >= 1e-12 and abs(axis_length - 1.0) > 1e-4):
        return False
    for point in corners:
        relative = [point[i] - center[i] for i in range(3)]
        # Verified area rotations use the same canonical radians as objects.
        local = _rotate_axis_angle(relative, rotation[:3], -float(rotation[3]))
        if any(abs(local[i]) > half[i] for i in range(3)):
            return False
    return True


def _home_areas(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {}
    for record in records:
        if record.get("class") != "ClientEditHomeArea":
            continue
        props = record.get("source_properties", {})
        name = props.get("editorName") or record.get("object_id")
        explicit = record.get("area_bounds")
        if isinstance(explicit, dict) and explicit.get("coordinate_frame") == "godot" and explicit.get("status") == "verified":
            try:
                center = [float(x) for x in explicit["center"]]
                size = [abs(float(x)) for x in explicit["size"]]
                rotation = [float(x) for x in explicit.get("rotation", [0, 0, 0, 0])]
                if len(center) == 3 and len(size) == 3 and len(rotation) == 4 and all(math.isfinite(x) for x in (*center, *size, *rotation)):
                    result[str(name)] = {"center": center, "size": size, "rotation": rotation, "source_object_id": record["object_id"], "bounds_status": "verified"}
                    continue
            except (KeyError, TypeError, ValueError, OverflowError):
                pass
        tr = record.get("source_transform") or {}
        try:
            center = [float(x) for x in tr["position"]]
            size = [abs(float(x)) for x in tr["scale"]]
            rotation = [float(x) for x in tr["rotation"]]
            if len(center) != 3 or len(size) != 3 or len(rotation) != 4 or not all(math.isfinite(x) for x in (*center, *size, *rotation)):
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        # Upstream terrain exposes source coordinates while the world asset converter transforms
        # positions to Godot [x,z,-y]. No approved area-bound adapter proves
        # that these frames align, so source areas remain authorization-uncertain.
        result[str(name)] = {"center": center, "size": size, "rotation": rotation, "source_object_id": record["object_id"], "bounds_status": "uncertain_coordinate_frame"}
    return result


def _catalog(path: Path, world: str, source: dict[str, Any], records: list[dict[str, Any]], chunks: dict[str, list[dict[str, Any]]], assets: list[dict[str, Any]], terrain_layers: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
        PRAGMA journal_mode=DELETE;
        PRAGMA synchronous=FULL;
        CREATE TABLE worlds(world_id TEXT PRIMARY KEY, source_hash TEXT NOT NULL, base_hash TEXT NOT NULL, object_count INTEGER NOT NULL);
        CREATE TABLE source_files(path TEXT PRIMARY KEY, source_hash TEXT NOT NULL, bytes INTEGER);
        CREATE TABLE assets(asset_id TEXT PRIMARY KEY, source_hash TEXT, resource_path TEXT, metadata_json TEXT NOT NULL);
        CREATE TABLE terrain_layers(terrain_object_id TEXT PRIMARY KEY, resource_hash TEXT, metadata_json TEXT NOT NULL);
        CREATE TABLE objects(object_id TEXT PRIMARY KEY, world_id TEXT NOT NULL, chunk_key TEXT NOT NULL, class TEXT NOT NULL, asset_id TEXT, permission_area_id TEXT, bounds_json TEXT, record_json TEXT NOT NULL);
        CREATE TABLE chunks(chunk_key TEXT PRIMARY KEY, payload_sha256 TEXT NOT NULL, transport_sha256 TEXT NOT NULL, uncompressed_bytes INTEGER NOT NULL, dependencies_json TEXT NOT NULL);
        CREATE TABLE chunk_dependencies(chunk_key TEXT NOT NULL, dependency TEXT NOT NULL, PRIMARY KEY(chunk_key, dependency));
        CREATE TABLE permission_areas(area_id TEXT PRIMARY KEY, bounds_json TEXT NOT NULL);
        """)
        db.execute("INSERT INTO worlds VALUES(?,?,?,?)", (world, source.get("source_hash", ""), "", len(records)))
        db.execute("INSERT INTO source_files VALUES(?,?,?)", (source.get("source_file", world + ".builder.mis"), source.get("source_hash", ""), source.get("bytes")))
        for asset in sorted(assets, key=lambda x: str(x.get("asset_id", ""))):
            db.execute("INSERT OR REPLACE INTO assets VALUES(?,?,?,?)", (asset.get("asset_id"), asset.get("source_sha256"), asset.get("resource"), canonical(asset).decode().strip()))
            source_path = asset.get("source_path")
            if source_path:
                db.execute("INSERT OR REPLACE INTO source_files VALUES(?,?,?)", (source_path, asset.get("source_sha256") or "", None))
        for terrain in sorted(terrain_layers, key=lambda x: str(x.get("terrain_object_id", ""))):
            db.execute("INSERT OR REPLACE INTO terrain_layers VALUES(?,?,?)", (terrain.get("terrain_object_id"), terrain.get("source_hash") or terrain.get("source_ter_hash"), canonical(terrain).decode().strip()))
        for record in sorted(records, key=lambda x: x["object_id"]):
            db.execute("INSERT INTO objects VALUES(?,?,?,?,?,?,?,?)", (record["object_id"], world, record["chunk_key"], record.get("class", ""), record.get("asset_id"), record.get("permission_area_id"), json.dumps(record.get("bounds"), sort_keys=True) if record.get("bounds") is not None else None, canonical(record).decode().strip()))
        for area, bounds in sorted(_home_areas(records).items()):
            db.execute("INSERT INTO permission_areas VALUES(?,?)", (area, canonical(bounds).decode().strip()))
        # chunk metadata is added by caller after binary outputs are assembled
        db.commit()


def _encode_chunk(world: str, key: str, base_hash: str, records: list[dict[str, Any]], resource_hashes: dict[str, str], dependencies: list[str]) -> tuple[bytes, bytes, dict[str, Any]]:
    ordered = sorted(records, key=lambda r: r["object_id"])
    payload = bytearray(b"OVR1" + struct.pack(">I", len(ordered)))
    for record in ordered:
        encoded = canonical(record)
        payload.extend(struct.pack(">HI", 1, len(encoded)))  # type 1: WorldObjectRecord JSON body
        payload.extend(encoded)
    payload = bytes(payload)
    header = {"magic": "OVCH", "version": CHUNK_VERSION, "world_id": world, "chunk_key": key, "base_hash": base_hash, "uncompressed_bytes": len(payload), "payload_sha256": sha(payload), "resource_hashes": resource_hashes, "dependencies": dependencies}
    header_bytes = canonical(header)
    binary = CHUNK_MAGIC + struct.pack(">HI", CHUNK_VERSION, len(header_bytes)) + header_bytes + struct.pack(">I", len(payload)) + payload
    transport = encode_transport(binary)
    manifest = {"world_id": world, "base_hash": base_hash, "chunk_key": key, "resource_hashes": resource_hashes, "uncompressed_bytes": len(payload), "payload_sha256": sha(payload), "transport_sha256": sha(transport), "dependencies": dependencies}
    return binary, transport, manifest


def _encode_chunk_job(arguments: tuple) -> tuple[bytes, bytes, dict[str, Any]]:
    return _encode_chunk(*arguments)


def encode_chunks(world: str, base_hash: str, groups: dict[str, list[dict[str, Any]]],
                  asset_meta: dict[str, Any], workers: int = 1) -> list[tuple[str, bytes, bytes, dict[str, Any]]]:
    """Prepare isolated chunk bytes and return canonical key order.

    Workers never write output files or authoring state. An encoder failure
    yields no completed batch. One-worker mode uses the same encoder directly.
    """
    if isinstance(workers, bool) or not isinstance(workers, int) or not 1 <= workers <= 64:
        raise ValueError("workers must be an integer in 1..64")
    keys = sorted(groups)
    jobs = []
    for key in keys:
        hashes = _resource_hashes(groups[key], asset_meta)
        jobs.append((world, key, base_hash, groups[key], hashes, sorted(hashes)))
    if workers == 1 or len(jobs) < 2:
        results = [_encode_chunk_job(job) for job in jobs]
    else:
        with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as executor:
            results = list(executor.map(_encode_chunk_job, jobs))
    return [(key, *result) for key, result in zip(keys, results)]


class ImportProvenanceError(ValueError):
    """A packaged Godot import product cannot be tied to its source and params."""


# variants/ (metadata of the retextured mesh variants) is converter output only: the scene, catalog and static
# collision never read it, and the variant mesh, materials and textures it describes live under renderables/.
PACKAGED_WORLD_ASSET_DIRS = ("assets", "renderables", "collisions", "interior_assets", "interior_renderables", "interior_lightmaps", "terrain_lightmap", "liquids", "blockers", "sky")
LIQUID_SHADERS = ("water_block.gdshader", "water_block_depth_mask.gdshader")  # classic (UseDepthMask 0) and depth-mask liquid shaders
GODOT_HOST_SIDECARS = (".import", ".uid")


def _parse_godot_cfg(text: str) -> dict[str, dict[str, str]]:
    """Parse Godot ConfigFile text into raw (unevaluated) value strings."""
    sections: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    pending_key = ""
    pending: list[str] = []
    depth = 0
    for line in text.splitlines():
        if pending:
            pending.append(line)
            depth += line.count("{") + line.count("[") - line.count("}") - line.count("]")
            if depth <= 0:
                current[pending_key] = "\n".join(pending); pending = []
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        if stripped.startswith("[") and stripped.endswith("]") and "=" not in stripped:
            current = sections.setdefault(stripped[1:-1], {}); continue
        if current is None or "=" not in line:
            raise ImportProvenanceError(f"unparseable import line: {line!r}")
        key, value = line.split("=", 1)
        depth = value.count("{") + value.count("[") - value.count("}") - value.count("]")
        if depth > 0:
            pending_key, pending = key.strip(), [value]
        else:
            current[key.strip()] = value
    if pending:
        raise ImportProvenanceError("unterminated multi-line import value")
    return sections


def _load_editor_import_md5(project_root: Path) -> dict[str, str]:
    """res:// path -> md5 of the .import file recorded by the editor at import time.

    Godot's filesystem cache stores, per imported file, the MD5 of the .import
    sidecar (including [params]) that produced the current products; a
    mismatch means the sidecar changed after the last import.
    """
    # Godot writes the cache through a temporary file named filesystem_cache<N>-<random>; an
    # interrupted import leaves it behind with stale content. Only the versioned cache counts.
    caches = sorted((p for p in (project_root / ".godot/editor").glob("filesystem_cache*") if re.fullmatch(r"filesystem_cache\d+", p.name)),
                    key=lambda p: int(p.name.removeprefix("filesystem_cache")))
    if not caches:
        raise ImportProvenanceError("Godot editor filesystem cache is missing; run a headless --import first")
    result: dict[str, str] = {}
    directory = ""
    for line in caches[-1].read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("::res://"):
            directory = line.split("::")[1]
            continue
        fields = line.split("::")
        if len(fields) < 8 or not directory:
            continue
        packed = next((f for f in fields if "<>" in f), "")
        parts = packed.split("<>")
        if len(parts) > 5 and len(parts[5]) == 32:
            result[directory + fields[0]] = parts[5]
    return result


def _normalized_remap(import_file: Path, project_root: Path, editor_md5: dict[str, str]) -> tuple[bytes, list[str], dict[str, Any]]:
    """Canonical runtime remap bytes plus verified product list and provenance."""
    raw = import_file.read_bytes()
    cfg = _parse_godot_cfg(raw.decode("utf-8"))
    remap, deps, params = cfg.get("remap", {}), cfg.get("deps", {}), cfg.get("params", {})
    source = project_root / import_file.relative_to(project_root).as_posix()[: -len(".import")]
    res_source = "res://" + source.relative_to(project_root).as_posix()
    importer, kind = remap.get("importer"), remap.get("type")
    path_keys = sorted(k for k in remap if k == "path" or k.startswith("path."))
    if not importer or not kind or not path_keys:
        raise ImportProvenanceError(f"import remap lacks importer/type/path: {res_source}")
    unquote = lambda value: json.loads(value.strip())
    products = sorted({unquote(remap[k]) for k in path_keys})
    dest_files = json.loads(deps["dest_files"]) if "dest_files" in deps else products
    if any(not p.startswith("res://.godot/imported/") for p in [*products, *dest_files]) or set(products) - set(dest_files):
        raise ImportProvenanceError(f"import products are outside .godot/imported or not listed in dest_files: {res_source}")
    if json.loads(deps.get("source_file", json.dumps(res_source))) != res_source:
        raise ImportProvenanceError(f"import sidecar names a different source file: {res_source}")
    if editor_md5.get(res_source) != hashlib.md5(raw).hexdigest():
        raise ImportProvenanceError(f"import sidecar changed after the products were imported (editor cache import_md5 mismatch): {res_source}")
    stem = re.sub(r"\.[A-Za-z0-9]+(\.[A-Za-z0-9]+)?$", "", dest_files[0].rsplit("/", 1)[-1])
    md5_file = project_root / ".godot/imported" / (stem + ".md5")
    if not re.fullmatch(r".+-[0-9a-f]{32}", stem) or not md5_file.is_file():
        raise ImportProvenanceError(f"import md5 record is missing: {res_source}")
    md5_cfg = {k.strip(): json.loads(v) for k, v in (line.split("=", 1) for line in md5_file.read_text(encoding="utf-8").splitlines() if "=" in line)}
    product_bytes = {p: (project_root / p.removeprefix("res://")).read_bytes() for p in dict.fromkeys(dest_files)}
    if md5_cfg.get("source_md5") != hashlib.md5(source.read_bytes()).hexdigest():
        raise ImportProvenanceError(f"import products were produced from different source bytes: {res_source}")
    if md5_cfg.get("dest_md5") != hashlib.md5(b"".join(product_bytes[p] for p in dest_files)).hexdigest():
        raise ImportProvenanceError(f"import products differ from what the importer recorded: {res_source}")
    lines = ["[remap]", "", f"importer={remap['importer'].strip()}", f"type={remap['type'].strip()}"]
    lines += [f"{k}={remap[k].strip()}" for k in path_keys]
    if "metadata" in remap:
        lines.append("metadata=" + remap["metadata"].strip())
    normalized = ("\n".join(lines) + "\n").encode("utf-8")
    params_canonical = {k: v.strip() for k, v in sorted(params.items())}
    provenance = {"source": res_source, "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                  "importer": unquote(remap["importer"]), "type": unquote(remap["type"]), "remap_keys": path_keys,
                  "params": params_canonical, "params_sha256": hashlib.sha256(canonical(params_canonical)).hexdigest(),
                  "products": [{"path": p, "sha256": hashlib.sha256(product_bytes[p]).hexdigest(), "bytes": len(product_bytes[p])} for p in products],
                  "remap_sha256": hashlib.sha256(normalized).hexdigest(),
                  "evidence": "editor import_md5 == md5(.import); .md5 source_md5 == md5(source); dest_md5 == md5(dest_files bytes)"}
    return normalized, products, provenance


def _godot_version(godot: str) -> str:
    completed = subprocess.run([godot, "--headless", "--version"], capture_output=True, text=True)
    version = completed.stdout.strip().splitlines()[-1] if completed.stdout.strip() else ""
    if completed.returncode != 0 or not version:
        raise RuntimeError("unable to read the Godot version used for import products")
    return version


def _package_plan(world: str, root: Path, project_root: Path, manifest7: dict[str, Any], staging_root: Path) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    """Exact PCK entries; content depends only on source-derived files.

    Host sidecars (.import/.uid) are never copied. Each packaged file that has
    an import sidecar gets a canonical remap synthesized into staging_root and
    its verified .godot/imported products. A uid or formatting rewrite of a
    sidecar therefore cannot change the package; a parameter change is only
    accepted after a real reimport, and then shows up as changed products and
    params in the recorded provenance.
    """
    entries: list[dict[str, str]] = []
    provenance: list[dict[str, Any]] = []
    asset_dir = root / f"generated/{WORLD}/{world}"
    editor_md5 = _load_editor_import_md5(project_root)
    packaged: list[Path] = []
    for rel in PACKAGED_WORLD_ASSET_DIRS:
        folder = asset_dir / rel
        if folder.is_dir():
            for source in sorted(p for p in folder.rglob("*") if p.is_file()):
                if source.name.endswith(GODOT_HOST_SIDECARS) or source.name == ".DS_Store":
                    continue
                packaged.append(source)
    for name in ("world_object_records.json", "placement_manifest.json"):
        packaged.append(asset_dir / name)
    terrain_dir = root / f"generated/{TERRAIN}/{world}"
    packaged.extend(terrain_dir / name for name in ("manifest.json", "world-records.json"))
    placement_doc = json.loads((asset_dir / "placement_manifest.json").read_text())
    world_scene = placement_doc.get("world_scene")
    if isinstance(world_scene, str) and world_scene and (asset_dir / world_scene).is_file():
        packaged.append(asset_dir / world_scene)
    # Terrain artifacts: the runtime loads its textures through
    # ResourceLoader, so they get the same canonical remaps and products.
    for relative in sorted(manifest7.get("artifact_hashes", {})):
        source = root / f"generated/{TERRAIN}/{world}" / relative
        if (relative == "terrain-world.tscn" or relative.startswith("terrain/")) and source.is_file() and not source.name.endswith(GODOT_HOST_SIDECARS):
            packaged.append(source)
    # World scenes reference these generated compatibility behaviors directly.
    # Dependency detection only; the record document itself is validated where it is compiled.
    records8 = json.loads((asset_dir / "world_object_records.json").read_text()).get("records", [])
    if any(record.get("liquid_renderable") for record in records8):
        packaged.extend(root / "scripts/source_liquids" / name for name in LIQUID_SHADERS)
    if any(record.get("renderable", {}).get("mesh", {}).get("uv_animation") for record in records8):
        packaged.append(root / "scripts/source_liquids/dts_uv_animation.gd")
    products: set[str] = set()
    for source in packaged:
        logical = source.relative_to(root).as_posix()
        entries.append({"source": "res://" + source.relative_to(project_root).as_posix(), "path": logical})
        sidecar = source.with_name(source.name + ".import")
        if sidecar.is_file():
            normalized, product_paths, record = _normalized_remap(sidecar, project_root, editor_md5)
            staged = staging_root / (logical + ".import")
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(normalized)
            entries.append({"source": str(staged), "path": logical + ".import"})
            products.update(product_paths)
            provenance.append(record)
    for product in sorted(products):
        logical = product.removeprefix("res://")
        entries.append({"source": product, "path": logical})
    entries.sort(key=lambda e: e["path"])
    if len({e["path"] for e in entries}) != len(entries):
        raise ValueError("duplicate package destination path")
    return entries, sorted(provenance, key=lambda r: r["source"])


def _package_sources(world: str, root: Path, manifest7: dict[str, Any]) -> list[Path]:
    """Select the source closure used by private conversion and final packing."""
    asset_dir = root / f"generated/{WORLD}/{world}"
    packaged: list[Path] = []
    for relative in PACKAGED_WORLD_ASSET_DIRS:
        folder = asset_dir / relative
        if folder.is_dir():
            packaged.extend(source for source in sorted(folder.rglob("*"))
                            if source.is_file() and not source.name.endswith(GODOT_HOST_SIDECARS)
                            and source.name != ".DS_Store")
    for name in ("world_object_records.json", "placement_manifest.json"):
        packaged.append(asset_dir / name)
    terrain_dir = root / f"generated/{TERRAIN}/{world}"
    packaged.extend(terrain_dir / name for name in ("manifest.json", "world-records.json"))
    placement = json.loads((asset_dir / "placement_manifest.json").read_text())
    scene = placement.get("world_scene")
    if isinstance(scene, str) and scene and (asset_dir / scene).is_file():
        packaged.append(asset_dir / scene)
    for relative in sorted(manifest7.get("artifact_hashes", {})):
        source = root / f"generated/{TERRAIN}/{world}" / relative
        if (relative == "terrain-world.tscn" or relative.startswith("terrain/")) and source.is_file() and not source.name.endswith(GODOT_HOST_SIDECARS):
            packaged.append(source)
    records = json.loads((asset_dir / "world_object_records.json").read_text()).get("records", [])
    if any(record.get("liquid_renderable") for record in records):
        packaged.extend(root / "scripts/source_liquids" / name for name in LIQUID_SHADERS)
    if any(record.get("renderable", {}).get("mesh", {}).get("uv_animation") for record in records):
        packaged.append(root / "scripts/source_liquids/dts_uv_animation.gd")
    return packaged


def package_entry_digest(entries: list[dict[str, str]], project_root: Path) -> str:
    """SHA-256 over (destination path, content sha256) for every package entry."""
    digest = hashlib.sha256()
    for entry in entries:
        source = entry["source"]
        path = project_root / source.removeprefix("res://") if source.startswith("res://") else Path(source)
        digest.update(f"{entry['path']}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\n".encode())
    return digest.hexdigest()


def _parse_uid_registry_receipt(output: str, world: str, entries: list[dict[str, str]], project_root: Path) -> dict[str, Any]:
    """Validate the compiler's final PCK closure receipt.

    The Python package plan describes source entries before the compiler adds
    the generated UID registry. Keep that provenance distinct from this
    compiler-reported final closure; the latter is authoritative for the PCK.
    """
    lines = [line[len(prefix):] for line in output.splitlines()
             for prefix in UID_REGISTRY_RECEIPT_PREFIXES if line.startswith(prefix)]
    if len(lines) != 1:
        raise RuntimeError("Godot PCK compiler must emit exactly one UID registry receipt")
    try:
        receipt = json.loads(lines[0])
    except json.JSONDecodeError as error:
        raise RuntimeError("Godot PCK compiler emitted malformed UID registry receipt JSON") from error
    expected_path = f"res://generated/{WORLD}/{world}/resource-uids.json"
    if not isinstance(receipt, dict) or set(receipt) != {
        "schema", "world_id", "registry_path", "registry_sha256", "entry_count", "entry_sha256"
    }:
        raise RuntimeError("Godot PCK compiler emitted an invalid UID registry receipt shape")
    if receipt["schema"] != UID_REGISTRY_SCHEMA or receipt["world_id"] != world:
        raise RuntimeError("Godot PCK compiler UID registry receipt has an unexpected schema or world")
    if receipt["registry_path"] != expected_path:
        raise RuntimeError("Godot PCK compiler UID registry path does not match the requested world")
    if not isinstance(receipt["entry_count"], int) or isinstance(receipt["entry_count"], bool) or receipt["entry_count"] != len(entries) + 1:
        raise RuntimeError("Godot PCK compiler final entry count does not match the source closure plus registry")
    for field in ("registry_sha256", "entry_sha256"):
        if not isinstance(receipt[field], str) or not _SHA256_RE.fullmatch(receipt[field]):
            raise RuntimeError(f"Godot PCK compiler UID registry receipt has an invalid {field}")
    final_digest = hashlib.sha256()
    final_entries = [(entry["path"], entry.get("source")) for entry in entries]
    final_entries.append((expected_path.removeprefix("res://"), None))
    for path, source in sorted(final_entries):
        entry_hash = receipt["registry_sha256"] if source is None else sha(
            (project_root / source.removeprefix("res://") if source.startswith("res://") else Path(source)).read_bytes()
        )
        final_digest.update(f"{path}\0{entry_hash}\n".encode())
    if final_digest.hexdigest() != receipt["entry_sha256"]:
        raise RuntimeError("Godot PCK compiler final entry digest does not match the source closure and registry bytes")
    return receipt


def _build_godot_pck(world: str, out: Path, root: Path, placement: dict[str, Any], manifest7: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """Pack immutable source-converted resources through Godot PCKPacker."""
    godot = shutil.which("godot") or shutil.which("godot4")
    if not godot:
        raise RuntimeError("Godot executable is required for a mountable base.pck")
    project_root = root.resolve()
    if not (project_root / "project.godot").is_file():
        raise ValueError(f"input_root must be the prepared Godot consumer (missing project.godot): {project_root}")
    work = Path(tempfile.mkdtemp(prefix=f"stream-pck-{world}-"))
    try:
        staging_root = work / "staging"
        entries, provenance = _package_plan(world, root, project_root, manifest7, staging_root)
        source_entry_digest = package_entry_digest(entries, project_root)
        import_provenance = {"godot_version": _godot_version(godot), "remap_count": len(provenance),
                             # These historical fields describe the Python source-entry set, before
                             # compile_streaming_package.gd adds its generated registry entry.
                             "package_entry_count": len(entries), "package_entry_sha256": source_entry_digest,
                             "entries": provenance}
        entry_path = work / f"{world}.pck-entries.json"
        entry_path.write_bytes(canonical(entries))
        destination = work / f"{world}.pck"
        log_root = Path(tempfile.gettempdir()) / "stream-pck-logs"
        log_root.mkdir(parents=True, exist_ok=True)
        run_tag = f"{world}-{time.time_ns()}"
        compiler_script = project_root / "tools/compile_streaming_package.gd"
        if not compiler_script.is_file():
            raise ValueError(f"prepared Godot consumer is missing the streaming PCK compiler: {compiler_script}")
        command = [godot, "--headless", "--log-file", str(log_root / f"{run_tag}.godot.log"), "--path", str(project_root), "--script", "res://tools/compile_streaming_package.gd", "--", world, str(entry_path), str(destination), str(staging_root)]
        completed = subprocess.run(command, capture_output=True, text=True)
        (log_root / f"{run_tag}.stdout").write_text(completed.stdout, encoding="utf-8")
        (log_root / f"{run_tag}.stderr").write_text(completed.stderr, encoding="utf-8")
        (log_root / f"{run_tag}.exit-code").write_text(str(completed.returncode) + "\n", encoding="ascii")
        engine_log_path = log_root / f"{run_tag}.godot.log"
        engine_log = engine_log_path.read_text(encoding="utf-8", errors="replace") if engine_log_path.is_file() else ""
        diagnostic_lines = [line for line in (completed.stdout + "\n" + completed.stderr + "\n" + engine_log).splitlines() if "ERROR:" in line or "SCRIPT ERROR:" in line]
        (log_root / f"{run_tag}.diagnostics.json").write_bytes(canonical({"world": world, "exit_code": completed.returncode, "pck_created": destination.is_file() and destination.stat().st_size > 0, "engine_error_count": len(diagnostic_lines), "engine_errors": diagnostic_lines}))
        if completed.returncode != 0 or not destination.is_file() or not destination.stat().st_size:
            raise RuntimeError(f"Godot PCKPacker failed; raw diagnostics preserved under {log_root}/{run_tag}.*")
        receipt = _parse_uid_registry_receipt(completed.stdout, world, entries, project_root)
        import_provenance.update({
            "final_pck_entry_count": receipt["entry_count"],
            "final_pck_entry_sha256": receipt["entry_sha256"],
            "uid_registry_path": receipt["registry_path"],
            "uid_registry_sha256": receipt["registry_sha256"],
        })
        shutil.copyfile(destination, out / "base.pck")
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return sha((out / "base.pck").read_bytes()), import_provenance


def decode_chunk(binary: bytes, expected_base_hash: str | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if len(binary) < 14 or binary[:4] != CHUNK_MAGIC:
        raise ValueError("unknown or truncated typed chunk")
    version, header_size = struct.unpack(">HI", binary[4:10])
    if version != CHUNK_VERSION or 10 + header_size + 4 > len(binary):
        raise ValueError("unsupported or truncated typed chunk header")
    header = json.loads(binary[10:10 + header_size])
    offset = 10 + header_size
    payload_size = struct.unpack(">I", binary[offset:offset + 4])[0]
    payload = binary[offset + 4:]
    if payload_size != len(payload) or len(payload) != header.get("uncompressed_bytes") or sha(payload) != header.get("payload_sha256"):
        raise ValueError("typed chunk payload size or hash mismatch")
    if expected_base_hash and header.get("base_hash") != expected_base_hash:
        raise ValueError("typed chunk belongs to a different immutable base")
    if len(payload) < 8 or payload[:4] != b"OVR1":
        raise ValueError("unknown typed record payload")
    count = struct.unpack(">I", payload[4:8])[0]
    records = []
    cursor = 8
    for _ in range(count):
        if cursor + 6 > len(payload):
            raise ValueError("truncated typed record payload")
        record_type, size = struct.unpack(">HI", payload[cursor:cursor + 6])
        cursor += 6
        if record_type != 1 or cursor + size > len(payload):
            raise ValueError("unknown or truncated typed record")
        record = json.loads(payload[cursor:cursor + size])
        cursor += size
        if not isinstance(record, dict):
            raise ValueError("typed world object record must be a JSON object")
        records.append(record)
    if cursor != len(payload) or [r.get("object_id") for r in records] != sorted(r.get("object_id") for r in records):
        raise ValueError("typed chunk record order is invalid")
    return header, records


def compile_world(world: str, output_root: str | Path, input_root: str | Path | None = None, *, workers: int = 1) -> dict[str, Any]:
    if world not in WORLD_NAMES:
        raise ValueError(f"world is outside approved streaming set: {world}")
    if input_root is None:
        raise ValueError("input_root is required and must identify the prepared Godot consumer")
    root = Path(input_root).resolve()
    if not (root / "project.godot").is_file():
        raise ValueError(f"input_root must identify a prepared Godot consumer (missing project.godot): {root}")
    out = Path(output_root) / world
    out.mkdir(parents=True, exist_ok=True)
    records7 = json.loads((root / f"generated/{TERRAIN}/{world}/world-records.json").read_text())
    manifest7 = json.loads((root / f"generated/{TERRAIN}/{world}/manifest.json").read_text())
    records8doc = json.loads((root / f"generated/{WORLD}/{world}/world_object_records.json").read_text())
    placement = json.loads((root / f"generated/{WORLD}/{world}/placement_manifest.json").read_text())
    if records7.get("world_id") != world or records8doc.get("world_id") != world or placement.get("world_id") != world:
        raise ValueError("terrain and world asset world identity mismatch")
    records = sorted(records8doc["records"], key=lambda r: str(r["object_id"]))
    if len({r["object_id"] for r in records}) != len(records):
        raise ValueError("duplicate stable object IDs in canonical world asset records")
    for r in records:
        if r.get("world_id") != world:
            raise ValueError("record world identity mismatch")
        godot_transform = r.get("transform")
        if not isinstance(godot_transform, dict):
            raise ValueError(f"record has no canonical Godot transform: {r.get('object_id')}")
        r["chunk_key"] = chunk_key(godot_transform.get("position"), godot=True)
    asset_meta = _world_asset_meta(world, records, placement)
    groups: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        groups.setdefault(record["chunk_key"], []).append(record)
    # Base identity binds the immutable source records, upstream artifact hashes,
    # and fixed chunking rules before per-chunk framing is added.
    pck_hash, import_provenance = _build_godot_pck(world, out, root, placement, manifest7)
    base_hash = pck_hash
    chunks_dir = out / "chunks"
    transport_dir = out / "transport"
    chunks_dir.mkdir(parents=True, exist_ok=True)
    transport_dir.mkdir(parents=True, exist_ok=True)
    chunk_entries = []
    chunk_files: dict[str, dict[str, Any]] = {}
    for key, binary, transport, entry in encode_chunks(world, base_hash, groups, asset_meta, workers):
        filename = key.replace(":", "_") + ".ovch"
        tfilename = key.replace(":", "_") + ".ovz"
        (chunks_dir / filename).write_bytes(binary)
        (transport_dir / tfilename).write_bytes(transport)
        chunk_entries.append(entry)
        chunk_files[key] = {"chunk": f"chunks/{filename}", "transport": f"transport/{tfilename}", "binary_sha256": sha(binary), "record_count": len(groups[key])}
    manifest = {"schema": "ovu.catalog-manifest.v2", "world_id": world, "base_hash": base_hash, "base_package": "base.pck", "base_package_sha256": base_hash, "chunk_size": GRID_SIZE, "source": records7["source"], "upstream": {"artifacts": manifest7["artifact_hashes"], "records_sha256": sha((root / f"generated/{WORLD}/{world}/world_object_records.json").read_bytes())}, "record_count": len(records), "asset_count": len(asset_meta), "chunks": chunk_entries, "chunk_files": chunk_files, "runtime_dependencies": [], "sqlite_role": "compiler_authoring_index_only", "import_provenance": import_provenance, "excluded": ["live_networking", "authenticated_multiplayer", "server_arbitration", "owner_acceptance"]}
    (out / "catalog-manifest.json").write_bytes(canonical(manifest))
    catalog_path = out / "world_catalog.sqlite"
    _catalog(catalog_path, world, records7["source"], records, groups, list(asset_meta.values()), records7.get("terrain_assets", []))
    with closing(sqlite3.connect(catalog_path)) as db:
        db.execute("UPDATE worlds SET base_hash=?", (base_hash,))
        for entry in chunk_entries:
            db.execute("INSERT INTO chunks VALUES(?,?,?,?,?)", (entry["chunk_key"], entry["payload_sha256"], entry["transport_sha256"], entry["uncompressed_bytes"], canonical(entry["dependencies"]).decode().strip()))
            db.executemany("INSERT INTO chunk_dependencies VALUES(?,?)", [(entry["chunk_key"], dep) for dep in entry["dependencies"]])
        db.commit()
    return {"world": world, "directory": str(out), "base_hash": base_hash, "manifest": str(out / "catalog-manifest.json"), "catalog": str(catalog_path), "record_count": len(records), "chunk_count": len(chunk_entries)}


class OverlayStore:
    """Append-only local JSONL overlay with deterministic in-memory replay."""
    REQUIRED = {"world_id", "base_hash", "chunk_key", "mutation_id", "player_id", "permission_area_id", "asset_id", "transform", "action", "sequence"}

    def __init__(self, root: str | Path, world: str, base_hash: str, records: list[dict[str, Any]], assets: list[dict[str, Any]]):
        self.root, self.world, self.base_hash = Path(root), world, base_hash
        self.records = records
        self.assets = {str(a["asset_id"]): a for a in assets if a.get("asset_id")}
        self.areas = _home_areas(records)
        self.local_grants: set[tuple[str, str]] = set()

    def grant_area(self, player_id: str, area_id: str) -> None:
        """Record an explicit local-only player grant; no grants exist by default."""
        if area_id not in self.areas:
            raise PermissionError("unknown permission area")
        self.local_grants.add((player_id, area_id))

    def _path(self, key: str) -> Path:
        return self.root / self.world / (key.replace(":", "_") + ".jsonl")

    def _base_state(self) -> dict[str, dict[str, Any]]:
        state = {}
        for record in self.records:
            object_id = str(record.get("object_id", ""))
            if not object_id:
                continue
            state[object_id] = {"world_id": self.world, "object_id": object_id, "chunk_key": record.get("chunk_key"), "asset_id": record.get("asset_id"), "permission_area_id": record.get("permission_area_id"), "transform": record.get("transform"), "owner_player_id": record.get("owner_player_id") or record.get("player_id")}
        return state

    def _validate(self, item: dict[str, Any], state: dict[str, dict[str, Any]], seen_objects: set[str], require_grant: bool = True) -> None:
        if not self.REQUIRED <= set(item):
            raise ValueError("overlay mutation is missing required schema fields")
        if any(not isinstance(item[key], str) or not item[key] for key in ("world_id", "base_hash", "chunk_key", "mutation_id", "player_id", "permission_area_id", "asset_id")):
            raise ValueError("overlay mutation has an empty required identifier")
        if item["world_id"] != self.world or item["base_hash"] != self.base_hash:
            raise ValueError("overlay mutation world/base does not match immutable package")
        if not isinstance(item["sequence"], int) or isinstance(item["sequence"], bool) or item["sequence"] < 0:
            raise ValueError("overlay sequence must be a nonnegative integer")
        if not isinstance(item["action"], str) or item["action"] not in {"place", "remove"}:
            raise ValueError("unknown overlay action")
        if item["asset_id"] not in self.assets:
            raise ValueError("overlay references an unknown asset")
        tr = item["transform"]
        if not isinstance(tr, dict) or set(tr) != {"position", "rotation", "scale"}:
            raise ValueError("overlay transform must have position, rotation, and scale")
        for field, n in (("position", 3), ("rotation", 4), ("scale", 3)):
            vector = tr[field]
            if not isinstance(vector, list) or len(vector) != n or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x)) for x in vector):
                raise ValueError(f"invalid overlay transform {field}")
        axis_length = math.sqrt(sum(float(x) ** 2 for x in tr["rotation"][:3]))
        if (axis_length < 1e-12 and abs(float(tr["rotation"][3])) > 1e-9) or (axis_length >= 1e-12 and abs(axis_length - 1.0) > 1e-4):
            raise ValueError("rotation must use a normalized axis-angle representation")
        if any(float(x) == 0 for x in tr["scale"]):
            raise ValueError("zero scale is not a valid placement transform")
        if item["action"] == "place":
            if require_grant and (item["player_id"], item["permission_area_id"]) not in self.local_grants:
                raise PermissionError("no explicit local permission grant")
            target_id = str(item.get("object_id", item["mutation_id"]))
            if target_id in seen_objects:
                raise ValueError("placement object ID conflicts with immutable or existing overlay object")
            area = self.areas.get(str(item["permission_area_id"]))
            if not area or area["bounds_status"] != "verified":
                raise PermissionError("permission area bounds are uncertain")
            asset_bounds = _asset_bounds_map(list(self.assets.values()))
            object_record = {"asset_id": item["asset_id"], "transform": tr}
            if _world_corners(object_record, asset_bounds) is None:
                raise PermissionError("full object bounds are uncertain")
            if not _fits_area(object_record, asset_bounds, area):
                raise PermissionError("full object extent falls outside permission area")
            if item["chunk_key"] != chunk_key(tr["position"], godot=True):
                raise ValueError("mutation chunk does not match fixed-grid transform position")
            state[target_id] = {"world_id": self.world, "object_id": target_id, "chunk_key": item["chunk_key"], "asset_id": item["asset_id"], "permission_area_id": item["permission_area_id"], "transform": tr, "owner_player_id": item["player_id"]}
            seen_objects.add(target_id)
        else:
            target_id = item.get("object_id", item.get("target_mutation_id"))
            target = state.get(str(target_id))
            if not target:
                raise ValueError("remove action must name an existing immutable or placed object")
            if target.get("world_id") != item["world_id"] or target.get("chunk_key") != item["chunk_key"] or target.get("asset_id") != item["asset_id"] or target.get("permission_area_id") != item["permission_area_id"] or target.get("transform") != tr:
                raise PermissionError("remove mutation does not match the actual target object")
            owner = target.get("owner_player_id")
            if owner is not None and owner != item["player_id"]:
                raise PermissionError("player cannot remove an object owned by another player")
            if require_grant and (item["player_id"], item["permission_area_id"]) not in self.local_grants:
                raise PermissionError("no explicit local permission grant")
            del state[str(target_id)]

    def append(self, item: dict[str, Any]) -> None:
        existing = self._replay_all()
        ids = {r["mutation_id"] for r in existing}
        if item.get("mutation_id") in ids:
            raise ValueError("duplicate overlay mutation_id")
        proposed = sorted([*existing, item], key=lambda r: (r["sequence"], r["mutation_id"]))
        self._validate_sequence(proposed, grant_mutation_id=str(item.get("mutation_id", "")))
        path = self._path(item["chunk_key"])
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("ab") as handle:
            handle.write(canonical(item))
            handle.flush()
            os.fsync(handle.fileno())

    def _validate_sequence(self, mutations: list[dict[str, Any]], grant_mutation_id: str | None = None) -> None:
        state = self._base_state()
        seen_objects = set(state)
        for item in mutations:
            self._validate(item, state, seen_objects, require_grant=True)

    def _replay_all(self) -> list[dict[str, Any]]:
        paths = sorted((self.root / self.world).glob("*.jsonl")) if (self.root / self.world).exists() else []
        result = []
        seen: set[str] = set()
        for path in paths:
            if not path.exists():
                continue
            for line_no, line in enumerate(path.read_bytes().splitlines(), 1):
                try:
                    item = json.loads(line)
                    if not isinstance(item, dict) or not self.REQUIRED <= set(item):
                        raise ValueError("missing schema fields")
                    if item["world_id"] != self.world or item["base_hash"] != self.base_hash:
                        raise ValueError("wrong world or base")
                    if path.name != str(item["chunk_key"]).replace(":", "_") + ".jsonl":
                        raise ValueError("overlay record is stored under a different chunk key")
                    mid = item["mutation_id"]
                    if mid in seen:
                        raise ValueError("duplicate mutation id")
                    seen.add(mid)
                    result.append(item)
                except (ValueError, KeyError, json.JSONDecodeError) as error:
                    raise ValueError(f"corrupt overlay journal {path}:{line_no}: {error}") from error
        result.sort(key=lambda r: (r["sequence"], r["mutation_id"]))
        self._validate_sequence(result)
        return result

    def replay(self, key: str | None = None) -> list[dict[str, Any]]:
        result = self._replay_all()
        return result if key is None else [item for item in result if item["chunk_key"] == key]

    def load_chunk(self, key: str) -> list[dict[str, Any]]:
        base = [r for r in self.records if r["chunk_key"] == key]
        visible = {r["object_id"]: r for r in base}
        for change in self.replay(key):
            if change["action"] == "place":
                visible[str(change.get("object_id", change["mutation_id"]))] = change
            else:
                target = str(change.get("object_id", change.get("target_mutation_id", "")))
                visible.pop(target, None)
        return [visible[k] for k in sorted(visible)]


def compile_worlds(output_root: str | Path, input_root: str | Path | None = None, *, workers: int = 1) -> dict[str, Any]:
    results = [compile_world(world, output_root, input_root, workers=workers) for world in WORLD_NAMES]
    index = {"schema": "ovu.streaming-index.v2", "worlds": [{"world_id": r["world"], "base_hash": r["base_hash"], "manifest": f"{r['world']}/catalog-manifest.json"} for r in results]}
    path = Path(output_root) / "index.json"
    path.write_bytes(canonical(index))
    return {"index": str(path), "worlds": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world", nargs="?", choices=WORLD_NAMES)
    parser.add_argument("--output", type=Path, default=Path(f"generated/{STREAMING}"))
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=1, help="offline chunk conversion processes; default sequential")
    args = parser.parse_args()
    if args.world:
        result = compile_world(args.world, args.output, args.input_root, workers=args.workers)
    else:
        result = compile_worlds(args.output, args.input_root, workers=args.workers)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
