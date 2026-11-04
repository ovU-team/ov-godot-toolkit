"""Version-aware deterministic source manifest generation."""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from .common import rel_path, sha256_bytes

def canonical_source_root() -> Path:
    """Return a caller-selected source corpus; never infer a local checkout."""
    configured = os.environ.get("ONVERSE_SOURCE_ROOT") or os.environ.get("TGE_CANONICAL_SOURCE_ROOT")
    if not configured:
        raise ValueError("set ONVERSE_SOURCE_ROOT or TGE_CANONICAL_SOURCE_ROOT to an explicit source corpus")
    return Path(configured).expanduser().resolve()


VERSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def validate_version_id(value: str) -> str:
    if not isinstance(value, str) or value in {".", ".."} or not VERSION_ID_RE.fullmatch(value):
        raise ValueError("version_id must match ^[A-Za-z0-9._-]+$")
    return value


def validate_entrypoint(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"entrypoint must be a relative path: {value!r}")
    value = value.replace("\\", "/")
    if not value or value.startswith("/") or "\x00" in value:
        raise ValueError(f"entrypoint must be a relative path: {value!r}")
    parts = value.split("/")
    if any(part == ".." for part in parts):
        raise ValueError(f"entrypoint traversal is not allowed: {value!r}")
    cleaned = "/".join(part for part in parts if part not in ("", "."))
    if not cleaned:
        raise ValueError(f"entrypoint must be a relative path: {value!r}")
    return cleaned


def _reject_external_symlinks(root: Path) -> None:
    for base, dirs, files in os.walk(root, followlinks=False):
        for name in [*dirs, *files]:
            candidate = Path(base) / name
            if candidate.is_symlink() and not candidate.resolve(strict=False).is_relative_to(root):
                raise ValueError(f"source root contains symlink escaping root: {candidate}")


def enforce_source_root(source_root: Path) -> Path:
    root = source_root.expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"source root is not a directory: {source_root}")
    _reject_external_symlinks(root)
    return root


def iter_source_files(root: Path) -> Iterable[Path]:
    # os.walk gives explicit control over ordering and avoids following links
    # into an unrelated tree. A symlink itself is retained as a file record.
    for base, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        files.sort()
        for name in files:
            path = Path(base) / name
            if path.is_file():
                yield path


def hash_source_root(root: Path) -> tuple[str, list[dict[str, Any]]]:
    files: list[dict[str, Any]] = []
    for path in iter_source_files(root):
        data = path.read_bytes()
        relative = rel_path(root, path)
        files.append({"path": relative, "sha256": sha256_bytes(data), "size": len(data)})
    files.sort(key=lambda item: item["path"])
    digest = hashlib.sha256()
    for item in files:
        # NUL separators make sorted relative paths unambiguous while hashing
        # the actual source bytes exactly once.
        digest.update(item["path"].encode("utf-8"))
        digest.update(b"\0")
        digest.update((root / item["path"]).read_bytes())
        digest.update(b"\0")
    return digest.hexdigest(), files


def build_manifest(
    source_root: str | Path,
    *,
    version_id: str,
    entrypoints: Iterable[str] = (),
    dialect: str = "tge-torque",
    dependency_profile: str = "default",
    profiles: Mapping[str, Any] | None = None,
    extra_fields: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if profiles is not None and (not isinstance(profiles, dict) or any(not isinstance(v, dict) for v in profiles.values())):
        raise ValueError("profiles must map names to objects")
    root = enforce_source_root(Path(source_root))
    source_hash, files = hash_source_root(root)
    normalized_version = validate_version_id(version_id)
    normalized_entrypoints = sorted({validate_entrypoint(item) for item in entrypoints})
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "version_id": normalized_version,
        "source_root": str(root),
        "source_root_sha256": source_hash,
        "engine_dialect": str(dialect),
        "entrypoints": normalized_entrypoints,
        "dependency_profile": str(dependency_profile),
        "profiles": dict(profiles or {}),
        "files": files,
    }
    # Schema v1 forbids unknown top-level properties. Unknown future/version
    # data belongs inside profiles, whose values are intentionally extensible.
    unexpected = sorted(set(extra_fields or {}) - set(manifest) - {"notes"})
    if unexpected:
        raise ValueError(f"unsupported top-level manifest field(s): {', '.join(unexpected)}")
    if extra_fields and "notes" in extra_fields:
        manifest["notes"] = list(extra_fields["notes"])
    return manifest
