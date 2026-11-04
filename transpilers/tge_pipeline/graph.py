"""Reference extraction and fail-closed dependency graph."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .common import normalize_ref, rel_path
from .inventory import SOURCE_EXTENSIONS
from .manifest import iter_source_files

_QUOTED = re.compile(r'"((?:\\.|[^"\\])*)"|\'((?:\\.|[^\'\\])*)\'')
_PATH_TOKEN = re.compile(r'(?<![A-Za-z0-9_$])([A-Za-z0-9_./\\~-]+\.[A-Za-z0-9]{1,8})(?![A-Za-z0-9_])')


def _unescape(value: str) -> str:
    return value.replace('\\"', '"').replace("\\'", "'").replace('\\\\', '\\')


def _looks_like_reference(raw: str, source_ext: str) -> bool:
    value = normalize_ref(raw)
    if not value or value.startswith("$") or value.startswith("%"):
        return False
    if ("/" in value or "\\" in raw) and not any(ch.isspace() for ch in raw):
        return True
    return Path(value).suffix.lower() in SOURCE_EXTENSIONS or Path(value).suffix.lower() in {
        ".dso", ".dts", ".dsq", ".dif", ".ter", ".mis", ".gui", ".png", ".jpg", ".ogg", ".ifl", ".dml"
    }


def _extract_references(text: str, source_ext: str) -> list[str]:
    found: set[str] = set()
    for match in _QUOTED.finditer(text):
        raw = _unescape(match.group(1) if match.group(1) is not None else match.group(2))
        if _looks_like_reference(raw, source_ext):
            found.add(raw)
    for match in _PATH_TOKEN.finditer(text):
        raw = match.group(1).strip()
        if _looks_like_reference(raw, source_ext):
            found.add(raw)
    return sorted(found)


def _resolve_reference(root: Path, source: Path, raw: str, index: set[str]) -> str | None:
    normalized = normalize_ref(raw)
    if not normalized:
        return None
    candidates = [normalized]
    # A Torque exec can omit the .cs suffix; resolve the conventional source
    # suffix without treating every bare identifier as a file reference.
    if not Path(normalized).suffix:
        candidates.extend(normalized + suffix for suffix in (".cs", ".gui"))
    relative_dir = rel_path(root, source.parent) if source.parent != root else ""
    for candidate in candidates:
        if candidate in index:
            return candidate
        joined = f"{relative_dir}/{candidate}" if relative_dir else candidate
        joined = normalize_ref(joined)
        if joined in index:
            return joined
    return None


def build_dependency_graph(source_root: str | Path, inventory: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    root = Path(source_root).resolve()
    index = {item["path"] for item in inventory["records"]}
    source_items = [item for item in inventory["records"] if item["extension"] in SOURCE_EXTENSIONS]
    edges: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    references_by_source: dict[str, list[str]] = {}
    unresolved_by_source: dict[str, list[str]] = {}
    for item in source_items:
        relative = item["path"]
        path = root / relative
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            diagnostics.append({"code": "DEP-003", "severity": "error", "message": f"source is not UTF-8: {relative}", "file": relative, "disposition": "unsupported"})
            references_by_source[relative] = []
            unresolved_by_source[relative] = []
            continue
        refs = _extract_references(text, item["extension"])
        references_by_source[relative] = refs
        unresolved: list[str] = []
        for raw in refs:
            target = _resolve_reference(root, path, raw, index)
            if target is None:
                unresolved.append(raw)
                diagnostics.append({"code": "DEP-001", "severity": "warning", "message": f"unresolved reference {raw!r} from {relative}", "file": relative, "reference": raw, "disposition": "retained_metadata"})
            else:
                edges.append({"source": relative, "target": target, "reference": raw})
        unresolved_by_source[relative] = sorted(unresolved)
    edges.sort(key=lambda item: (item["source"], item["target"], item["reference"]))

    entrypoints = [normalize_ref(item) for item in manifest.get("entrypoints", [])]
    required_files: set[str] = set()
    required_unresolved: list[dict[str, Any]] = []
    queue = list(entrypoints)
    while queue:
        current = queue.pop(0)
        if current in required_files:
            continue
        required_files.add(current)
        if current not in index:
            required_unresolved.append({"entrypoint": current, "reference": current, "reason": "entrypoint_missing"})
            continue
        for target in sorted(edge["target"] for edge in edges if edge["source"] == current):
            if target not in required_files:
                queue.append(target)
        for reference in unresolved_by_source.get(current, []):
            required_unresolved.append({"entrypoint": current, "reference": reference, "reason": "dependency_unresolved"})
    required_unresolved.sort(key=lambda item: (item["entrypoint"], item["reference"], item["reason"]))
    # Mark diagnostics that affect an explicit entrypoint as blocking errors.
    required_pairs = {(item["entrypoint"], item["reference"]) for item in required_unresolved}
    for diagnostic in diagnostics:
        if (diagnostic.get("file"), diagnostic.get("reference")) in required_pairs:
            diagnostic["severity"] = "error"
            diagnostic["disposition"] = "blocked"
    return {
        "schema_version": 1,
        "version_id": manifest["version_id"],
        "source_root": manifest["source_root"],
        "edges": edges,
        "references": references_by_source,
        "unresolved": unresolved_by_source,
        "diagnostics": diagnostics,
        "entrypoints": entrypoints,
        "required_files": sorted(required_files),
        "required_unresolved": required_unresolved,
        "publication_status": "blocked" if required_unresolved else "ready",
    }
