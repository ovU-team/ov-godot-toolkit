#!/usr/bin/env python3
"""The per-world release record and the client compatibility rule.

A world's release record names what a client needs in order to load that world:

    {"schema": "ovu.world-release.v1", "world": "Hub2012",
     "format_version": 1,               # content format: the layout and meaning of the world's packages and records
     "runtime_version": "0.51.0-dev.21",  # the toolkit runtime the packages were built against (toolkit VERSION)
     "min_client_version": "0.53.0",      # the oldest client that can load the world
     "world_version": 3}                  # the world's own counter: 1 when new, +1 when its packages or record change

`world_version` is the one counter of a world's releases. Whoever builds a world's packages sets it (the client's
`tools/world_to_r2.py catalog` step: 1 for a new world, the old catalog entry's value when nothing changed, else +1); the
kit publishes it unchanged, the instance reads it from the manifest, and the client drops its cached packages of the world
when it differs from the one it last saw. There is no second counter.

Versions are semantic versions (https://semver.org/ section 11 precedence; build metadata after `+` is ignored). A
prerelease sorts below its release, so `0.53.0-dev.1 < 0.53.0`.

The compatibility rule, the same in the client (`scripts/version_gate.gd`), the authority (`client_version_policy.gd`)
and the kit:

* A world with no `min_client_version` accepts every client.
* A client whose version is missing or not a semantic version is refused with `client_version_unknown`.
* A client below `min_client_version` is refused with `client_too_old`.
* Otherwise the client may launch the world.

`python3 release_metadata.py --world W --min-client-version V --output generated/release/W.json`
writes the record; the toolkit's own VERSION file supplies `runtime_version` unless `--runtime-version` is given.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SCHEMA = "ovu.world-release.v1"
FORMAT_VERSION = 1
"""The content format this toolkit writes. Raise it when a package or record changes meaning for the client."""
SEMVER = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-((?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")
WORLD = re.compile(r"[A-Za-z0-9_-]{1,64}")
CLIENT_TOO_OLD = "client_too_old"
CLIENT_VERSION_UNKNOWN = "client_version_unknown"
ROOT = Path(__file__).resolve().parents[2]


class ReleaseError(ValueError):
    """A release record or version is malformed."""


def parse(version) -> tuple:
    """(major, minor, patch, prerelease identifiers) of a semantic version; ReleaseError when it is not one."""
    m = SEMVER.fullmatch(version) if isinstance(version, str) else None
    if not m:
        raise ReleaseError(f"not a semantic version: {version!r}")
    pre = m.group(4).split(".") if m.group(4) else []
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), pre


def compare(a: str, b: str) -> int:
    """-1, 0 or 1 by semantic-version precedence."""
    (*ac, apre), (*bc, bpre) = parse(a), parse(b)
    if ac != bc:
        return -1 if ac < bc else 1
    if apre == bpre:
        return 0
    if not apre or not bpre:
        return 1 if not apre else -1  # a release is above its prereleases
    for x, y in zip(apre, bpre):
        if x == y:
            continue
        if x.isdigit() and y.isdigit():
            return -1 if int(x) < int(y) else 1
        if x.isdigit() != y.isdigit():
            return -1 if x.isdigit() else 1  # numeric identifiers sort below alphanumeric ones
        return -1 if x < y else 1
    return -1 if len(apre) < len(bpre) else 1 if len(apre) > len(bpre) else 0


def check_client(client_version, min_client_version) -> dict:
    """The compatibility rule. {"ok": True} or {"ok": False, "code", "message"}; the messages are what a player reads."""
    if not min_client_version:
        return {"ok": True}
    try:
        too_old = compare(client_version, min_client_version) < 0
    except ReleaseError:
        return {"ok": False, "code": CLIENT_VERSION_UNKNOWN,
                "message": "This client does not report a version ovU can read, so it cannot tell whether it can enter this world. "
                           f"Update ovU to {min_client_version} or newer."}
    if too_old:
        return {"ok": False, "code": CLIENT_TOO_OLD,
                "message": f"This world needs ovU {min_client_version} or newer; you are running {client_version}. Update ovU to enter it."}
    return {"ok": True}


def release_doc(world: str, min_client_version: str, runtime_version: str, format_version: int = FORMAT_VERSION,
                world_version: int = 1) -> dict:
    doc = {"schema": SCHEMA, "world": world, "format_version": format_version, "runtime_version": runtime_version,
           "min_client_version": min_client_version, "world_version": world_version}
    return validate(doc)


def validate(doc) -> dict:
    """The record itself when it is well formed (exactly these keys, real semantic versions), else ReleaseError."""
    keys = {"schema", "world", "format_version", "runtime_version", "min_client_version", "world_version"}
    if not isinstance(doc, dict) or set(doc) != keys or doc["schema"] != SCHEMA:
        raise ReleaseError("a world release record has exactly: " + ", ".join(sorted(keys)))
    if not isinstance(doc["world"], str) or not WORLD.fullmatch(doc["world"]):
        raise ReleaseError("world name is not valid")
    if type(doc["format_version"]) is not int or doc["format_version"] < 1:
        raise ReleaseError("format_version must be an integer of at least 1")
    if type(doc["world_version"]) is not int or doc["world_version"] < 1:
        raise ReleaseError("world_version must be an integer of at least 1")
    parse(doc["runtime_version"])
    parse(doc["min_client_version"])
    return doc


def runtime_version() -> str:
    return (ROOT / "VERSION").read_text().strip()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Write a world's release record.")
    ap.add_argument("--world", required=True)
    ap.add_argument("--min-client-version", required=True)
    ap.add_argument("--runtime-version", default=None, help="defaults to the toolkit VERSION file")
    ap.add_argument("--world-version", type=int, default=1, help="the world's counter; world_to_r2.py catalog raises it when the packages change")
    ap.add_argument("--output", required=True, type=Path)
    a = ap.parse_args(argv)
    doc = release_doc(a.world, a.min_client_version, a.runtime_version or runtime_version(), world_version=a.world_version)
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(doc, sort_keys=True, indent=2) + "\n")
    print(json.dumps(doc, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
