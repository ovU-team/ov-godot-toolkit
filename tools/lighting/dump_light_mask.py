#!/usr/bin/env python3
"""List a mission's point lights with the fields the lighting pass reads, and write a mask of the lexels they can reach.

Read-only on the source tree. Usage: dump_light_mask.py MISSION.mis DATABLOCKS.cs TER SQUARE OUT_MASK.bin

Lights are the mission objects of class sgLightObject and ClientEditLightObject (both carry a "dataBlock" naming an sgLightObjectData; the
datablocks come from server/datablocks/light_objects.cs). The mask is 512 * 512 bytes in page order (row = y lexel, column = x lexel):
bit 0 is set where the terrain point of the lexel lies within Radius of a light whose datablock has StaticLight = 1 and SpotLight = 0, bit 1
where it lies within Radius of any other light. The distance is the straight line from the light to the point on the terrain at the lexel's
centre. This is a reporting bound, not the lighting model: the models' falloff and the shadow ray decide what a lexel really receives.
Prints the count of lights and the values of AdvancedLightingModel, StaticLight, SpotLight and castsShadows among them.
"""
import math
import re
import struct
import sys
from collections import Counter
from pathlib import Path

LIGHT_KINDS = ("sgLightObject", "ClientEditLightObject")


def datablocks(path):
    out = {}
    for m in re.finditer(r"datablock sgLightObjectData\((\w+)\)\s*\{(.*?)\n\};", Path(path).read_text(errors="replace"), re.S):
        out[m.group(1)] = dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', m.group(2)))
    return out


def main(mission, blocks, ter, square, out):
    text = Path(mission).read_text(errors="replace")
    heights = struct.unpack("<65536H", Path(ter).read_bytes()[1:1 + 131072])
    db = datablocks(blocks)
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"new (\w+)\(", text)]
    lights = []
    for i, (start, kind) in enumerate(starts):
        if kind not in LIGHT_KINDS:
            continue
        span = text[start:starts[i + 1][0] if i + 1 < len(starts) else len(text)]
        position = re.search(r'position\s*=\s*"([^"]*)"', span)
        block = re.search(r'dataBlock\s*=\s*"([^"]*)"', span)
        if not position or not block or block.group(1) not in db:
            continue
        lights.append(([float(v) for v in position.group(1).split()[:3]], db[block.group(1)]))
    survey = {key: Counter(d.get(key) for _, d in lights) for key in ("AdvancedLightingModel", "StaticLight", "SpotLight", "castsShadows", "LightOn", "UseNormals")}
    print("lights", len(lights), {k: dict(v) for k, v in survey.items()})
    print("radius", sorted({float(d.get("Radius", 0)) for _, d in lights}))
    texel = square / 2.0
    corner = -128.0 * square
    mask = bytearray(512 * 512)
    for (x, y, z), d in lights:
        radius = float(d.get("Radius", 0))
        bit = 1 if d.get("StaticLight") == "1" and d.get("SpotLight") != "1" else 2
        c0, c1 = int((x - radius - corner) // texel), int((x + radius - corner) // texel)
        r0, r1 = int((y - radius - corner) // texel), int((y + radius - corner) // texel)
        for r in range(max(r0, 0), min(r1, 511) + 1):
            wy = corner + (r + 0.5) * texel
            for c in range(max(c0, 0), min(c1, 511) + 1):
                wx = corner + (c + 0.5) * texel
                gz = heights[(int((wy - corner) // square) & 255) * 256 + (int((wx - corner) // square) & 255)] / 32.0
                if (wx - x) ** 2 + (wy - y) ** 2 + (gz - z) ** 2 <= radius ** 2:
                    mask[r * 512 + c] |= bit
    Path(out).write_bytes(bytes(mask))
    print("lexels within reach: static %d, other %d" % (sum(1 for v in mask if v & 1), sum(1 for v in mask if v & 2)))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4]), sys.argv[5])
