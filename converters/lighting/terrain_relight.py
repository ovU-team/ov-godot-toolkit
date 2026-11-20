"""The original's terrain relight for a world that has no matching lighting cache (UNB-057).

In the original a terrain block always owns a lightmap page. A world join loads the saved lighting and, when chunk 0 does not equal
~crc32(mission bytes) ^ 19, relights the world live and saves the result (lightScene with no mode: 0x46d4cb, 0x654550, 0x65b550,
0x657c80). The converter does that work at conversion time, with the relight ported in runtime/core (terrain_relight.cpp, the sun
pass 0x657c80, with the object shadows of 0x65b550 and the static point lights of 0x648ea0), so a world without a matching
cache still ships a page made by the original's rules.

Inputs come from the mission and the source tree only: the mission's ClientEditSun (azimuth, elevation, colour, ambient), the terrain
block's squareSize and emptySquares, the .ter heights, and the scene the object-shadow pass reads (tools/lighting/dump_shadow_casters.py
and export_shadow_scene.py, which need dtslib). When any input is missing the relight does not run and RelightUnavailable names it;
nothing stands in for the page.

The relight itself runs in a small native program built from tests/native/terrain_object_shadow_compare.cpp (given reference "none").
Set OV_TERRAIN_RELIGHT_BIN to a prebuilt one, otherwise it is compiled once with the system C++ compiler into a folder keyed by the
hash of its sources.

Cost: O(P * 4^g) for P = 512 * 512 lexels and generate level g in the sun pass, plus the object-shadow tree and point-light work
documented in runtime/core/include/native_core/terrain_relight.hpp; memory O(P) for the 786,432-byte page plus the scene text.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE_BYTES = 512 * 512 * 3
HEIGHT_WORDS = 256 * 256
# $pref::sceneLighting::terrainGenerateLevel as the shipped 2015 client sets it: client/defaultPrefs.cs line 27 assigns 1 (read at
# 0x657c80, where an unset pref would be 0, and no other script in the client folder touches it). terrainAllowLexelSplits is set
# nowhere, so it keeps its default 0, which the relight program uses.
GENERATE_LEVEL = 1
DRIVER_SOURCES = ("tests/native/terrain_object_shadow_compare.cpp",)


class RelightUnavailable(RuntimeError):
    """The relight could not run for want of a named input; the message says which."""


@dataclass
class RelightResult:
    """The relit page and what it was made from. `page` is 512 * 512 * 3 bytes in the cache's B, G, R order."""
    page: bytes
    seconds: float
    generate_level: int
    inputs: dict


def _field(span: str, name: str) -> str | None:
    found = re.search(r"\b" + name + r'\s*=\s*"([^"]*)"', span)
    return found.group(1) if found else None


def read_mission_inputs(text: str) -> dict:
    """The sun, square size, terrain file and empty squares a relight needs; raises RelightUnavailable for a missing one."""
    sun = re.search(r"new ClientEditSun\(.*?\{(.*?)\n\s*\};", text, re.S)
    if sun is None:
        raise RelightUnavailable("the mission has no ClientEditSun")
    block = re.search(r"new ClientEditTerrainBlock\(.*?\{(.*?)\n\s*\};", text, re.S)
    if block is None:
        raise RelightUnavailable("the mission has no ClientEditTerrainBlock")
    values = {}
    for name in ("azimuth", "elevation", "color", "ambient"):
        raw = _field(sun.group(1), name)
        if raw is None:
            raise RelightUnavailable(f"the mission's ClientEditSun has no {name}")
        values[name] = [float(v) for v in raw.split()]
    if len(values["azimuth"]) != 1 or len(values["elevation"]) != 1 or len(values["color"]) < 3 or len(values["ambient"]) < 3:
        raise RelightUnavailable("the mission's ClientEditSun fields are not numbers of the expected count")
    square = _field(block.group(1), "squareSize")
    terrain_file = _field(block.group(1), "terrainFile")
    if square is None or terrain_file is None:
        raise RelightUnavailable("the mission's terrain block has no squareSize or terrainFile")
    empty = bytearray(HEIGHT_WORDS)
    for word in (int(v) for v in (_field(block.group(1), "emptySquares") or "").split()):  # run list, start | count << 16 (0x6058b0)
        for index in range(word & 0xFFFF, min((word & 0xFFFF) + (word >> 16), HEIGHT_WORDS)):
            empty[index] = 1
    return {"azimuth": values["azimuth"][0], "elevation": values["elevation"][0], "color": values["color"][:3],
            "ambient": values["ambient"][:3], "square_size": float(square), "terrain_file": terrain_file, "empty": bytes(empty)}


