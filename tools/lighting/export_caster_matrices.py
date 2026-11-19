#!/usr/bin/env python3
"""Turn the shadow-caster list of dump_shadow_casters.py into the text that tests/native/terrain_shadow_squares_compare.cpp reads.

Read-only on the source tree. Usage: export_caster_matrices.py CASTERS.json OUT.txt [SENSE]

One line per TSStatic or StaticShape caster (interiors are not exported: their shadow planes come from
SceneLighting::InteriorProxy, not from a box): the object-to-world rows (12 numbers, translation last), the scale (3),
the object-space minimum (3) and maximum (3) of the bounds.

SENSE (default -1) is the sign applied to the mission rotation's angle. 1 is the ordinary right-handed rotation about the
axis; -1 is the sense implied by a Torque QuatF::setMatrix (Windows 0x5b0460) which is *not yet read from the 2015
executable here*: -1 is a provisional choice, taken because it covers more of the cache's darker lexels (see
check_caster_footprints.py), and must be replaced by the decompiled sense (0x5ab090 TypeMatrixRotation::setData,
0x5b0460, 0x417d10 on the network path).
"""
import json
import math
import sys


def rotation_rows(axis_angle, sense):
    x, y, z, degrees = axis_angle
    length = math.sqrt(x * x + y * y + z * z)
    if length == 0 or degrees == 0:
        return [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    x, y, z = x / length, y / length, z / length
    a = math.radians(degrees) * sense
    c, s, t = math.cos(a), math.sin(a), 1 - math.cos(a)
    return [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]


def main(casters_json, out, sense):
    casters = json.load(open(casters_json))["casters"]
    lines = []
    for c in casters:
        if c["kind"] not in ("TSStatic", "ClientEditTSStatic", "StaticShape"):
            continue
        r = rotation_rows(c["rotation"], sense)
        row = [r[0][0], r[0][1], r[0][2], c["position"][0], r[1][0], r[1][1], r[1][2], c["position"][1],
               r[2][0], r[2][1], r[2][2], c["position"][2]] + list(c["scale"]) + list(c["box"])
        lines.append(" ".join("%.9g" % v for v in row))
    open(out, "w").write("\n".join(lines) + "\n")
    print("exported", len(lines), "static casters, sense", sense)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else -1)
