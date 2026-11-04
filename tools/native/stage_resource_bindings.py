#!/usr/bin/env python3
"""Stage explicitly pinned Godot script and scene native-class bindings.

The source project is read-only. Selected scripts and scenes are transformed
into a fresh output tree; the receipt records source and staged hashes and the
exact number of scene nodes changed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
from typing import Any

PROFILE_SCHEMA = "ov.native_resource_bindings/v1"
RECEIPT_SCHEMA = "ov.native_resource_stage_receipt/v1"
RECEIPT_NAME = "stage-provenance.json"
HASH_RE = re.compile(r"^[0-9a-f]{64}$")
CLASS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ATTR_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)="((?:\\.|[^"])*)"')
NODE_HEADER_RE = re.compile(r"^\[node\b")
SECTION_RE = re.compile(r"^\[")
SCRIPT_ASSIGNMENT_RE = re.compile(r'^\s*script\s*=\s*ExtResource\(\s*"([^"]+)"\s*\)\s*(?:#.*)?(?:\r?\n)?$')


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _relative_path(value: Any, label: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ValueError(f"{label} must be a canonical relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or path.as_posix() != value:
        raise ValueError(f"{label} must be a canonical relative POSIX path")
    if any(part in ("", ".", "..") for part in path.parts):
        raise ValueError(f"{label} contains an unsafe path component")
    return path


def _read_input(root: Path, relative: PurePosixPath, label: str) -> bytes:
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"{label} path contains a symlink: {relative.as_posix()}")
    if not current.is_file():
        raise ValueError(f"{label} file is missing: {relative.as_posix()}")
    return current.read_bytes()


def _check_hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        raise ValueError(f"{label} must be a lowercase SHA-256 digest")
    return value


def _parse_profile(profile_bytes: bytes) -> list[dict[str, Any]]:
    try:
        profile = json.loads(profile_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("binding profile is not valid UTF-8 JSON") from exc
    if not isinstance(profile, dict) or profile.get("schema") != PROFILE_SCHEMA:
        raise ValueError("binding profile schema is invalid")
    bindings = profile.get("bindings")
    if not isinstance(bindings, list) or not bindings:
        raise ValueError("binding profile must select at least one script binding")
    seen_scripts: set[str] = set()
    seen_scenes: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for index, binding in enumerate(bindings):
        label = f"bindings[{index}]"
        if not isinstance(binding, dict):
            raise ValueError(f"{label} must be an object")
        script = _relative_path(binding.get("script_path"), f"{label}.script_path")
        script_name = script.as_posix()
        if script_name in seen_scripts:
            raise ValueError(f"duplicate selected script: {script_name}")
        seen_scripts.add(script_name)
        script_hash = _check_hash(binding.get("script_sha256"), f"{label}.script_sha256")
        expected_extends = binding.get("expected_extends")
        native_class = binding.get("native_class")
        if not isinstance(expected_extends, str) or not CLASS_RE.fullmatch(expected_extends):
            raise ValueError(f"{label}.expected_extends is invalid")
        if not isinstance(native_class, str) or not CLASS_RE.fullmatch(native_class):
            raise ValueError(f"{label}.native_class is invalid")
        scenes = binding.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            raise ValueError(f"{label}.scenes must explicitly bind at least one scene")
        normalized_scenes: list[dict[str, Any]] = []
        for scene_index, scene in enumerate(scenes):
            scene_label = f"{label}.scenes[{scene_index}]"
            if not isinstance(scene, dict):
                raise ValueError(f"{scene_label} must be an object")
            scene_path = _relative_path(scene.get("scene_path"), f"{scene_label}.scene_path")
            scene_name = scene_path.as_posix()
            if scene_name in seen_scenes:
                raise ValueError(f"duplicate selected scene: {scene_name}")
            seen_scenes.add(scene_name)
            scene_hash = _check_hash(scene.get("scene_sha256"), f"{scene_label}.scene_sha256")
            expected_node_class = scene.get("expected_node_class")
            target_node_class = scene.get("native_node_class")
            count = scene.get("expected_node_count")
            if not isinstance(expected_node_class, str) or not CLASS_RE.fullmatch(expected_node_class):
                raise ValueError(f"{scene_label}.expected_node_class is invalid")
            if target_node_class != native_class:
                raise ValueError(f"{scene_label}.native_node_class must match the script native_class")
            if type(count) is not int or count < 1:
                raise ValueError(f"{scene_label}.expected_node_count must be a positive integer")
            normalized_scenes.append({
                "scene_path": scene_name,
                "scene_sha256": scene_hash,
                "expected_node_class": expected_node_class,
                "native_node_class": target_node_class,
                "expected_node_count": count,
            })
        normalized.append({
            "script_path": script_name,
            "script_sha256": script_hash,
            "expected_extends": expected_extends,
            "native_class": native_class,
            "scenes": normalized_scenes,
        })
    return normalized


def _transform_extends(data: bytes, expected: str, native: str, path: str) -> tuple[bytes, dict[str, Any]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"selected script is not UTF-8: {path}") from exc
    lines = text.splitlines(keepends=True)
    first_nonempty = next((index for index, line in enumerate(lines) if line.strip()), None)
    if first_nonempty is None:
        raise ValueError(f"selected script is empty: {path}")
    line = lines[first_nonempty]
    body = line.rstrip("\r\n")
    match = re.fullmatch(r"[ \t]*extends[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]*(?:#.*)?", body)
    if not match or match.group(1) != expected:
        got = match.group(1) if match else "no leading extends declaration"
        raise ValueError(f"script extends mismatch for {path}: expected {expected}, got {got}")
    # The pinned full legacy file is evidence and migration input only. Native
    # class behavior lives in C++; retaining any GDScript body here could restore
    # the legacy algorithm or override the native implementation.
    output = f"extends {native}\n".encode("utf-8")
    return output, {"operation": "replace_script_with_native_binding", "from": expected, "to": native}


def _attributes(line: str) -> dict[str, str]:
    return {key: value.replace('\\"', '"').replace('\\\\', '\\')
            for key, value in ATTR_RE.findall(line)}


def _transform_scene(data: bytes, script_resource_path: str, expected_node_class: str,
                     native_node_class: str, expected_count: int, scene_path: str) -> tuple[bytes, int]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"selected scene is not UTF-8: {scene_path}") from exc
    lines = text.splitlines(keepends=True)
    resource_ids: set[str] = set()
    for line in lines:
        if not line.startswith("[ext_resource"):
            continue
        attrs = _attributes(line)
        if attrs.get("type") == "Script" and attrs.get("path") == script_resource_path:
            resource_id = attrs.get("id")
            if not resource_id:
                raise ValueError(f"selected script ext_resource has no id in {scene_path}")
            resource_ids.add(resource_id)
    if not resource_ids:
        raise ValueError(f"scene does not declare selected script {script_resource_path}: {scene_path}")

    changed = 0
    index = 0
    while index < len(lines):
        if not NODE_HEADER_RE.match(lines[index]):
            index += 1
            continue
        end = index + 1
        while end < len(lines) and not SECTION_RE.match(lines[end]):
            end += 1
        matching_ids: set[str] = set()
        for line in lines[index + 1:end]:
            match = SCRIPT_ASSIGNMENT_RE.fullmatch(line)
            if match and match.group(1) in resource_ids:
                matching_ids.add(match.group(1))
        if len(matching_ids) > 1:
            raise ValueError(f"scene node has multiple selected script bindings: {scene_path}")
        if matching_ids:
            attrs = _attributes(lines[index])
            got = attrs.get("type")
            if got != expected_node_class:
                raise ValueError(f"scene node class mismatch in {scene_path}: expected {expected_node_class}, got {got}")
            # The closing quote is followed by `]` in a normal TSCN header;
            # neither is a word character, so a trailing word boundary fails.
            pattern = re.compile(r'(\btype=")' + re.escape(expected_node_class) + r'(")')
            updated, replacements = pattern.subn(lambda m: m.group(1) + native_node_class + m.group(2), lines[index], count=1)
            if replacements != 1:
                raise ValueError(f"scene node class declaration could not be updated: {scene_path}")
            lines[index] = updated
            changed += 1
        index = end
    if changed != expected_count:
        raise ValueError(f"selected node count mismatch in {scene_path}: expected {expected_count}, found {changed}")
    return "".join(lines).encode("utf-8"), changed


def _resolve_roots(source_root: Path, output_root: Path) -> tuple[Path, Path]:
    if source_root.is_symlink() or not source_root.is_dir():
        raise ValueError("source_root must be a real directory")
    source = source_root.resolve(strict=True)
    if output_root.exists() or output_root.is_symlink():
        raise ValueError("output_root must not exist")
    output = output_root.resolve(strict=False)
    if source == output or source in output.parents or output in source.parents:
        raise ValueError("output_root must be separate from source_root")
    return source, output


def stage(source_root: Path, output_root: Path, profile_path: Path) -> dict[str, Any]:
    """Validate, transform, then atomically publish only profile-selected files."""
    source, output = _resolve_roots(source_root, output_root)
    if profile_path.is_symlink() or not profile_path.is_file():
        raise ValueError("profile must be a regular non-symlink file")
    profile_bytes = profile_path.read_bytes()
    bindings = _parse_profile(profile_bytes)
    source_bytes: dict[str, bytes] = {}
    expected_hashes: dict[str, str] = {}
    for binding in bindings:
        name = binding["script_path"]
        source_bytes[name] = _read_input(source, PurePosixPath(name), "script")
        expected_hashes[name] = binding["script_sha256"]
        for scene in binding["scenes"]:
            scene_name = scene["scene_path"]
            source_bytes[scene_name] = _read_input(source, PurePosixPath(scene_name), "scene")
            expected_hashes[scene_name] = scene["scene_sha256"]
    for name, data in source_bytes.items():
        if sha256_bytes(data) != expected_hashes[name]:
            raise ValueError(f"source hash mismatch: {name}")

    transformed: dict[str, bytes] = {}
    receipt_files: dict[str, dict[str, Any]] = {}
    for binding in bindings:
        script_name = binding["script_path"]
        script_bytes, script_transform = _transform_extends(
            source_bytes[script_name], binding["expected_extends"], binding["native_class"], script_name,
        )
        if script_name in transformed and transformed[script_name] != script_bytes:
            raise ValueError(f"conflicting bindings for selected script: {script_name}")
        transformed[script_name] = script_bytes
        receipt_files[script_name] = {
            "source_sha256": sha256_bytes(source_bytes[script_name]),
            "staged_sha256": sha256_bytes(script_bytes),
            "transform": script_transform,
            "changed_node_count": 0,
        }
        script_resource_path = "res://" + script_name
        for scene in binding["scenes"]:
            scene_name = scene["scene_path"]
            scene_bytes, changed = _transform_scene(
                source_bytes[scene_name], script_resource_path,
                scene["expected_node_class"], scene["native_node_class"],
                scene["expected_node_count"], scene_name,
            )
            if scene_name in transformed and transformed[scene_name] != scene_bytes:
                raise ValueError(f"conflicting bindings for selected scene: {scene_name}")
            transformed[scene_name] = scene_bytes
            receipt_files[scene_name] = {
                "source_sha256": sha256_bytes(source_bytes[scene_name]),
                "staged_sha256": sha256_bytes(scene_bytes),
                "transform": {
                    "operation": "replace_declared_node_class_for_script",
                    "script_resource_path": script_resource_path,
                    "from": scene["expected_node_class"],
                    "to": scene["native_node_class"],
                },
                "changed_node_count": changed,
            }

    receipt = {
        "schema": RECEIPT_SCHEMA,
        "profile_sha256": sha256_bytes(profile_bytes),
        "files": dict(sorted(receipt_files.items())),
    }
    receipt_bytes = (json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")

    output.parent.mkdir(parents=True, exist_ok=True)
    stage_root = Path(tempfile.mkdtemp(prefix=f".{output.name}.stage-", dir=output.parent))
    try:
        for name, data in sorted(transformed.items()):
            destination = stage_root / PurePosixPath(name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        with (stage_root / RECEIPT_NAME).open("xb") as stream:
            stream.write(receipt_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(stage_root, output)
        parent_fd = os.open(output.parent, os.O_RDONLY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)
    finally:
        if stage_root.exists():
            shutil.rmtree(stage_root)
    return {"output_root": str(output), "receipt": receipt}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--profile", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = stage(args.source_root, args.output_root, args.profile)
    except (OSError, ValueError) as exc:
        print(f"native resource staging refused: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"output_root": result["output_root"], "files": len(result["receipt"]["files"]),
                      "profile_sha256": result["receipt"]["profile_sha256"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
