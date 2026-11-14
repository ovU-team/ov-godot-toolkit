#!/usr/bin/env python3
"""Select, verify, and check the immutable source version manifest for ovNow.

The manifest records every file in the recovered source tree (path, sha256,
size) and binds each converter area to its converter tools and source
inputs. It never modifies the source tree.

Digests
  source_root_sha256 = sha256 over the path-sorted lines
      "<path>\0<sha256>\0<size>\n"  (UTF-8, POSIX relative paths)
  profiles.source_digests.tree_content_sha256 = sha256 over
      "<path>\0<file bytes>\0" in the same order; this is the algorithm used by
      transpilers/tge_pipeline/manifest.py and converters/packages/catalog.py
      (source_tree_hash), so their recorded source_root_hash is checkable.

Usage
  build_manifest.py build --source-root PATH [--output-dir manifests]
  build_manifest.py verify --manifest manifests/ovnow-<id>.json --source-root PATH [--allow-tool-drift]
  build_manifest.py check-records --manifest ... [--generated-root generated]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import os
import sys
from pathlib import Path
from typing import Any, Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from transpilers.tge_pipeline.manifest import canonical_source_root  # noqa: E402
from converters import content_names as names  # noqa: E402

GODOT_PORT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE_ROOT = None
DEFAULT_OUTPUT_DIR = GODOT_PORT / "manifests"
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "conversion_version_manifest.schema.json"
ENGINE_DIALECT = "tge-1.5-onverse"
DEPENDENCY_PROFILE = "ovnow-onverse-builder-v1"
SOURCE_ROOT_LABEL = "ovNow"

MISSIONS = ["onverse/server/data/Hub2012.builder.mis", "onverse/server/data/Volcano_Island.builder.mis"]
AVATAR_DTS = "onverse/data/live_assets/shapes/avatar/body/male/male.dts"
UI_ROOTS = [
    "onverse/client/masterserver/ui/masterConnectDlg.gui",
    "onverse/client/ui/mainMenu.gui",
    "onverse/client/ui/SplashScreen.gui",
    "onverse/client/gameMode/ui/FadingText.gui",
    "onverse/client/gameMode/ui/inGameUI.gui",
]
DIRECTORY_ROOT = "onverse/client/locationsystem/ui/directory/directoryGUI.cs"
BINARY = "onverse.bin"
LIVE_ASSETS = "onverse/data/live_assets/"
TERRAIN = "onverse/data/live_assets/engine/terrain/"
AVATAR_INPUTS = [AVATAR_DTS, "onverse/data/live_assets/shapes/avatar/motion/", "onverse/common/avatarAnimation.cs",
                 "onverse/server/scripts/playerData.cs", "onverse/data/live_assets/shapes/avatar/skin.base.m.jpg"]

# Converter area -> converter implementation and source inputs. Areas follow what
# the code converts, not file names (e.g. the terrain area is implemented by
# converters/terrain/terrain_materials.py); this table is the explicit binding.
CONVERTER_PROFILES: dict[str, dict[str, Any]] = {
    "ui": {"title": "UI conversion", "converters": ["converters/ui/gui_converter_pilot.py"], "inputs": UI_ROOTS},
    "travel-directory": {"title": "Travel and Area", "converters": ["converters/ui/gui_converter_pilot.py"], "inputs": ["onverse/client/locationsystem/ui/directory/", LIVE_ASSETS + "engine/location_map/"]},
    "world-packages": {"title": "Game and world packages", "converters": ["converters/packages/world_packages.py", "tools/compile_world_package.gd", "converters/packages/streaming.py", "tools/compile_streaming_package.gd", "converters/content_names.py", "tools/content_names.gd"], "inputs": [*MISSIONS, LIVE_ASSETS]},
    "terrain": {"title": "Terrain conversion", "converters": ["converters/terrain/terrain_materials.py", "converters/packages/world_packages.py", "converters/content_names.py"], "inputs": [*MISSIONS, TERRAIN]},
    "world-assets": {"title": "Assets and materials", "converters": ["converters/packages/static_assets.py", "converters/dtslib_loader.py", "converters/interiors/dif", "converters/lighting", "converters/content_names.py"], "inputs": [*MISSIONS, LIVE_ASSETS, BINARY]},
    "streaming": {"title": "Streaming and overlay", "converters": ["converters/packages/streaming.py", "tools/compile_streaming_package.gd", "converters/content_names.py", "tools/content_names.gd"], "inputs": [*MISSIONS, LIVE_ASSETS]},
    "avatar": {"title": "Source-supported animation", "converters": ["converters/shapes/avatar/convert_avatar.py", "converters/dtslib_loader.py"], "inputs": AVATAR_INPUTS},
    "collision": {"title": "Collision and traversal", "converters": ["converters/packages/static_assets.py", "converters/terrain/terrain_materials.py", "converters/packages/catalog.py", "converters/content_names.py"], "inputs": [*MISSIONS, LIVE_ASSETS + "shapes/", TERRAIN]},
    "materials": {"title": "Rendering and shader conversion", "converters": ["converters/packages/static_assets.py"], "inputs": [LIVE_ASSETS, BINARY]},
    "world-catalog": {"title": "Integrated playable pilot", "converters": ["converters/packages/catalog.py", "converters/shapes/avatar/convert_avatar.py", "converters/packages/streaming.py", "converters/packages/static_assets.py", "converters/terrain/terrain_materials.py", "converters/content_names.py"], "inputs": [*MISSIONS, LIVE_ASSETS, *AVATAR_INPUTS]},
    "instance": {"title": "Multiplayer and server", "converters": ["converters/packages/catalog.py", "converters/content_names.py"], "inputs": [*MISSIONS, "onverse/server/", BINARY]},
}
ENTRYPOINTS = sorted({*MISSIONS, AVATAR_DTS, *UI_ROOTS, DIRECTORY_ROOT})


def canonical_bytes(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=1, allow_nan=False) + "\n").encode("utf-8")


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# SQLite creates these beside an open database and removes them on close; they
# are host session state, not recovered source content.
TRANSIENT_SQLITE_SUFFIXES = ("-wal", "-shm", "-journal")


def _is_transient_sqlite_sidecar(path: Path) -> bool:
    for suffix in TRANSIENT_SQLITE_SUFFIXES:
        if path.name.endswith(suffix) and path.with_name(path.name[: -len(suffix)]).is_file():
            return True
    return False


def scan_source(root: Path) -> list[dict[str, Any]]:
    """Every regular file under root, sorted by POSIX relative path."""
    root = root.resolve()
    rows = []
    for base, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for name in names:
            path = Path(base) / name
            if _is_transient_sqlite_sidecar(path):
                continue
            if path.is_symlink():
                raise ValueError(f"source tree contains a symlink: {path}")
            if path.is_file():
                rows.append({"path": path.relative_to(root).as_posix(), "sha256": _file_sha256(path), "size": path.stat().st_size})
    rows.sort(key=lambda row: row["path"])
    return rows


def source_root_digest(files: Iterable[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in files:
        digest.update(f"{row['path']}\0{row['sha256']}\0{int(row['size'])}\n".encode("utf-8"))
    return digest.hexdigest()


def tree_content_digest(root: Path, files: Iterable[dict[str, Any]]) -> str:
    digest = hashlib.sha256()
    for row in files:
        digest.update(row["path"].encode("utf-8")); digest.update(b"\0")
        with (root / row["path"]).open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        digest.update(b"\0")
    return digest.hexdigest()


def tool_digest(relative: str) -> dict[str, Any]:
    path = GODOT_PORT / relative
    if path.is_file():
        return {"path": relative, "sha256": _file_sha256(path), "kind": "file"}
    if path.is_dir():
        members = sorted(p for p in path.rglob("*") if p.is_file() and p.suffix in (".py", ".gd", ".gdshader") and "__pycache__" not in p.parts)
        digest = hashlib.sha256()
        for member in members:
            digest.update(f"{member.relative_to(path).as_posix()}\0{_file_sha256(member)}\n".encode("utf-8"))
        return {"path": relative, "sha256": digest.hexdigest(), "kind": "directory", "file_count": len(members)}
    raise FileNotFoundError(f"converter tool is missing: {relative}")


def select_inputs(files: list[dict[str, Any]], patterns: Iterable[str]) -> list[dict[str, Any]]:
    by_path = {row["path"]: row for row in files}
    selected: dict[str, dict[str, Any]] = {}
    for pattern in patterns:
        if pattern.endswith("/"):
            matches = [row for row in files if row["path"].startswith(pattern)]
        else:
            matches = [by_path[pattern]] if pattern in by_path else []
        if not matches:
            raise ValueError(f"profile input is absent from the source tree: {pattern}")
        for row in matches:
            selected[row["path"]] = row
    return [selected[path] for path in sorted(selected)]


def build_profiles(files: list[dict[str, Any]], tree_digest: str, converter_profiles: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    profiles: dict[str, Any] = {}
    for area, spec in (CONVERTER_PROFILES if converter_profiles is None else converter_profiles).items():
        inputs = select_inputs(files, spec["inputs"])
        profiles[area] = {
            "title": spec["title"],
            "converters": [tool_digest(tool) for tool in spec["converters"]],
            "inputs": list(spec["inputs"]),
            "input_file_count": len(inputs),
            "input_set_sha256": source_root_digest(inputs),
        }
    binary = next((row for row in files if row["path"] == BINARY), {"sha256": None, "size": None})
    profiles["source_digests"] = {
        "source_root_sha256_algorithm": "sha256 over path-sorted lines '<path>\\0<sha256>\\0<size>\\n'",
        "tree_content_sha256": tree_digest,
        "tree_content_sha256_algorithm": "sha256 over path-sorted '<path>\\0<bytes>\\0' (tge_pipeline.manifest / world catalog source_tree_hash)",
        "input_set_sha256_algorithm": "source_root_sha256 algorithm applied to the selected input rows",
    }
    profiles["engine"] = {"dialect": ENGINE_DIALECT, "binary": BINARY, "binary_sha256": binary["sha256"], "binary_size": binary["size"],
                          "basis": "TGE 1.5 texture manager tables (0x8453afc), TSMesh::setMaterial (0x8390f00), 'TGE based scene lighting' strings in onverse.bin"}
    profiles["dependency_profile"] = {"name": DEPENDENCY_PROFILE, "godot": "4.7.2.stable.official.ed1daf0bf",
                                      "python": "CPython 3 standard library (converters); jsonschema 4.23.0 from the locked deliver-vertical-slices uv environment for validation",
                                      "notes": "Converters read only the selected ovNow tree; Terrain3D and Godot import products are build dependencies, not source inputs."}
    return profiles


def build_manifest(source_root: Path | None = DEFAULT_SOURCE_ROOT, converter_profiles: dict[str, dict[str, Any]] | None = None, entrypoints: list[str] | None = None) -> dict[str, Any]:
    root = Path(source_root).resolve() if source_root is not None else canonical_source_root()
    files = scan_source(root)
    digest = source_root_digest(files)
    tree = tree_content_digest(root, files)
    version_id = f"ovnow-{digest[:12]}"
    return {
        "schema_version": 1,
        "version_id": version_id,
        "source_root": SOURCE_ROOT_LABEL,
        "source_root_sha256": digest,
        "engine_dialect": ENGINE_DIALECT,
        "entrypoints": ENTRYPOINTS if entrypoints is None else sorted(entrypoints),
        "dependency_profile": DEPENDENCY_PROFILE,
        "profiles": build_profiles(files, tree, converter_profiles),
        "files": files,
        "notes": [
            "source_root is the explicitly selected corpus path; its display label is not a local path.",
            f"Engine binary {BINARY} sha256 {next((r['sha256'] for r in files if r['path'] == BINARY), 'absent')} is part of the selected tree and is the recovered evidence for engine semantics.",
            "Converter area profiles bind converter tool hashes at selection time; verify reports tool drift separately from source drift.",
        ],
    }


def manifest_path_for(manifest: dict[str, Any], output_dir: Path = DEFAULT_OUTPUT_DIR) -> Path:
    return Path(output_dir) / f"{manifest['version_id']}.json"


def write_manifest(manifest: dict[str, Any], output_dir: Path = DEFAULT_OUTPUT_DIR) -> Path:
    target = manifest_path_for(manifest, output_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".json.tmp")
    temp.write_bytes(canonical_bytes(manifest))
    os.replace(temp, target)
    return target


# --- schema validation --------------------------------------------------------

def _minimal_validate(instance: Any, schema: dict[str, Any], where: str = "$") -> list[str]:
    """Subset validator for this schema (type/required/const/pattern/minLength/minimum/items/additionalProperties)."""
    import re
    errors: list[str] = []
    kind = schema.get("type")
    checks = {"object": dict, "array": list, "string": str, "integer": int}
    if kind and not (isinstance(instance, checks[kind]) and not (kind == "integer" and isinstance(instance, bool))):
        return [f"{where}: expected {kind}"]
    if "const" in schema and instance != schema["const"]:
        errors.append(f"{where}: expected const {schema['const']!r}")
    if isinstance(instance, str):
        if len(instance) < schema.get("minLength", 0): errors.append(f"{where}: too short")
        if "pattern" in schema and not re.search(schema["pattern"], instance): errors.append(f"{where}: pattern mismatch")
    if isinstance(instance, int) and "minimum" in schema and instance < schema["minimum"]:
        errors.append(f"{where}: below minimum")
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance: errors.append(f"{where}: missing {key}")
        props = schema.get("properties", {})
        for key, value in instance.items():
            if key in props: errors.extend(_minimal_validate(value, props[key], f"{where}.{key}"))
            elif schema.get("additionalProperties") is False: errors.append(f"{where}: unexpected {key}")
            elif isinstance(schema.get("additionalProperties"), dict): errors.extend(_minimal_validate(value, schema["additionalProperties"], f"{where}.{key}"))
    if isinstance(instance, list) and "items" in schema:
        for index, value in enumerate(instance):
            errors.extend(_minimal_validate(value, schema["items"], f"{where}[{index}]"))
    return errors


def validate_schema(manifest: dict[str, Any]) -> tuple[str, list[str]]:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    try:
        import jsonschema  # type: ignore
    except ImportError:
        return "minimal", _minimal_validate(manifest, schema)
    from importlib.metadata import version
    validator = jsonschema.Draft202012Validator(schema)
    return f"jsonschema-{version('jsonschema')}", sorted(error.message for error in validator.iter_errors(manifest))


# --- verification -------------------------------------------------------------

class RetiredSliceKeysError(ValueError):
    """A manifest written before UNB-209 names profiles `SLI-0NN` or carries `slice` / `by_slice` fields."""


def retired_slice_keys(value: Any, where: str = "$") -> list[str]:
    """Paths of every retired SLI key in a manifest: a `profiles.SLI-0NN` profile or a `slice` / `by_slice` field.

    The renamed keys (`world-packages`, `area`, `by_area`, ...) are the only ones read; the old ones are never
    translated, so an old manifest must be rebuilt with `build` (UNB-209).
    """
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if where == "$.profiles" and re.fullmatch(r"SLI-\d+", str(key)) or key in ("slice", "by_slice"):
                found.append(f"{where}.{key}")
            found += retired_slice_keys(child, f"{where}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found += retired_slice_keys(child, f"{where}[{index}]")
    return found


def require_current_keys(manifest: dict[str, Any]) -> None:
    """Raise RetiredSliceKeysError with a regenerate instruction when the manifest uses retired SLI keys."""
    old = retired_slice_keys(manifest)
    if old:
        raise RetiredSliceKeysError(
            "this manifest uses retired SLI keys (" + ", ".join(old[:5]) + (", ..." if len(old) > 5 else "")
            + ") and is not read; regenerate it with `build_manifest.py build`")

def verify_manifest(manifest: dict[str, Any], source_root: Path | None = DEFAULT_SOURCE_ROOT, allow_tool_drift: bool = False) -> dict[str, Any]:
    """Recompute everything; any source drift, digest mismatch, or schema error fails.

    Raises RetiredSliceKeysError for a manifest that uses the retired SLI keys.
    """
    require_current_keys(manifest)
    validator, schema_errors = validate_schema(manifest)
    root = Path(source_root).resolve() if source_root is not None else canonical_source_root()
    files = scan_source(root)
    recorded = {row["path"]: row for row in manifest.get("files", [])}
    actual = {row["path"]: row for row in files}
    added = sorted(set(actual) - set(recorded))
    removed = sorted(set(recorded) - set(actual))
    changed = sorted(p for p in set(actual) & set(recorded) if (actual[p]["sha256"], actual[p]["size"]) != (recorded[p]["sha256"], recorded[p]["size"]))
    problems: list[str] = [f"schema: {e}" for e in schema_errors]
    digest = source_root_digest(files)
    if digest != manifest.get("source_root_sha256"):
        problems.append("source_root_sha256 differs from the recomputed digest")
    if source_root_digest(manifest.get("files", [])) != manifest.get("source_root_sha256"):
        problems.append("manifest files list does not reproduce its own source_root_sha256")
    if f"ovnow-{manifest.get('source_root_sha256', '')[:12]}" != manifest.get("version_id"):
        problems.append("version_id is not derived from source_root_sha256")
    tree = tree_content_digest(root, files)
    if tree != manifest.get("profiles", {}).get("source_digests", {}).get("tree_content_sha256"):
        problems.append("tree_content_sha256 differs")
    problems += [f"added: {p}" for p in added[:20]] + [f"removed: {p}" for p in removed[:20]] + [f"changed: {p}" for p in changed[:20]]
    tool_drift = []
    if any(p not in actual for p in manifest.get("entrypoints", [])):
        problems.append("an entrypoint is absent from the source tree")
    for area, profile in sorted(manifest.get("profiles", {}).items()):
        if "inputs" not in profile:
            continue
        try:
            inputs = select_inputs(files, profile.get("inputs", []))
        except ValueError as error:
            problems.append(f"{area}: {error}"); continue
        if source_root_digest(inputs) != profile.get("input_set_sha256") or len(inputs) != profile.get("input_file_count"):
            problems.append(f"{area}: input set differs")
        for tool in profile.get("converters", []):
            try:
                current = tool_digest(tool["path"])["sha256"]
            except FileNotFoundError:
                current = None
            if current != tool.get("sha256"):
                tool_drift.append({"area": area, "tool": tool["path"], "recorded": tool.get("sha256"), "current": current})
    if tool_drift and not allow_tool_drift:
        problems += [f"tool drift: {d['area']} {d['tool']}" for d in tool_drift]
    return {"ok": not problems, "validator": validator, "file_count": len(files), "source_root_sha256": digest, "tree_content_sha256": tree,
            "added": len(added), "removed": len(removed), "changed": len(changed), "tool_drift": tool_drift, "problems": problems}


# --- converter source-record checks --------------------------------------------

def _candidates(reference: str) -> list[str]:
    ref = reference.replace("\\", "/").strip()
    out = []
    if ref.startswith("~/"):
        out.append("onverse/" + ref[2:])
    out += [ref.lstrip("/"), "onverse/" + ref.lstrip("/"), "onverse/server/data/" + ref.lstrip("/"), LIVE_ASSETS + "engine/terrain/" + ref.lstrip("/")]
    return list(dict.fromkeys(out))


def check_records(manifest: dict[str, Any], records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Check (reference, sha256) records emitted by converters against the manifest.

    A record verifies when one candidate resolution of its reference
    (~/ -> onverse/, onverse-relative, mission or terrain directories, or a
    case-insensitive unique match) names a manifest file with the same sha256.
    """
    by_path = {row["path"]: row for row in manifest["files"]}
    lower: dict[str, list[str]] = {}
    for path in by_path:
        lower.setdefault(path.lower(), []).append(path)
    results = []
    for record in records:
        reference, claimed = str(record["reference"]), str(record["sha256"])
        status, matched = "missing", None
        for candidate in _candidates(reference):
            paths = [candidate] if candidate in by_path else lower.get(candidate.lower(), [])
            for path in paths:
                if by_path[path]["sha256"] == claimed:
                    status, matched = "verified", path
                    break
                status, matched = "mismatch", path
            if status == "verified":
                break
        results.append({**record, "status": status, "manifest_path": matched})
    return results


