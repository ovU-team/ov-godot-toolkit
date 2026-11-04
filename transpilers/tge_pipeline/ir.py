"""Canonical source-linked IR construction."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import sha256_bytes
from .inventory import SOURCE_EXTENSIONS


def _syntax_diagnostics(relative: str, text: str, extension: str) -> list[dict[str, Any]]:
    if extension not in {".cs", ".gui", ".mis"}:
        return []
    diagnostics: list[dict[str, Any]] = []
    if "\x00" in text:
        diagnostics.append({"code": "SYN-001", "severity": "error", "message": "NUL byte in textual source", "file": relative, "line": 1, "disposition": "unsupported"})
    # This conservative check is only a publication signal; it does not try to
    # parse or execute TorqueScript.
    if text.count("{") != text.count("}"):
        diagnostics.append({"code": "SYN-002", "severity": "error", "message": "unbalanced braces in source", "file": relative, "line": max(1, text.count("\n") + 1), "disposition": "blocked"})
    return diagnostics


def build_ir(source_root: str | Path, inventory: dict[str, Any], graph: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    root = Path(source_root).resolve()
    records: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = list(graph.get("diagnostics", []))
    required = set(graph.get("required_files", []))
    blocked_files = {item.get("file") for item in diagnostics if item.get("disposition") == "blocked"}
    for item in inventory["records"]:
        relative = item["path"]
        path = root / relative
        references = graph.get("references", {}).get(relative, [])
        dependencies = sorted({edge["target"] for edge in graph.get("edges", []) if edge["source"] == relative})
        if item["extension"] in SOURCE_EXTENSIONS:
            data = path.read_bytes()
            text = data.decode("utf-8", errors="replace")
            line_count = max(1, text.count("\n") + (0 if text.endswith("\n") else 1))
            local_diags = _syntax_diagnostics(relative, text, item["extension"])
            diagnostics.extend(local_diags)
            if relative in blocked_files or any(d.get("file") == relative and d.get("disposition") == "blocked" for d in local_diags):
                disposition = "blocked"
            elif relative in required:
                disposition = "blocked"
                diagnostics.append({"code": "PIPE-001", "severity": "error", "message": f"required source has no conversion backend: {relative}", "file": relative, "disposition": "blocked"})
            else:
                disposition = "retained_metadata"
            kind = item["category"]
        else:
            data = path.read_bytes()
            line_count = 1
            if relative in required:
                disposition = "blocked"
                diagnostics.append({"code": "PIPE-001", "severity": "error", "message": f"required file has no conversion backend: {relative}", "file": relative, "disposition": "blocked"})
            else:
                disposition = "unsupported" if item["category"] in {"unknown", "source-less_dso", "native_binary"} else "retained_metadata"
            kind = item["category"]
        records.append({
            "record_id": f"{manifest['version_id']}:{relative}",
            "kind": kind,
            "source_file": relative,
            "source_span": {"file": relative, "start_line": 1, "end_line": line_count},
            "source_hash": sha256_bytes(data),
            "references": references,
            "dependencies": dependencies,
            "disposition": disposition,
        })
    records.sort(key=lambda item: item["source_file"])
    discovered = len(records)
    transpiled = sum(1 for item in records if item["disposition"] == "transpiled")
    converted = sum(1 for item in records if item["disposition"] == "converted")
    compatibility = sum(1 for item in records if item["disposition"] == "compatibility_implementation")
    blocked = sum(1 for item in records if item["disposition"] == "blocked")
    unsupported = sum(1 for item in records if item["disposition"] == "unsupported")
    # A required missing edge is represented in diagnostics and coverage; the
    # report layer adds the human-facing publication verdict.
    # Required missing dependencies are blocked even though no source record
    # can be emitted for the absent target.
    blocked += len(graph.get("required_unresolved", []))
    return {
        "schema_version": 1,
        "version_id": manifest["version_id"],
        "source_root": manifest["source_root"],
        "records": records,
        "diagnostics": sorted(diagnostics, key=lambda item: (item.get("file", ""), item.get("line", 0), item.get("code", ""), item.get("message", ""))),
        "coverage": {
            "discovered": discovered,
            "converted": converted,
            "transpiled": transpiled,
            "compatibility": compatibility,
            "blocked": blocked,
            "unsupported": unsupported,
        },
    }
