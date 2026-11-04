#!/usr/bin/env python3
"""Fetch the pinned GPL-3.0 dtslib checkout used by the DTS converters.

The checkout lands in the gitignored third_party/io_scene_dts directory and is
never redistributed with this repository.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PIN = json.loads((Path(__file__).with_name("dependencies.json")).read_text(encoding="utf-8"))["dtslib"]


def _git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def main() -> int:
    dest = ROOT / PIN["checkout"]
    if not (dest / ".git").is_dir():
        dest.parent.mkdir(parents=True, exist_ok=True)
        _git("init", str(dest))
        _git("remote", "add", "origin", PIN["repository"], cwd=dest)
    _git("fetch", "--depth", "1", "origin", PIN["commit"], cwd=dest)
    _git("checkout", "--force", "FETCH_HEAD", cwd=dest)
    head = _git("rev-parse", "HEAD", cwd=dest)
    if head != PIN["commit"]:
        print(f"dtslib checkout is {head}, expected {PIN['commit']}", file=sys.stderr)
        return 1
    if not (dest / PIN["subdirectory"] / "__init__.py").is_file():
        print(f"{PIN['subdirectory']}/__init__.py missing in the checkout", file=sys.stderr)
        return 1
    print(f"dtslib {head} ready in {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
