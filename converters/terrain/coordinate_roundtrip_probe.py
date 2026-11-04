#!/usr/bin/env python3
"""Compare source POIs and candidate terrain origins without mutating output."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import struct
from pathlib import Path

def _source_root(path: str | Path) -> Path:
    selected = Path(path).expanduser().resolve()
    source = selected / "onverse" if (selected / "onverse").is_dir() else selected
    if not (source / "server/data/Hub2012.builder.mis").is_file():
        raise FileNotFoundError(f"selected source corpus does not contain Onverse missions: {source}")
    return source
POI_RE = re.compile(
    r"new\s+ClientEditPoiPoint\s*\(\s*\)\s*\{(?P<body>.*?)\n\s*\};",
    re.S,
)
FIELD_RE = re.compile(r"\b(position|PoiURLName)\s*=\s*\"([^\"]*)\"\s*;")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pois(path: Path) -> list[dict]:
    rows = []
    lines = path.read_text(encoding="utf-8").splitlines()
    offsets = []
    cursor = 0
    for line_number, line in enumerate(lines, 1):
        offsets.append(cursor)
        cursor += len(line) + 1
    text = path.read_text(encoding="utf-8")
    for match in POI_RE.finditer(text):
        fields = dict(FIELD_RE.findall(match.group("body")))
        name = fields.get("PoiURLName", "")
        raw = fields.get("position", "").split()
        if not name or len(raw) != 3:
            continue
        line = text.count("\n", 0, match.start()) + 1
        rows.append({"name": name, "source_span": [line, line + match.group("body").count("\n") + 1], "position": [float(v) for v in raw]})
    return rows


def terrain_samples(path: Path) -> dict:
    data = path.read_bytes()
    if not data or data[0] != 5:
        raise ValueError(f"unsupported TER: {path}")
    samples = struct.unpack_from("<65536H", data, 1)
    offset = 1 + 65536 * 2 + 65536
    names = []
    for _ in range(8):
        length = data[offset]
        offset += 1
        names.append(data[offset : offset + length].decode("utf-8"))
        offset += length
    alpha = data[offset : offset + 8 * 65536]
    return {"sha256": sha(path), "samples": samples, "materials": names, "alpha": alpha}


def candidate(row: dict, terrain: dict, origin: tuple[float, float]) -> dict:
    x, y, elevation = row["position"]
    ix = math.floor((x - origin[0]) / 8.0)
    iy = math.floor((y - origin[1]) / 8.0)
    result = {"origin_source_xy": list(origin), "cell": [ix, iy], "in_source_footprint": 0 <= ix < 256 and 0 <= iy < 256}
    if not result["in_source_footprint"]:
        result["terrain_height"] = None
        result["residual"] = None
        result["alpha_weights"] = None
        return result
    index = iy * 256 + ix
    result["terrain_height"] = terrain["samples"][index] / 32.0
    result["residual"] = elevation - result["terrain_height"]
    result["alpha_weights"] = [terrain["alpha"][layer * 65536 + index] for layer in range(8)]
    return result


def run(source_root: str | Path) -> dict:
    source = _source_root(source_root)
    terrain_root = source / "data/live_assets/engine/terrain"
    world_files = {
        "Hub2012": source / "server/data/Hub2012.builder.mis",
        "Volcano_Island": source / "server/data/Volcano_Island.builder.mis",
    }
    output = {"schema": "onverse.coordinate-roundtrip.v1", "source_root": str(source), "worlds": {}}
    for world, mis in world_files.items():
        rows = pois(mis)
        ter_name = "tempNewBuilder_ter_10017.ter" if world == "Hub2012" else "tempNewBuilder_ter_10020.ter"
        terrain = terrain_samples(terrain_root / ter_name)
        output["worlds"][world] = {
            "source": {"path": mis.relative_to(source).as_posix(), "sha256": sha(mis)},
            "poi_count": len(rows),
            "terrain": {"path": (terrain_root / ter_name).relative_to(source).as_posix(), "sha256": terrain["sha256"], "materials": terrain["materials"]},
            "pois": [{"name": row["name"], "source_span": row["source_span"], "source_position": row["position"], "candidates": [candidate(row, terrain, (0.0, 0.0)), candidate(row, terrain, (-1024.0, -1024.0))]} for row in rows],
        }
    return output


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pretty", action="store_true")
    parser.add_argument("--source-root", type=Path, default=os.environ.get("ONVERSE_SOURCE_ROOT"),
                        help="explicit archive root (or set ONVERSE_SOURCE_ROOT)")
    args = parser.parse_args()
    if args.source_root is None:
        parser.error("--source-root or ONVERSE_SOURCE_ROOT is required")
    print(json.dumps(run(args.source_root), sort_keys=True, indent=2 if args.pretty else None))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
