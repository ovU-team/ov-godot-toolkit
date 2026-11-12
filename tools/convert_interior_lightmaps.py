#!/usr/bin/env python3
"""Preserve authenticated original interior pages/UV2 in a standalone IR."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from converters.lighting.interior_lightmaps import convert


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lightmap", type=Path, required=True)
    parser.add_argument("--mission", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--dif-reference", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expect-lightmap-sha256", required=True)
    parser.add_argument("--expect-mission-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        result = convert(args.lightmap, args.mission, args.source_root, args.dif_reference, args.output,
                         args.expect_lightmap_sha256, args.expect_mission_sha256)
    except (OSError, ValueError) as exc:
        print(f"conversion failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "ordered_crc_matches": len(result["ordered_associations"]),
                      "instances": len(result["instances"]), "mesh_key": result["mesh_key"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
