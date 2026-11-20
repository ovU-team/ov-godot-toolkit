#!/usr/bin/env python3
"""Dump the terrain page of an original .lm cache as raw 512x512 B,G,R bytes, plus the mission's sun.

Input for tests/native/terrain_relight_compare.cpp. Read-only on the source tree.
Usage: dump_terrain_reference.py MISSION.mis CACHE.lm OUT_PAGE.bgr [OUT_EMPTY.bin]
Prints the compare tool's sun arguments on one line. OUT_EMPTY.bin receives the terrain block's emptySquares
as 65536 bytes (index x + y * 256, 1 = empty); each run-list entry is start | count << 16 (0x6058b0).
"""
import re, sys, zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.lighting.lightmap import decode_lightmap  # noqa: E402
from converters.lighting.terrain_lightmap import terrain_chunk  # noqa: E402


def main(mission: Path, cache: Path, out: Path, empty_out: Path | None = None) -> None:
    text = mission.read_text(errors="replace")
    sun = re.search(r"new ClientEditSun\(.*?\{(.*?)\n   \};", text, re.S).group(1)
    prop = lambda name: re.search(name + r'\s*=\s*"([^"]*)"', sun).group(1)
    square = re.search(r'ClientEditTerrainBlock.*?squareSize\s*=\s*"([^"]*)"', text, re.S).group(1)
    decoded = decode_lightmap(cache.read_bytes())
    expected = ((zlib.crc32(mission.read_bytes()) ^ 0xffffffff) ^ 19) & 0xffffffff
    if decoded.inventory["chunks"][0]["identity_word"] != expected:
        raise SystemExit("cache is not made for this mission (chunk 0 mismatch)")
    page = decoded.artifacts[terrain_chunk(decoded)["pages"][0]["rgb_file"]]
    out.write_bytes(page)
    if empty_out:
        field = re.search(r'ClientEditTerrainBlock.*?emptySquares\s*=\s*"([^"]*)"', text, re.S)
        mask = bytearray(65536)
        for word in (int(v) for v in (field.group(1).split() if field else [])):
            for i in range(word & 0xFFFF, (word & 0xFFFF) + (word >> 16)):
                mask[i] = 1
        empty_out.write_bytes(bytes(mask))
    color = prop("color").split()[:3]
    ambient = prop("ambient").split()[:3]
    print(prop("azimuth"), prop("elevation"), *color, *ambient, square)


if __name__ == "__main__":
    main(*(Path(a) for a in sys.argv[1:5]))