def collect_converter_records(generated_root: Path) -> list[dict[str, Any]]:
    """Read-only extraction of source-hash records from existing converter outputs."""
    g = Path(generated_root)
    out: list[dict[str, Any]] = []
    def add(area: str, artifact: Path, reference: Any, digest: Any) -> None:
        if isinstance(reference, str) and reference and isinstance(digest, str) and len(digest) == 64:
            out.append({"area": area, "artifact": artifact.relative_to(g).as_posix(), "reference": reference, "sha256": digest})
    def load(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    for world in ("Hub2012", "Volcano_Island"):
        p = names.resolve_layer(g, names.PACKAGES) / world / "manifest.json"; doc = load(p)
        if doc:
            add("world-packages", p, doc.get("source", {}).get("path"), doc.get("source", {}).get("sha256"))
        p = names.resolve_layer(g, names.TERRAIN) / world / "world-records.json"; doc = load(p)
        if doc:
            add("terrain", p, doc["source"].get("source_file"), doc["source"].get("source_hash"))
            for t in doc.get("terrain_assets", []):
                add("terrain", p, t.get("source", {}).get("ter_file"), t.get("source", {}).get("ter_source_hash"))
        p = names.resolve_layer(g, names.WORLD) / world / "placement_manifest.json"; doc = load(p)
        if doc:
            add("world-assets", p, doc.get("source_file"), doc.get("source_hash"))
            for interior in doc.get("retained_interior_assets", []):
                add("world-assets", p, interior.get("source_ref"), interior.get("source_hash"))
        p = names.resolve_layer(g, names.WORLD) / world / "world_object_records.json"; doc = load(p)
        if doc:
            seen = set()
            for r in doc.get("records", []):
                rend = r.get("renderable")
                if isinstance(rend, dict) and (r.get("asset_id"), rend.get("asset_hash")) not in seen:
                    seen.add((r.get("asset_id"), rend.get("asset_hash")))
                    add("world-assets", p, r.get("asset_id"), rend.get("asset_hash"))
        p = names.resolve_layer(g, names.STREAMING) / world / "catalog-manifest.json"; doc = load(p)
        if doc:
            add("streaming", p, doc.get("source", {}).get("source_file"), doc.get("source", {}).get("source_hash"))
        p = names.resolve_layer(g, names.CATALOG) / f"{world}.json"; doc = load(p)
        if doc:
            for asset in doc.get("assets", {}).values():
                add("world-catalog", p, asset.get("source_path"), asset.get("source_sha256"))
    p = names.resolve_layer(g, names.AVATAR) / "avatar.json"; doc = load(p)
    if doc:
        for key in ("dts", "player_binding", "animation_binding"):
            add("avatar", p, doc["source"].get(key, {}).get("path"), doc["source"].get(key, {}).get("sha256"))
    p = g / "travel_directory" / "directory_manifest.json"; doc = load(p)
    if doc:
        add("travel-directory", p, doc.get("source", {}).get("directoryGUI"), doc.get("source", {}).get("source_sha256"))
        for key in ("gui_sources", "area_gui_sources"):
            for row in doc.get(key, []):
                add("travel-directory", p, row.get("file"), row.get("source_sha256"))
    return out


def check_catalog_tree_hashes(manifest: dict[str, Any], generated_root: Path) -> list[dict[str, Any]]:
    tree = manifest["profiles"]["source_digests"]["tree_content_sha256"]
    rows = []
    for world in ("Hub2012", "Volcano_Island"):
        p = names.resolve_layer(generated_root, names.CATALOG) / f"{world}.json"
        if p.is_file():
            recorded = json.loads(p.read_text(encoding="utf-8")).get("source_root_hash")
            rows.append({"artifact": p.relative_to(generated_root).as_posix(), "recorded": recorded, "status": "verified" if recorded == tree else "mismatch"})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build"); b.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT); b.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    v = sub.add_parser("verify"); v.add_argument("--manifest", type=Path, required=True); v.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT); v.add_argument("--allow-tool-drift", action="store_true")
    c = sub.add_parser("check-records"); c.add_argument("--manifest", type=Path, required=True); c.add_argument("--generated-root", type=Path, default=GODOT_PORT / "generated")
    args = parser.parse_args(argv)
    if args.command == "build":
        manifest = build_manifest(args.source_root)
        validator, errors = validate_schema(manifest)
        if errors:
            print(json.dumps({"ok": False, "validator": validator, "schema_errors": errors[:20]}, indent=2)); return 1
        target = write_manifest(manifest, args.output_dir)
        print(json.dumps({"ok": True, "manifest": str(target), "sha256": _file_sha256(target), "version_id": manifest["version_id"], "file_count": len(manifest["files"]), "source_root_sha256": manifest["source_root_sha256"], "validator": validator}, indent=2))
        return 0
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    try:
        require_current_keys(manifest)
    except RetiredSliceKeysError as error:
        print(json.dumps({"ok": False, "error": str(error)}, indent=2)); return 1
    if args.command == "verify":
        result = verify_manifest(manifest, args.source_root, args.allow_tool_drift)
        print(json.dumps(result, indent=2)); return 0 if result["ok"] else 1
    results = check_records(manifest, collect_converter_records(args.generated_root))
    tree = check_catalog_tree_hashes(manifest, args.generated_root)
    summary: dict[str, dict[str, int]] = {}
    for row in results:
        summary.setdefault(row["area"], {}).setdefault(row["status"], 0)
        summary[row["area"]][row["status"]] += 1
    failures = [r for r in results if r["status"] != "verified"] + [t for t in tree if t["status"] != "verified"]
    print(json.dumps({"ok": not failures, "records": len(results), "by_area": summary, "catalog_tree_hash": tree, "failures": failures[:30]}, indent=2, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
