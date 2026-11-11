"""Per-world POI, spawn and launch-location data read from the recovered ovNow missions.

Source: the ovNow corpus root (``ONVERSE_SOURCE_ROOT``), every ``*.mis`` below it and
the ``ovNow Levels/*.bat`` launch scripts. Nothing is written to the corpus.

Original behaviour matched (ovNow server scripts, not the 2015 server, whose scripts
are not in the corpus):
  * ``SimSet::findPoi`` (onverse/server/scripts/game.cs) walks the set in order and
    returns the FIRST record whose ``PoiURLName`` matches. ``resolve_poi`` does the same.
  * ``pickSpawnPoint`` (same file) looks up ``spawn_main`` unless a name is given.
  * The player is placed at the POI transform unchanged, so the mission z of
    ``spawn_main`` is the feet height; this module records it unrounded.

Coordinates: Torque is z-up, Godot is y-up. A mission position (x, y, z) becomes the
Godot position (x, z, -y). ``yaw_degrees`` is the mission rotation about the Torque z
axis in degrees in [0, 360); it is NOT converted to a Godot yaw sign or offset.

Duplicate names are all kept in file order; a POI with no ``PoiURLName`` is kept with
``name: null`` and ``unnamed: true``. Teleport triggers whose target POI is missing are
original bugs and are not touched or reported here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
from typing import Any

from converters.packages.semantic_records import raw_fields
from converters.packages.sli005_world_packages import _Parser

SCHEMA = "ovu.world-poi-data.v1"
LAUNCH_SCHEMA = "ovu.world-launch-map.v1"
POI_CLASS = "ClientEditPoiPoint"
LEVELS_DIR = "ovNow Levels"

# Plain, explicit source-kind table, keyed by path relative to the corpus root.
# Values: real, test, template, copy, stub. Anything not listed is an error, never guessed.
SOURCE_KIND = {
    "onverse/server/data/Ancient_Cultures.builder.mis": "real",
    "onverse/server/data/Ancient_Megaplot.builder.mis": "real",
    "onverse/server/data/Ancient_Moon.builder.mis": "real",
    "onverse/server/data/Apartments_Deluxe.builder.mis": "real",
    "onverse/server/data/Apartments_Free.builder.mis": "real",
    "onverse/server/data/Candy_Coast.builder.mis": "stub",
    "onverse/server/data/Enchanted_Forest.builder.mis": "real",
    "onverse/server/data/Enchanted_Megaplot.builder.mis": "real",
    "onverse/server/data/Enchanted_Megaplots.builder.mis": "stub",
    "onverse/server/data/Godpath.builder.mis": "real",
    "onverse/server/data/Guidehall.builder.mis": "real",
    "onverse/server/data/Hub2012.builder.mis": "real",
    "onverse/server/data/HubDay.builder.mis": "real",
    "onverse/server/data/HubNight.builder.mis": "real",
    "onverse/server/data/Icefall.builder.mis": "real",
    "onverse/server/data/Japan_Housing.builder.mis": "real",
    "onverse/server/data/Learning_Center.builder.mis": "real",
    "onverse/server/data/RolePlay.builder.mis": "real",
    "onverse/server/data/Shark_Tanks.builder.mis": "real",
    "onverse/server/data/Splatball.builder.mis": "real",
    "onverse/server/data/Tangerine_Coast.builder.mis": "real",
    "onverse/server/data/TestArea.builder.mis": "test",
    "onverse/server/data/VI_Estates.builder.mis": "real",
    "onverse/server/data/Volcano_Island.builder.mis": "real",
    "onverse/server/data/new_mission_template.mis": "template",
    "onverse/server/data/temple.builder - Copy.mis": "copy",
    "onverse/server/data/temple.builder.mis": "real",
    "onverse/server/data/test_area.builder.mis": "test",
    "onverse/server/data/test_area_old.builder.mis": "copy",
    "server/data/Learning_Center.builder.mis": "copy",
    "server/data/Splatball.builder.mis": "copy",
}

# The mission format has no default-POI field and the ovNow server hard-codes
# "spawn_main" (pickSpawnPoint). Worlds whose file uses another name are listed here.
DEFAULT_POI = "spawn_main"
DEFAULT_POI_OVERRIDES = {
    "onverse/server/data/RolePlay.builder.mis": "default",
    "server/data/Splatball.builder.mis": "default",
}

# Launch ids known to have no row in ovopen.db location_instances (checked by hand).
NO_DATABASE_ROW = {109: "location_instances has no row with this id"}

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?\Z")


def _floats(text: str | None, count: int) -> list[float] | None:
    parts = (text or "").split()
    if len(parts) != count or not all(_NUM.match(p) for p in parts):
        return None
    return [float(p) for p in parts]


def to_godot(position: list[float]) -> list[float]:
    """Torque (x, y, z) -> Godot (x, z, -y); negative zero is normalised."""
    x, y, z = position
    return [x + 0.0, z + 0.0, -y + 0.0]


def yaw_degrees(rotation: list[float]) -> tuple[float, str]:
    """Yaw about the Torque z axis from an axis-angle ``ax ay az deg`` rotation."""
    ax, ay, az, deg = rotation
    norm = math.sqrt(ax * ax + ay * ay + az * az)
    if deg == 0 or norm == 0:
        return 0.0, "identity"
    ax, ay, az = ax / norm, ay / norm, az / norm
    if abs(ax) < 1e-6 and abs(ay) < 1e-6:
        return (deg * (1 if az > 0 else -1)) % 360.0, "axis_z"
    half = math.radians(deg) / 2
    s = math.sin(half)
    w, x, y, z = math.cos(half), ax * s, ay * s, az * s
    return math.degrees(math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))) % 360.0, "quaternion"


def _walk(obj: dict[str, Any], parent: str):
    here = obj["path"]
    yield obj, parent
    for child in obj["children"]:
        yield from _walk(child, here)


def _category(value: str | None) -> int | str | None:
    if value is None:
        return None
    return int(value) if re.fullmatch(r"[-+]?\d+", value) else value


def extract_pois(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    parser = _Parser(text)
    roots = parser.parse()
    pois: list[dict[str, Any]] = []
    diagnostics = [dict(d) for d in parser.diagnostics]
    for root in roots:
        for obj, parent in _walk(root, ""):
            if obj["class"] != POI_CLASS:
                continue
            fields = raw_fields(obj["assignments"])
            lines = {a["property"].casefold(): a["line"] for a in obj["assignments"]}
            name = fields.get("poiurlname")
            position = _floats(fields.get("position"), 3)
            rotation = _floats(fields.get("rotation"), 4)
            record: dict[str, Any] = {
                "index": len(pois),
                "name": name,
                "unnamed": name is None,
                "line": lines.get("position") or min(lines.values(), default=None),
                "parent_path": parent,
                "position_torque": position,
                "position_godot": to_godot(position) if position else None,
                "rotation_raw": fields.get("rotation"),
                "yaw_degrees": None,
                "yaw_source": None,
                "is_game_poi": None if "isgamepoi" not in fields else fields["isgamepoi"].strip() not in ("0", ""),
                "category": _category(fields.get("category")),
            }
            if rotation:
                record["yaw_degrees"], record["yaw_source"] = yaw_degrees(rotation)
            if "editorname" in fields:
                record["editor_name"] = fields["editorname"]
            if position is None or rotation is None:
                diagnostics.append({"code": "WORLD-poi-bad-transform", "line": record["line"], "name": name})
            pois.append(record)
    return pois, diagnostics


def resolve_poi(pois: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    """First record whose name matches, as ovNow ``SimSet::findPoi``.

    ovNow compares with TorqueScript ``$=`` (case-insensitive); the same is done here.
    """
    wanted = name.casefold()
    for poi in pois:
        if poi["name"] is not None and poi["name"].casefold() == wanted:
            return poi
    return None


def world_name(relative: str) -> str:
    base = relative.rsplit("/", 1)[-1].removesuffix(".mis")
    return base.replace(".builder", "")


# Source kinds that are Onverse worlds players can be sent to. Templates and file
# copies are never worlds of their own.
WORLD_KINDS = ("real", "test", "stub")


def packageable_world_names() -> tuple[str, ...]:
    """World names the package pipeline accepts, from ``SOURCE_KIND`` (UNB-204).

    Only files under ``onverse/server/data`` count, because the other paths are
    older copies of the same worlds. Sorted, so the result is deterministic.
    """
    prefix = "onverse/server/data/"
    return tuple(sorted(
        world_name(path) for path, kind in SOURCE_KIND.items()
        if kind in WORLD_KINDS and path.startswith(prefix) and path.endswith(".builder.mis")
    ))


def build_world(root: Path, relative: str) -> dict[str, Any]:
    if relative not in SOURCE_KIND:
        raise KeyError(f"WORLD-source-kind-missing: {relative} is not in SOURCE_KIND")
    data = (root / relative).read_bytes()
    pois, diagnostics = extract_pois(data.decode("utf-8"))
    default_name = DEFAULT_POI_OVERRIDES.get(relative, DEFAULT_POI)
    default_hit = resolve_poi(pois, default_name)
    spawn_hit = resolve_poi(pois, "spawn_main")
    spawn = None
    if spawn_hit is not None and spawn_hit["position_torque"] is not None:
        spawn = {
            "name": spawn_hit["name"], "index": spawn_hit["index"], "line": spawn_hit["line"],
            "position_torque": spawn_hit["position_torque"],
            "position_godot": spawn_hit["position_godot"],
            "feet_height": spawn_hit["position_torque"][2],
            "rotation_raw": spawn_hit["rotation_raw"],
            "yaw_degrees": spawn_hit["yaw_degrees"],
        }
    names: dict[str, int] = {}
    for poi in pois:
        if poi["name"] is not None and poi["name"] not in names:
            names[poi["name"]] = poi["index"]
    return {
        "schema": SCHEMA,
        "world": world_name(relative),
        "source_file": relative,
        "source_kind": SOURCE_KIND[relative],
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "poi_count": len(pois),
        "unnamed_poi_count": sum(p["unnamed"] for p in pois),
        "distinct_names": len(names),
        "first_index_by_name": names,
        "pois": pois,
        "spawn": spawn,
        "default_poi": {
            "name": default_name,
            "set_by": "DEFAULT_POI_OVERRIDES" if relative in DEFAULT_POI_OVERRIDES else "unset_default",
            "present": default_hit is not None,
            "index": None if default_hit is None else default_hit["index"],
        },
        "diagnostics": diagnostics,
    }


def corpus_files(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*.mis"))


def file_stem(relative: str) -> str:
    prefix = "onverse/server/data/"
    if relative.startswith(prefix):
        stem = relative[len(prefix):]
    else:
        stem = relative.replace("/data/", "-", 1).replace("/", "-")
    return stem.removesuffix(".mis").replace(".builder", "").replace(" ", "_")


_BAT = re.compile(r"-config\s+(?P<config>\S+).*?-port\s+(?P<port>\d+).*?-id\s+(?P<id>\d+)", re.S)


def read_launch_map(root: Path) -> dict[str, Any]:
    """world -> location instance id, from ``ovNow Levels/*.bat`` (``-config X -id N``)."""
    worlds: dict[str, Any] = {}
    for bat in sorted((root / LEVELS_DIR).glob("*.bat")):
        text = bat.read_text(encoding="utf-8", errors="replace")
        match = _BAT.search(text)
        if not match:
            worlds[f"<unparsed:{bat.name}>"] = {"launch_file": bat.name}
            continue
        config = match["config"].removesuffix(".builder")
        instance_id = int(match["id"])
        entry: dict[str, Any] = {"location_instance_id": instance_id, "port": int(match["port"]), "config": match["config"],
                                 "launch_file": f"{LEVELS_DIR}/{bat.name}"}
        if instance_id in NO_DATABASE_ROW:
            entry["note"] = NO_DATABASE_ROW[instance_id]
        worlds[config] = entry
    return {"schema": LAUNCH_SCHEMA, "worlds": worlds}


def write_all(root: Path, out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for relative in corpus_files(root):
        target = out / f"{file_stem(relative)}.world.json"
        target.write_text(json.dumps(build_world(root, relative), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append(target)
    target = out / "launch_map.json"
    target.write_text(json.dumps(read_launch_map(root), indent=1) + "\n", encoding="utf-8")
    return written + [target]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=os.environ.get("ONVERSE_SOURCE_ROOT"), help="ovNow corpus root (default: ONVERSE_SOURCE_ROOT)")
    ap.add_argument("--out", default=str(Path(__file__).with_name("data")), help="output directory")
    args = ap.parse_args(argv)
    if not args.root:
        print("set ONVERSE_SOURCE_ROOT or pass --root", file=sys.stderr)
        return 2
    for path in write_all(Path(args.root), Path(args.out)):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
