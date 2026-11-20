#!/usr/bin/env python3
"""Verify independent Godot consumers against one pinned native runtime package."""
from __future__ import annotations

import argparse
import configparser
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable, Sequence

EXPECTED_RUNTIME_VERSION = "0.100.0-dev.1"
EXPECTED_PRECISION = "single"
EXPECTED_CONSUMERS = ("native-consumer-a", "native-consumer-b")
CONSUMER_FILES = ("project.godot", "verify.gd", "runtime-pin.json")
EXTENSION_RESOURCE_PATH = "res://addons/ov_toolkit/ov_toolkit.gdextension"
MACOS_CA_NOTICE = 'ERROR: Condition "ret != noErr" is true. Returning: ""'
REQUIRED_API_MARKERS = {
    "native-consumer-a": ("OVTimingScheduler", "OVSequentialMotion", "NATIVE_CORE_BINDING_OK"),
    "native-consumer-b": ("OVGuiCommands", "OVGuiRuntime", "NATIVE_CONTROLS_OK"),
}


class VerificationError(ValueError):
    """Raised when package provenance or an isolated consumer check fails."""


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _safe_package_path(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value or value.startswith("/"):
        raise VerificationError("package manifest contains an invalid relative path")
    path = PurePosixPath(value)
    if any(part in ("", ".", "..") for part in path.parts):
        raise VerificationError("package manifest contains a path traversal")
    return path.as_posix()


def _package_files(addon: Path) -> set[str]:
    found: set[str] = set()
    for current, directories, filenames in os.walk(addon, followlinks=False):
        current_path = Path(current)
        for directory in list(directories):
            child = current_path / directory
            if child.is_symlink():
                raise VerificationError("runtime package contains a symlinked directory")
        for filename in filenames:
            path = current_path / filename
            if path.is_symlink() or not path.is_file():
                raise VerificationError("runtime package contains a symlink or non-file entry")
            relative = path.relative_to(addon).as_posix()
            if relative != "manifest.json":
                found.add(relative)
    return found


def inspect_package(addon: Path, manifest_sha256: str, platform: str) -> dict[str, Any]:
    if not addon.is_absolute() or addon.is_symlink() or not addon.is_dir():
        raise VerificationError("--addon must name an existing absolute directory")
    if not isinstance(manifest_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", manifest_sha256):
        raise VerificationError("--manifest-sha256 must be a lowercase SHA-256 digest")
    manifest_path = addon / "manifest.json"
    try:
        raw = manifest_path.read_bytes()
        manifest = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise VerificationError("runtime manifest must be readable UTF-8 JSON") from exc
    if hashlib.sha256(raw).hexdigest() != manifest_sha256:
        raise VerificationError("runtime manifest SHA-256 does not match the requested pin")
    required_fields = {"files", "godot", "platforms", "precision", "schema", "source_identity", "version"}
    if not isinstance(manifest, dict) or not required_fields <= set(manifest) <= required_fields | {"source_commit"}:
        raise VerificationError("runtime manifest fields do not match ov.runtime-package/v1")
    if manifest.get("schema") != "ov.runtime-package/v1":
        raise VerificationError("runtime manifest schema is unsupported")
    if "source_commit" in manifest and not re.fullmatch(r"[0-9a-f]{40}", str(manifest["source_commit"])):
        raise VerificationError("runtime manifest source commit is invalid")
    if manifest.get("version") != EXPECTED_RUNTIME_VERSION:
        raise VerificationError("runtime package version does not match the TGO-022 pin")
    if manifest.get("precision") != EXPECTED_PRECISION:
        raise VerificationError("runtime package precision must be single")
    if not isinstance(manifest.get("godot"), str) or not manifest["godot"]:
        raise VerificationError("runtime manifest is missing its exact Godot version")
    if not isinstance(manifest.get("source_identity"), str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", manifest["source_identity"]):
        raise VerificationError("runtime manifest source identity is invalid")
    platforms = manifest.get("platforms")
    if not isinstance(platforms, list) or any(not isinstance(item, str) for item in platforms) or platform not in platforms:
        raise VerificationError(f"runtime package does not declare platform {platform}")
    declared_files = manifest.get("files")
    if not isinstance(declared_files, dict) or not declared_files:
        raise VerificationError("runtime manifest files must be a non-empty object")
    normalized: dict[str, str] = {}
    for raw_path, digest in declared_files.items():
        rel = _safe_package_path(raw_path)
        if rel == "manifest.json" or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise VerificationError("runtime manifest file entry has an invalid path or digest")
        normalized[rel] = digest
    actual = _package_files(addon)
    if actual != set(normalized):
        missing = sorted(set(normalized) - actual)
        unexpected = sorted(actual - set(normalized))
        raise VerificationError(f"runtime package file closure differs from manifest (missing={missing}, unexpected={unexpected})")
    for relative, digest in normalized.items():
        path = addon.joinpath(*PurePosixPath(relative).parts)
        if _sha256(path) != digest:
            raise VerificationError(f"runtime package file hash mismatch: {relative}")
    dependencies_path = addon / "dependencies.json"
    try:
        dependencies = json.loads(dependencies_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise VerificationError("runtime dependencies metadata is unreadable") from exc
    if (not isinstance(dependencies, dict) or dependencies.get("schema") != "ov.native-dependencies/v1"
            or dependencies.get("godot") != manifest["godot"] or dependencies.get("precision") != manifest["precision"]):
        raise VerificationError("runtime dependency metadata disagrees with manifest engine or precision")
    extension_path = addon / "ov_toolkit.gdextension"
    extension = configparser.ConfigParser(interpolation=None)
    try:
        with extension_path.open(encoding="utf-8") as stream:
            extension.read_file(stream)
        entry = extension["configuration"]["entry_symbol"].strip('"')
        minimum = extension["configuration"]["compatibility_minimum"].strip('"')
        libraries = {key: value.strip('"') for key, value in extension["libraries"].items()}
    except (OSError, KeyError, configparser.Error) as exc:
        raise VerificationError("runtime GDExtension configuration is malformed") from exc
    if entry != "ov_toolkit_library_init" or minimum != "4.7" or platform not in libraries:
        raise VerificationError("runtime GDExtension API entry, compatibility, or platform mapping is invalid")
    library = libraries[platform]
    if not library.startswith("res://addons/ov_toolkit/"):
        raise VerificationError("runtime GDExtension library path escapes addons/ov_toolkit")
    library_rel = library.removeprefix("res://addons/ov_toolkit/")
    if library_rel not in normalized:
        raise VerificationError("runtime platform library is not included in the verified manifest closure")
    return {"manifest_sha256": manifest_sha256, "version": manifest["version"], "godot": manifest["godot"],
            "precision": manifest["precision"], "source_identity": manifest["source_identity"],
            "platform": platform, "file_count": len(normalized), "library": library_rel}


def _read_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise VerificationError(f"{label} must be readable UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise VerificationError(f"{label} must be a JSON object")
    return value


def _check_project_sources(project: Path, package: dict[str, Any]) -> dict[str, str]:
    if project.is_symlink() or not project.is_dir():
        raise VerificationError(f"consumer project is missing: {project.name}")
    source_hashes: dict[str, str] = {}
    for name in CONSUMER_FILES:
        path = project / name
        if path.is_symlink() or not path.is_file():
            raise VerificationError(f"consumer project is missing source file {name}: {project.name}")
        source_hashes[name] = _sha256(path)
    pin = _read_json(project / "runtime-pin.json", f"{project.name} runtime pin")
    expected = {"manifest_sha256": package["manifest_sha256"], "godot": package["godot"],
        "source_identity": package["source_identity"]}
    if pin != expected:
        raise VerificationError(f"consumer source pin differs from package identity: {project.name}")
    verify_source = (project / "verify.gd").read_text(encoding="utf-8")
    for marker in REQUIRED_API_MARKERS[project.name]:
        if marker not in verify_source:
            raise VerificationError(f"consumer fixture is missing required native API marker {marker}: {project.name}")
    return source_hashes


def _run(runner: CommandRunner, argv: Sequence[str], label: str, timeout: int) -> subprocess.CompletedProcess[str]:
    try:
        result = runner(list(argv), capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise VerificationError(f"{label} could not complete: {type(exc).__name__}") from exc
    if result.returncode != 0:
        tail = "\n".join((result.stdout + "\n" + result.stderr).splitlines()[-20:])
        raise VerificationError(f"{label} failed with exit {result.returncode}:\n{tail}")
    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    bad_lines = []
    for raw_line in combined.splitlines():
        line = re.sub(r"\x1b\[[0-9;]*m", "", raw_line)
        if sys.platform == "darwin" and line == MACOS_CA_NOTICE:
            continue
        if any(marker in line for marker in ("SCRIPT ERROR:", "ERROR:", "Parse Error:", "Program crashed")):
            bad_lines.append(line)
    if bad_lines:
        raise VerificationError(f"{label} emitted engine errors:\n" + "\n".join(bad_lines[-20:]))
    return result


def verify_consumers(addon: Path, manifest_sha256: str, godot: Path, platform: str,
                     examples_root: Path, runner: CommandRunner = subprocess.run) -> dict[str, Any]:
    if not godot.is_absolute() or not godot.is_file():
        raise VerificationError("--godot must name an existing absolute executable")
    if not examples_root.is_absolute() or examples_root.is_symlink() or not examples_root.is_dir():
        raise VerificationError("--examples-root must name an existing absolute directory")
    package = inspect_package(addon, manifest_sha256, platform)
    projects = {name: examples_root / name for name in EXPECTED_CONSUMERS}
    source_hashes = {name: _check_project_sources(project, package) for name, project in projects.items()}
    version = _run(runner, [str(godot), "--version"], "Godot version probe", 30)
    actual_version = (version.stdout or "").strip()
    if actual_version != package["godot"]:
        raise VerificationError(f"Godot engine version mismatch: expected {package['godot']}, got {actual_version}")
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="native-consumer-verification-") as temp_root:
        temporary_root = Path(temp_root)
        for project_name, source_project in projects.items():
            destination = temporary_root / project_name
            destination.mkdir()
            for filename in CONSUMER_FILES:
                shutil.copyfile(source_project / filename, destination / filename)
            installed_addon = destination / "addons" / "ov_toolkit"
            installed_addon.parent.mkdir(parents=True)
            shutil.copytree(addon, installed_addon, symlinks=False)
            inspect_package(installed_addon, manifest_sha256, platform)
            # Discover the verified extension before editor documentation starts;
            # Godot 4.7.2 can otherwise run a deferred doc callback after cleanup.
            extension_list = destination / ".godot" / "extension_list.cfg"
            extension_list.parent.mkdir()
            extension_list.write_text(EXTENSION_RESOURCE_PATH + "\n", encoding="utf-8")
            bootstrap_sha256 = _sha256(extension_list)
            import_result = _run(runner,
                [str(godot), "--headless", "--rendering-method", "gl_compatibility", "--rendering-driver", "opengl3", "--editor", "--path", str(destination), "--import"],
                f"{project_name} strict editor import", 300)
            inspect_package(installed_addon, manifest_sha256, platform)
            if extension_list.is_symlink() or _sha256(extension_list) != bootstrap_sha256:
                raise VerificationError(f"{project_name} import changed the validated extension list")
            fixture_result = _run(runner,
                [str(godot), "--headless", "--rendering-method", "gl_compatibility", "--rendering-driver", "opengl3", "--path", str(destination), "--script", "res://verify.gd"],
                f"{project_name} native API fixture", 180)
            markers = REQUIRED_API_MARKERS[project_name]
            if markers[-1] not in (fixture_result.stdout or ""):
                raise VerificationError(f"{project_name} native API fixture did not emit all required markers")
            results.append({"project": project_name, "import_exit": import_result.returncode,
                "fixture_exit": fixture_result.returncode, "markers": list(markers),
                "extension_list_sha256": bootstrap_sha256,
                "import_log": (import_result.stdout or "") + (import_result.stderr or ""),
                "fixture_log": (fixture_result.stdout or "") + (fixture_result.stderr or "")})
    final_hashes = {name: {filename: _sha256(project / filename) for filename in CONSUMER_FILES}
        for name, project in projects.items()}
    if final_hashes != source_hashes:
        raise VerificationError("source consumer files changed during temporary verification")
    return {"ok": True, "package": package, "consumers": results,
            "source_hashes": source_hashes, "temporary_projects_removed": True}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--addon", type=Path, required=True)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--godot", type=Path, required=True)
    parser.add_argument("--platform", required=True)
    parser.add_argument("--examples-root", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = verify_consumers(args.addon, args.manifest_sha256, args.godot, args.platform, args.examples_root)
        print(json.dumps(report, sort_keys=True))
        return 0
    except (VerificationError, OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
