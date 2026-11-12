#!/usr/bin/env python3
"""Package exact extension libraries and resources into a verified addon.

The output is exclusive and contains no source-tree links. This packages only
supplied platform artifacts; it cannot establish their runtime compatibility.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct

PLATFORMS = {
    "macos.arm64": "libov_toolkit.macos.arm64.dylib",
    "linux.arm64": "libov_toolkit.linux.arm64.so",
    "linux.x86_64": "libov_toolkit.linux.x86_64.so",
    "windows.x86_64": "libov_toolkit.windows.x86_64.dll",
    "android.arm64": "libov_toolkit.android.arm64.so",
    "web.wasm32": "libov_toolkit.web.wasm32.wasm",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_library(platform: str, library: Path) -> None:
    """Reject archives and wrong architectures before publishing an addon."""
    with library.open("rb") as stream:
        header = stream.read(256)
    if platform == "web.wasm32":
        if header[:8] != b"\0asm\1\0\0\0" or b"dylink" not in header:
            raise ValueError("Web library must be a WASM dynamic side module")
    elif platform.startswith(("linux.", "android.")):
        expected = 183 if platform.endswith("arm64") else 62
        if len(header) < 20 or header[:6] != b"\x7fELF\2\1" or struct.unpack_from("<H", header, 16)[0] != 3 or struct.unpack_from("<H", header, 18)[0] != expected:
            raise ValueError(("Android" if platform.startswith("android.") else "Linux") + " library must be an ELF shared object of the selected architecture")
    elif platform == "windows.x86_64":
        pe = struct.unpack_from("<I", header, 0x3C)[0] if len(header) >= 0x40 else 0
        if (header[:2] != b"MZ" or pe < 0x40 or pe + 26 > len(header) or header[pe:pe + 4] != b"PE\0\0"
                or struct.unpack_from("<H", header, pe + 4)[0] != 0x8664
                or not struct.unpack_from("<H", header, pe + 22)[0] & 0x2000
                or struct.unpack_from("<H", header, pe + 24)[0] != 0x20B):
            raise ValueError("Windows library must be an x86-64 PE32+ DLL (header missing, truncated or out of range)")
    elif platform == "macos.arm64":
        if len(header) < 16 or header[:4] != b"\xcf\xfa\xed\xfe" or struct.unpack_from("<I", header, 4)[0] != 0x0100000c or struct.unpack_from("<I", header, 12)[0] != 6:
            raise ValueError("macOS library must be an ARM64 Mach-O dylib")


def package(output: Path, version: str, libraries: dict[str, Path], source_identity: str,
            dependency_lock: Path, resources: Path | None = None, source_commit: str = "",
            protocol_constants: Path | None = None) -> dict:
    if not version.strip() or not re.fullmatch(r"sha256:[0-9a-f]{64}", source_identity) or not libraries:
        raise ValueError("version, exact source identity and at least one library are required")
    if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("the full 40-digit source commit is required")
    if any(key not in PLATFORMS for key in libraries):
        raise ValueError("unsupported platform identifier")
    for platform, library in libraries.items():
        if library.is_symlink() or not library.is_file() or library.stat().st_size == 0:
            raise ValueError("library must be a nonempty regular file")
        validate_library(platform, library)
    if output.exists():
        raise ValueError("output already exists")
    dependency_bytes = dependency_lock.read_bytes()
    lock = json.loads(dependency_bytes)
    addon = output / "addons/ov_toolkit"
    (addon / "bin").mkdir(parents=True)
    entries = {}
    lines = ["[configuration]", 'entry_symbol = "ov_toolkit_library_init"',
             'compatibility_minimum = "4.7"', "reloadable = false", "", "[libraries]"]
    for key, source in sorted(libraries.items()):
        relative = "bin/" + PLATFORMS[key]
        destination = addon / relative
        shutil.copyfile(source, destination)
        entries[relative] = sha(destination)
        lines.append(f'{key} = "res://addons/ov_toolkit/{relative}"')
    if resources:
        for path in sorted(resources.rglob("*")):
            if path.is_symlink():
                raise ValueError("resource symlink rejected")
            if path.is_file():
                relative = "resources/" + path.relative_to(resources).as_posix()
                destination = addon / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, destination)
                entries[relative] = sha(destination)
    if protocol_constants:
        constants = json.loads(protocol_constants.read_bytes())
        if constants.get("schema") != "ov.protocol-constants/v1" or constants.get("toolkit_version") != version:
            raise ValueError("protocol constants were generated for a different toolkit version")
        shutil.copyfile(protocol_constants, addon / "protocol_constants.json")
        entries["protocol_constants.json"] = sha(addon / "protocol_constants.json")
    descriptor = addon / "ov_toolkit.gdextension"
    descriptor.write_text("\n".join(lines) + "\n")
    entries["ov_toolkit.gdextension"] = sha(descriptor)
    uid = addon / "ov_toolkit.gdextension.uid"
    uid.write_text("uid://y8bnmshj74sp\n")
    entries["ov_toolkit.gdextension.uid"] = sha(uid)
    (addon / "dependencies.json").write_bytes(dependency_bytes)
    entries["dependencies.json"] = sha(addon / "dependencies.json")
    manifest = {"schema": "ov.runtime-package/v1", "version": version,
                "source_identity": source_identity, "source_commit": source_commit, "godot": lock["godot"],
                "precision": lock["precision"], "platforms": sorted(libraries), "files": entries}
    (addon / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    return manifest


def verify(addon: Path) -> dict:
    if addon.is_symlink():
        raise ValueError("addon symlink rejected")
    addon = addon.resolve(strict=True)
    if (addon / "manifest.json").is_symlink():
        raise ValueError("manifest symlink rejected")
    manifest = json.loads((addon / "manifest.json").read_text())
    if manifest.get("schema") != "ov.runtime-package/v1":
        raise ValueError("unknown runtime package")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", manifest.get("source_identity", "")):
        raise ValueError("missing exact source digest")
    expected = set(manifest["files"]) | {"manifest.json"}
    actual = {path.relative_to(addon).as_posix() for path in addon.rglob("*") if path.is_file()}
    if actual != expected:
        raise ValueError("package closure differs")
    for name, expected_sha in manifest["files"].items():
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("unsafe package entry")
        path = addon / name
        current = addon
        for part in Path(name).parts:
            current = current / part
            if current.is_symlink():
                raise ValueError("symlink in package")
        if sha(path) != expected_sha:
            raise ValueError("package digest mismatch: " + name)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--version", required=True)
    build.add_argument("--source-identity", required=True)
    build.add_argument("--source-commit", required=True, help="full Git commit the libraries were built from")
    build.add_argument("--dependency-lock", type=Path, required=True)
    build.add_argument("--library", action="append", required=True, help="platform=path")
    build.add_argument("--resources", type=Path)
    build.add_argument("--protocol-constants", type=Path, required=True,
                       help="protocol_constants.json generated by the native build")
    check = sub.add_parser("verify")
    check.add_argument("addon", type=Path)
    args = parser.parse_args()
    if args.command == "verify":
        result = verify(args.addon)
    else:
        libraries = {}
        for item in args.library:
            key, value = item.split("=", 1)
            if key in libraries:
                raise ValueError("duplicate platform")
            libraries[key] = Path(value)
        result = package(args.output, args.version, libraries, args.source_identity,
                         args.dependency_lock, args.resources, args.source_commit,
                         args.protocol_constants)
    print(json.dumps({"schema": result["schema"], "platforms": result["platforms"],
                      "version": result["version"], "files": len(result["files"])}, indent=2))


if __name__ == "__main__":
    main()
