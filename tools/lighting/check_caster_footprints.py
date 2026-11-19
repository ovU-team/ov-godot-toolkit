#!/usr/bin/env python3
"""Check that the casters' sun-shadow prisms cover the lexels where the original cache is darker than the sun-only relight.

Read-only. Usage: check_caster_footprints.py CASTERS.json TER OURS.bgr REF.bgr AZ EL OUT_COVERED.bin [SIGN]

A lexel is covered when the ray from its terrain point towards the sun meets the oriented box of some caster
(object-space bounds, rotation, scale: SceneLighting::TerrainProxy::sgMarkStaticShadow, Windows 0x65ac20, builds
its prism from the same box). The box is the shape's or interior's bound, not the collision mesh, so the prism
over-covers; this is a necessary-condition check, not a reproduction. SIGN (default 1) flips the sense of the
rotation angle; the sense Torque uses is not read from an address here.
Writes OUT_COVERED.bin (512 * 512 bytes, number of covering casters, capped at 255) and prints the report.
"""
import json
import math
import struct
import sys
from collections import Counter

PAGE, LEXEL = 512, 4.0  # lexels per edge; metres per lexel for 8 m squares
ORIGIN = -1024.0


def rotation_matrix(axis_angle, sign):
    x, y, z, degrees = axis_angle
    length = math.sqrt(x * x + y * y + z * z)
    if length == 0 or degrees == 0:
        return [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    x, y, z = x / length, y / length, z / length
    a = math.radians(degrees) * sign
    c, s, t = math.cos(a), math.sin(a), 1 - math.cos(a)
    return [[t * x * x + c, t * x * y - s * z, t * x * z + s * y],
            [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
            [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]


def main(args):
    casters = json.load(open(args[0]))["casters"]
    ter = open(args[1], "rb").read()
    heights = struct.unpack("<65536H", ter[1:1 + 131072])
    ours, ref = open(args[2], "rb").read(), open(args[3], "rb").read()
    azimuth, elevation = math.radians(float(args[4])), math.radians(float(args[5]))
    sign = int(args[7]) if len(args) > 7 else 1
    sun = (math.sin(azimuth) * math.cos(elevation), math.cos(azimuth) * math.cos(elevation), math.sin(elevation))
    ground = lambda x, y: heights[(int((y - ORIGIN) // 8) & 255) * 256 + (int((x - ORIGIN) // 8) & 255)] / 32.0
    lowest = min(heights) / 32.0
    covered = bytearray(PAGE * PAGE)
    hit_by = {}
    for index, c in enumerate(casters):
        px, py, pz = c["position"]
        sx, sy, sz = c["scale"]
        r = rotation_matrix(c["rotation"], sign)
        lo, hi = c["box"][:3], c["box"][3:]
        corners = []
        for i in (0, 1):
            for j in (0, 1):
                for k in (0, 1):
                    o = [(hi if i else lo)[0] * sx, (hi if j else lo)[1] * sy, (hi if k else lo)[2] * sz]
                    corners.append((px + r[0][0] * o[0] + r[0][1] * o[1] + r[0][2] * o[2],
                                    py + r[1][0] * o[0] + r[1][1] * o[1] + r[1][2] * o[2],
                                    pz + r[2][0] * o[0] + r[2][1] * o[1] + r[2][2] * o[2]))
        top = max(p[2] for p in corners)
        reach = min(max(0.0, top - lowest) / math.tan(elevation), 3000.0) if elevation > 0 else 3000.0
        hx, hy = -sun[0] / math.hypot(sun[0], sun[1]), -sun[1] / math.hypot(sun[0], sun[1])
        xs = [p[0] for p in corners] + [p[0] + hx * reach for p in corners]
        ys = [p[1] for p in corners] + [p[1] + hy * reach for p in corners]
        c0, c1 = int((min(xs) - ORIGIN) // LEXEL) - 1, int((max(xs) - ORIGIN) // LEXEL) + 1
        r0, r1 = int((min(ys) - ORIGIN) // LEXEL) - 1, int((max(ys) - ORIGIN) // LEXEL) + 1
        # World -> object space: p_obj = R^T (p - position) / scale; the ray direction likewise.
        rt = [[r[j][i] for j in range(3)] for i in range(3)]
        d = [(rt[i][0] * sun[0] + rt[i][1] * sun[1] + rt[i][2] * sun[2]) / (sx, sy, sz)[i] for i in range(3)]
        for row in range(max(r0, 0), min(r1, PAGE - 1) + 1):
            wy = ORIGIN + (row + 0.5) * LEXEL
            for col in range(max(c0, 0), min(c1, PAGE - 1) + 1):
                wx = ORIGIN + (col + 0.5) * LEXEL
                wz = ground(wx, wy) + 0.05
                q = (wx - px, wy - py, wz - pz)
                o = [(rt[i][0] * q[0] + rt[i][1] * q[1] + rt[i][2] * q[2]) / (sx, sy, sz)[i] for i in range(3)]
                t0, t1 = 0.0, 1.0e9
                for i in range(3):
                    if abs(d[i]) < 1e-12:
                        if o[i] < lo[i] or o[i] > hi[i]:
                            t1 = -1
                            break
                    else:
                        a, b = (lo[i] - o[i]) / d[i], (hi[i] - o[i]) / d[i]
                        if a > b:
                            a, b = b, a
                        t0, t1 = max(t0, a), min(t1, b)
                        if t0 > t1:
                            break
                if t0 <= t1:
                    cell = row * PAGE + col
                    covered[cell] = min(255, covered[cell] + 1)
                    hit_by.setdefault(cell, index)
    open(args[6], "wb").write(covered)
    darker = lit_equal = covered_darker = covered_equal = 0
    uncovered = []
    for cell in range(PAGE * PAGE):
        a, b = ours[cell * 3:cell * 3 + 3], ref[cell * 3:cell * 3 + 3]
        if a == b:
            lit_equal += 1
            covered_equal += covered[cell] > 0
        elif all(a[k] >= b[k] for k in range(3)):
            darker += 1
            if covered[cell]:
                covered_darker += 1
            else:
                uncovered.append(cell)
    print("cache-darker lexels", darker, "covered by a prism", covered_darker, "= %.2f%%" % (100.0 * covered_darker / max(darker, 1)))
    print("equal lexels", lit_equal, "covered by a prism", covered_equal, "= %.2f%%" % (100.0 * covered_equal / max(lit_equal, 1)))
    print("uncovered cache-darker lexels", len(uncovered))
    return hit_by, uncovered


if __name__ == "__main__":
    main(sys.argv[1:])