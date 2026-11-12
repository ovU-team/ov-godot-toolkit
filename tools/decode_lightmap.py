#!/usr/bin/env python3
"""Decode recovered .lm to a new outside-repository diagnostic directory."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import shutil
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from converters.lighting.lightmap import LightmapError, decode_lightmap, sha256


def decode_to_directory(source: Path, output: Path, expected_sha256: str | None = None) -> dict:
    """Decode before publishing; refuse existing/repository/source-overlapping output.

    On write failure only the newly created output directory is removed.
    """
    source = source.resolve(strict=True)
    requested_output = output.absolute()
    if requested_output.is_symlink():
        raise LightmapError("output is a symbolic link")
    output = output.resolve()
    if output.exists():
        raise LightmapError("output already exists; refusing overwrite")
    if source == output or output in source.parents or source in output.parents:
        raise LightmapError("output overlaps source")
    if any((parent / ".git").exists() for parent in (output, *output.parents)):
        raise LightmapError("diagnostic output must be outside a Git repository")
    data = source.read_bytes()
    if expected_sha256 is not None and sha256(data) != expected_sha256:
        raise LightmapError("source SHA-256 does not match expected identity")
    result = decode_lightmap(data, str(source))
    if source.read_bytes() != data:
        raise LightmapError("source changed while decoding")
    output.mkdir(parents=False, exist_ok=False)
    try:
        for name, payload in result.artifacts.items():
            destination = output / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
        inventory = dict(result.inventory)
        inventory["artifacts"] = [{"path": name, "bytes": len(payload), "sha256": sha256(payload)}
                                  for name, payload in sorted(result.artifacts.items())]
        (output / "inventory.json").write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n")
    except BaseException:
        shutil.rmtree(output)
        raise
    return inventory


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--expect-sha256")
    args = parser.parse_args(argv)
    start = time.perf_counter()
    try:
        inventory = decode_to_directory(args.source, args.output, args.expect_sha256)
    except (LightmapError, OSError) as exc:
        print(f"decode failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"ok": True, "chunks": inventory["decoded_chunk_count"],
                      "pages": inventory["page_count"], "consumed_bytes": inventory["consumed_bytes"],
                      "inventory": str(args.output.resolve() / "inventory.json"),
                      "decode_and_write_seconds": time.perf_counter() - start}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