def driver_binary(cache_root: Path | None = None) -> Path:
    """The relight program: OV_TERRAIN_RELIGHT_BIN, or one compiled from the repository sources and kept by source hash."""
    override = os.environ.get("OV_TERRAIN_RELIGHT_BIN")
    if override:
        if not Path(override).is_file():
            raise RelightUnavailable("OV_TERRAIN_RELIGHT_BIN does not name a file")
        return Path(override)
    sources = sorted((ROOT / "runtime/core").rglob("*.cpp")) + [ROOT / s for s in DRIVER_SOURCES]
    digest = hashlib.sha256()
    for path in sources + sorted((ROOT / "runtime/core/include").rglob("*.hpp")) + sorted((ROOT / "tests/native").glob("*.hpp")):
        digest.update(path.name.encode() + path.read_bytes())
    folder = (cache_root or Path(tempfile.gettempdir()) / "ov-terrain-relight") / digest.hexdigest()[:16]
    binary = folder / "terrain_relight"
    if binary.is_file():
        return binary
    folder.mkdir(parents=True, exist_ok=True)
    command = ["c++", "-std=c++20", "-O2", f"-I{ROOT / 'runtime/core/include'}", *map(str, sources), "-o", str(binary)]
    try:
        subprocess.run(["nice", "-n", "10", *command], check=True, capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.SubprocessError) as error:
        raise RelightUnavailable(f"the relight program could not be built: {str(getattr(error, 'stderr', error))[-300:]}") from error
    return binary


def _run_tool(script: str, *args: str) -> None:
    done = subprocess.run([sys.executable, str(ROOT / "tools/lighting" / script), *args], capture_output=True, text=True, timeout=1800)
    if done.returncode:
        tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no output"]
        raise RelightUnavailable(f"{script} failed: {tail[0][:300]}")


def relight_page(mission: Path, archive: Path, level: int = GENERATE_LEVEL, binary: Path | None = None) -> RelightResult:
    """Relight the mission's terrain as the original does when its saved lighting is stale; returns the page bytes (B, G, R).

    `archive` is the folder the mission's "~/" stands for. Raises RelightUnavailable naming the missing input; never returns
    a stand-in page.
    """
    started = time.perf_counter()
    inputs = read_mission_inputs(mission.read_text(errors="replace"))
    ter = archive / inputs["terrain_file"].removeprefix("~/")
    try:
        heights = ter.read_bytes()
    except OSError as error:
        raise RelightUnavailable(f"the terrain file {inputs['terrain_file']} is not in the source tree") from error
    if len(heights) < 1 + 2 * HEIGHT_WORDS:
        raise RelightUnavailable(f"the terrain file {inputs['terrain_file']} is shorter than 256 x 256 height words")
    program = binary or driver_binary()
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        _run_tool("dump_shadow_casters.py", str(mission), str(archive), str(work / "casters.json"))
        _run_tool("export_shadow_scene.py", str(work / "casters.json"), str(archive), str(work / "scene.txt"), str(mission))
        import json
        casters = json.loads((work / "casters.json").read_text())
        unresolved = casters.get("unresolved", [])  # {kind, reason, position}: objects whose shadow the relight could not include
        (work / "empty.bin").write_bytes(inputs["empty"])
        command = [str(program), str(ter), str(work / "scene.txt"), "none", repr(inputs["azimuth"]), repr(inputs["elevation"]),
                   *map(repr, inputs["color"]), *map(repr, inputs["ambient"]), repr(inputs["square_size"])]
        env = dict(os.environ, OV_LEVEL=str(level), OV_EMPTY=str(work / "empty.bin"), OV_PAGE_OUT=str(work / "page.bgr"))
        done = subprocess.run(command, capture_output=True, text=True, env=env, timeout=3600)
        if done.returncode or not (work / "page.bgr").is_file():
            raise RelightUnavailable(f"the relight program failed: {(done.stderr or done.stdout).strip()[-300:]}")
        page = (work / "page.bgr").read_bytes()
    if len(page) != PAGE_BYTES:
        raise RelightUnavailable("the relight program wrote a page of the wrong size")
    return RelightResult(page, time.perf_counter() - started, level,
                         {"azimuth": inputs["azimuth"], "elevation": inputs["elevation"], "color": inputs["color"], "ambient": inputs["ambient"],
                          "square_size": inputs["square_size"], "terrain_file": inputs["terrain_file"],
                          "empty_squares": sum(inputs["empty"]), "program": program.name,
                          "casters": len(casters.get("casters", [])), "unresolved_casters": len(unresolved), "unresolved": unresolved})