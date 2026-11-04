"""Orchestration for manifest, inventory, graph, IR, and coverage report."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable, Mapping

from .graph import build_dependency_graph
from .inventory import build_inventory
from .ir import build_ir
from .manifest import build_manifest, enforce_source_root, hash_source_root, validate_entrypoint, validate_version_id


def build_pipeline(
    source_root: str | Path,
    *,
    version_id: str,
    entrypoints: Iterable[str] = (),
    dialect: str = "tge-torque",
    dependency_profile: str = "default",
    profiles: Mapping[str, Any] | None = None,
    extra_manifest_fields: Mapping[str, Any] | None = None,
    selected_manifest: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    root = enforce_source_root(Path(source_root))
    if selected_manifest is None:
        manifest = build_manifest(
            root,
            version_id=version_id,
            entrypoints=entrypoints,
            dialect=dialect,
            dependency_profile=dependency_profile,
            profiles=profiles,
            extra_fields=extra_manifest_fields,
        )
    else:
        manifest = dict(selected_manifest)
        if not isinstance(manifest.get("source_root"), str):
            raise ValueError("selected manifest source_root must be a string")
        if type(manifest.get("schema_version")) is not int or manifest.get("schema_version") != 1:
            raise ValueError("selected manifest schema_version must be 1")
        if not isinstance(manifest.get("engine_dialect"), str) or not manifest["engine_dialect"]:
            raise ValueError("selected manifest engine_dialect must be a nonempty string")
        if not isinstance(manifest.get("dependency_profile"), str) or not manifest["dependency_profile"]:
            raise ValueError("selected manifest dependency_profile must be a nonempty string")
        if not isinstance(manifest.get("profiles"), dict) or any(not isinstance(v, dict) for v in manifest["profiles"].values()):
            raise ValueError("selected manifest profiles must map names to objects")
        normalized_selected_version = validate_version_id(manifest.get("version_id", ""))
        manifest["version_id"] = normalized_selected_version
        if not isinstance(manifest.get("entrypoints"), list):
            raise ValueError("selected manifest entrypoints must be an array")
        manifest["entrypoints"] = sorted({validate_entrypoint(item) for item in manifest["entrypoints"]})
        required_keys = {"schema_version", "version_id", "source_root", "source_root_sha256", "engine_dialect", "entrypoints", "dependency_profile", "profiles"}
        missing = sorted(required_keys - set(manifest))
        allowed = required_keys | {"files", "notes"}
        unexpected = sorted(set(manifest) - allowed)
        if missing or unexpected:
            raise ValueError(f"invalid selected manifest (missing={missing}, unexpected={unexpected})")
        if Path(manifest["source_root"]).expanduser().resolve() != root:
            raise ValueError("selected manifest source_root does not match --source-root")
        freshly_hashed, fresh_files = hash_source_root(root)
        if manifest["source_root_sha256"] != freshly_hashed:
            raise ValueError("selected manifest source_root_sha256 does not match current source bytes")
        if "files" in manifest and manifest["files"] != fresh_files:
            raise ValueError("selected manifest file hashes/sizes do not match current source bytes")
        manifest["files"] = fresh_files
    version_id = manifest["version_id"]
    inventory = build_inventory(root, manifest)
    graph = build_dependency_graph(root, inventory, manifest)
    ir = build_ir(root, inventory, graph, manifest)
    required = set(graph["required_files"])
    required_backend_blocks = [item for item in ir["diagnostics"] if item.get("code") == "PIPE-001" and item.get("file") in required]
    required_syntax_failures = [
        item for item in ir["diagnostics"]
        if item.get("file") in required and item.get("code", "").startswith("SYN-")
    ]
    publication_status = "blocked" if graph["publication_status"] == "blocked" or required_syntax_failures or required_backend_blocks else "ready"
    coverage = {
        "schema_version": 1,
        "version_id": version_id,
        "source_root": str(root),
        "source_root_sha256": manifest["source_root_sha256"],
        "publication_status": publication_status,
        "required_syntax_failures": required_syntax_failures,
        "required_backend_blocks": required_backend_blocks,
        "required_entrypoints": manifest["entrypoints"],
        "required_unresolved": graph["required_unresolved"],
        "diagnostic_counts": {
            "info": sum(1 for item in ir["diagnostics"] if item.get("severity") == "info"),
            "warning": sum(1 for item in ir["diagnostics"] if item.get("severity") == "warning"),
            "error": sum(1 for item in ir["diagnostics"] if item.get("severity") == "error"),
        },
        "coverage": ir["coverage"],
    }
    return {"manifest": manifest, "inventory": inventory, "graph": graph, "ir": ir, "coverage": coverage}
