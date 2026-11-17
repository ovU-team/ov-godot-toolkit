#!/usr/bin/env python3
"""Coarse 512x512 mask of lexels that placed objects or static lights can affect (for the report breakdown only).

Value 1: within CASTER_RADIUS metres of a placed shadow-casting object; 2: within LIGHT_RADIUS of an sgLightObject.
The radii are reporting heuristics, not the original's bounds; the relight itself never reads this mask.
Usage: dump_object_mask.py MISSION.mis SQUARE_SIZE OUT.bin
"""
import re, sys
from pathlib import Path

CASTERS = ("ClientEditTSStatic", "ClientEditInteractiveObject", "ClientEditInteriorInstance", "ClientEditShapeReplicator", "ClientEditFoliageReplicator")
CASTER_RADIUS, LIGHT_RADIUS = 24.0, 128.0


def main(mission: Path, square: float, out: Path) -> None:
    text = mission.read_text(errors="replace")
    mask = bytearray(512 * 512)
    texel = square / 2.0
    corner = -128.0 * square
    for match in re.finditer(r"new (\w+)\(\w*\)\s*\{(.*?)\n   \};", text, re.S):
        kind, body = match.groups()
        value = 1 if kind in CASTERS else 2 if kind == "sgLightObject" else 0
        position = re.search(r'position\s*=\s*"([-\d.e+ ]+)"', body)
        if not value or not position:
            continue
        x, y = (float(v) for v in position.group(1).split()[:2])
        radius = CASTER_RADIUS if value == 1 else LIGHT_RADIUS
        c0, c1 = int((x - radius - corner) // texel), int((x + radius - corner) // texel)
        r0, r1 = int((y - radius - corner) // texel), int((y + radius - corner) // texel)
        for r in range(max(r0, 0), min(r1, 511) + 1):
            for c in range(max(c0, 0), min(c1, 511) + 1):
                cx, cy = corner + (c + 0.5) * texel, corner + (r + 0.5) * texel
                if (cx - x) ** 2 + (cy - y) ** 2 <= radius ** 2 and mask[r * 512 + c] < value:
                    mask[r * 512 + c] = value
    out.write_bytes(bytes(mask))


if __name__ == "__main__":
    main(Path(sys.argv[1]), float(sys.argv[2]), Path(sys.argv[3]))
