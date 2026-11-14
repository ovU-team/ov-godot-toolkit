#!/usr/bin/env python3
"""Seed an ovU instance's object storage with converted world packages.

Publishes the layout the instance catalog serves (ovU-backend ``actix/src/catalog.rs``)
under ``--storage``::

    catalog-meta.json            {"client_version", "toolkit": {"version", "revision"}}
    worlds/<world_id>.json       {"title", "entry_scene", "packages": [ids], "uid_registry"?}
    packages/<id>.pck            package bytes
    packages/<id>.pck.sha256     lowercase SHA-256 of the .pck

Every file is written to a temporary name in its own directory and renamed into place.
Packages go first and a package's hash file follows its bytes, because the catalog lists a
package only once both exist; the world descriptor is written last so a world never appears
before its packages. A package that is already stored is never overwritten: identical bytes
are left alone, different bytes or bytes that no longer match their recorded hash abort the
run before anything is written. Re-running with the same inputs changes nothing.

``--converter-output`` reads one streaming world directory (``base.pck`` and
``catalog-manifest.json``) and cross-checks the manifest's recorded package hash against the
file, so a converter output that was edited or truncated after the build is refused.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from converters.content_names import WORLD  # noqa: E402

ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
DIGEST = re.compile(r"^[0-9a-f]{64}$")
CHUNK = 1 << 20


class SeedError(Exception):
    """The inputs or the existing storage contents make seeding unsafe."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def _fsync_dir(path: Path) -> None:
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _publish(target: Path, write) -> None:
    """Write through ``write(handle)`` to a temp file beside ``target``, then rename it over."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            write(handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, target)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    _fsync_dir(target.parent)


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SeedError(f"existing {path.name} is unreadable: {error}") from error


def _check_id(kind: str, value: str) -> str:
    if not ID.fullmatch(value):
        raise SeedError(f"{kind} id {value!r} does not match {ID.pattern}")
    return value


def plan_package(storage: Path, package_id: str, source: Path) -> tuple[str, bool]:
    """Return ``(sha256, needs_write)``; raise if storage already holds different bytes."""
    _check_id("package", package_id)
    if source.is_symlink() or not source.is_file() or source.stat().st_size == 0:
        raise SeedError(f"package source {source} is not a non-empty regular file")
    digest = file_sha256(source)
    stored = storage / "packages" / f"{package_id}.pck"
    recorded_path = storage / "packages" / f"{package_id}.pck.sha256"
    if not stored.exists() and not recorded_path.exists():
        return digest, True
    if stored.exists():
        actual = file_sha256(stored)
        recorded = recorded_path.read_text(encoding="ascii", errors="replace").strip() if recorded_path.is_file() else None
        if recorded is not None and recorded != actual:
            raise SeedError(f"package {package_id} is corrupt in storage: bytes hash {actual}, recorded {recorded}")
        if actual != digest:
            raise SeedError(f"package {package_id} already stored with hash {actual}; refusing to replace it with {digest}")
        return digest, recorded is None
    raise SeedError(f"package {package_id} has a hash file but no bytes in storage; remove the stray .sha256 first")


def seed(storage: Path, *, client_version: str, toolkit_version: str, toolkit_revision: str,
         world_id: str, title: str, entry_scene: str, packages: list[tuple[str, Path]],
         uid_registry: dict[str, str] | None = None, update_meta: bool = False,
         content_addressed: bool = False) -> list[str]:
    """Seed ``storage`` and return the relative keys that were written (empty when nothing changed)."""
    _check_id("world", world_id)
    if not packages:
        raise SeedError("a world needs at least one package")
    ids = [package_id for package_id, _ in packages]
    if len(set(ids)) != len(ids):
        raise SeedError("package ids repeat")
    if not title.strip() or not entry_scene.startswith("res://generated/") or not entry_scene.endswith(".tscn"):
        raise SeedError("title must be non-empty and entry_scene must be a res://generated/... .tscn path")
    if uid_registry is not None and (set(uid_registry) != {"path", "sha256"} or not DIGEST.fullmatch(uid_registry["sha256"])):
        raise SeedError("uid_registry needs exactly path and a lowercase sha256")
    for field, value in (("client version", client_version), ("toolkit version", toolkit_version), ("toolkit revision", toolkit_revision)):
        if not value.strip():
            raise SeedError(f"{field} must not be empty")
    if not storage.is_dir():
        raise SeedError(f"storage directory {storage} does not exist")

    meta = {"client_version": client_version, "toolkit": {"version": toolkit_version, "revision": toolkit_revision}}
    meta_path = storage / "catalog-meta.json"
    if meta_path.exists() and _read_json(meta_path) != meta and not update_meta:
        raise SeedError("catalog-meta.json names a different client/toolkit pair; "
                        "pass --update-meta only if every stored package was rebuilt for the new pair")

    plans = [(package_id, source, *plan_package(storage, package_id, source)) for package_id, source in packages]

    if content_addressed and any(package_id != digest for package_id, _, digest, _ in plans):
        raise SeedError("converter package changed after manifest verification")

    descriptor: dict[str, Any] = {"title": title, "entry_scene": entry_scene, "packages": ids}
    if uid_registry is not None:
        descriptor["uid_registry"] = uid_registry

    written: list[str] = []
    for package_id, source, digest, needs_write in plans:
        pck = storage / "packages" / f"{package_id}.pck"
        if not pck.exists():
            def copy(handle, source=source):
                with source.open("rb") as src:
                    shutil.copyfileobj(src, handle, CHUNK)
            _publish(pck, copy)
            if file_sha256(pck) != digest:
                pck.unlink()
                raise SeedError(f"package {package_id} changed while it was copied")
            written.append(f"packages/{package_id}.pck")
        if needs_write:
            _publish(pck.with_name(pck.name + ".sha256"), lambda handle, digest=digest: handle.write(digest.encode() + b"\n"))
            written.append(f"packages/{package_id}.pck.sha256")
    for key, path, value in (("catalog-meta.json", meta_path, meta), (f"worlds/{world_id}.json", storage / "worlds" / f"{world_id}.json", descriptor)):
        if path.exists() and _read_json(path) == value:
            continue
        _publish(path, lambda handle, value=value: handle.write(_json_bytes(value)))
        written.append(key)
    return written


def from_converter_output(directory: Path, world: str, *, content_addressed: bool = False) -> dict[str, Any]:
    """Defaults for one streaming world directory; the package hash must agree with the manifest."""
    manifest_path = directory / "catalog-manifest.json"
    pck = directory / "base.pck"
    manifest = _read_json(manifest_path)
    if manifest.get("world_id") != world:
        raise SeedError(f"{manifest_path} is for world {manifest.get('world_id')!r}, not {world!r}")
    recorded = manifest.get("base_package_sha256")
    if not isinstance(recorded, str) or not DIGEST.fullmatch(recorded):
        raise SeedError(f"{manifest_path} records no base_package_sha256")
    if not pck.is_file() or file_sha256(pck) != recorded:
        raise SeedError(f"{pck} does not match the base_package_sha256 recorded by the converter")
    world_id = _check_id("world", world.lower())
    provenance = manifest.get("import_provenance", {})
    # The package holds the world scene beside its UID registry, so a package built before the layer folders were
    # renamed names its scene under the folder the registry was recorded in; a package without a recorded
    # registry path is read as the current layout.
    registry_path = provenance.get("uid_registry_path")
    world_root = (registry_path[: -len("/resource-uids.json")] if isinstance(registry_path, str) and registry_path.endswith(f"/{world}/resource-uids.json")
                  else f"res://generated/{WORLD}/{world}")
    result: dict[str, Any] = {
        "world_id": world_id,
        "title": world.replace("_", " "),
        "entry_scene": f"{world_root}/{world}.tscn",
        "packages": [(recorded if content_addressed else f"{world_id}-base", pck)],
    }
    registry_sha = provenance.get("uid_registry_sha256")
    if isinstance(registry_sha, str) and DIGEST.fullmatch(registry_sha):
        result["uid_registry"] = {"path": f"{world_root}/resource-uids.json", "sha256": registry_sha}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--storage", type=Path, required=True, help="instance object_storage_dir (must exist)")
    parser.add_argument("--client-version", required=True, help="client build the packages were made for")
    parser.add_argument("--toolkit-version", required=True)
    parser.add_argument("--toolkit-revision", required=True)
    parser.add_argument("--update-meta", action="store_true", help="replace an existing, different catalog-meta.json")
    parser.add_argument("--converter-output", type=Path, help="streaming world directory (base.pck, catalog-manifest.json)")
    parser.add_argument("--content-addressed", action="store_true",
                        help="use the verified package SHA-256 as its immutable id (converter output only)")
    parser.add_argument("--world", help="source world name for --converter-output, for example Hub2012")
    parser.add_argument("--world-id", help="catalog world id (default: lowercase --world)")
    parser.add_argument("--title")
    parser.add_argument("--entry-scene")
    parser.add_argument("--package", action="append", default=[], metavar="ID=PATH",
                        help="package in mount order; replaces the converter-output package")
    args = parser.parse_args(argv)
    try:
        if args.content_addressed and (not args.converter_output or args.package):
            raise SeedError("--content-addressed requires --converter-output and cannot be combined with --package")
        if args.converter_output:
            if not args.world:
                raise SeedError("--converter-output needs --world")
            defaults = from_converter_output(args.converter_output, args.world, content_addressed=args.content_addressed)
        else:
            defaults = {"packages": []}
        packages = defaults["packages"]
        if args.package:
            packages = []
            for item in args.package:
                package_id, separator, path = item.partition("=")
                if not separator:
                    raise SeedError(f"--package {item!r} is not ID=PATH")
                packages.append((package_id, Path(path)))
        world_id = args.world_id or defaults.get("world_id")
        title = args.title or defaults.get("title")
        entry_scene = args.entry_scene or defaults.get("entry_scene")
        if not (world_id and title and entry_scene):
            raise SeedError("world id, title and entry scene are required without --converter-output")
        written = seed(args.storage, client_version=args.client_version, toolkit_version=args.toolkit_version,
                       toolkit_revision=args.toolkit_revision, world_id=world_id, title=title,
                       entry_scene=entry_scene, packages=packages, uid_registry=defaults.get("uid_registry"),
                       update_meta=args.update_meta, content_addressed=args.content_addressed)
    except SeedError as error:
        print(f"seed refused: {error}", file=sys.stderr)
        return 1
    if written:
        print("\n".join(f"wrote {key}" for key in written))
    else:
        print("storage already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
