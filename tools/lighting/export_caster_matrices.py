#!/usr/bin/env python3
"""Turn the shadow-caster list of dump_shadow_casters.py into the text that tests/native/terrain_shadow_squares_compare.cpp reads.

Read-only on the source tree. Usage: export_caster_matrices.py CASTERS.json OUT.txt

One line per TSStatic or StaticShape caster that casts (interiors are not exported: their shadow planes come from
SceneLighting::InteriorProxy, not from a box; a TSStatic with noShadeLightmap is skipped as 0x65b550 skips it): the
object-to-world rows (12 numbers, translation last), the scale (3), the object-space minimum (3) and maximum (3) of the bounds.

The rotation is the one the 2015 client builds from the mission's "rotation" field: ConsoleType MatrixRotation setData
(Windows 0x5ab090) reads "x y z angle", converts the angle to radians with pi / 180 (floats 0x755ad8, 0x755ad0), builds
the quaternion with the raw, unnormalised axis (QuatF from AngAxisF, 0x5b01f0: xyz = axis * sin(angle / 2), w = cos(angle / 2))
and the matrix with QuatF::setMatrix (0x5b0460, m_quatF_set_matF 0x5ad460): m[1][0] = xy - wz, m[0][1] = xy + wz,
m[2][0] = xz + wy, m[0][2] = xz - wy, m[2][1] = yz - wx, m[1][2] = yz + wx, diagonal 1 - (yy + zz) and so on, with
x = 2 * x * x style products. A turn about +z by an angle t therefore appears in the matrix as a turn by -t of a
point (m[1][0] = -sin t): the sense is the opposite of the textbook one.
"""
import json
import math
import struct
import sys


def f32(v):
    return struct.unpack("<f", struct.pack("<f", v))[0]


def quat_matrix_rows(x, y, z, w):
    """QuatF::setMatrix 0x5b0460: three rows of three (the part without translation)."""
    if x * x + y * y + z * z < 9.999999682655225e-20:
        return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    xs, ys, zs = x * 2.0, y * 2.0, z * 2.0
    wx, wy, wz = w * xs, w * ys, w * zs
    xx, xy, xz = x * xs, x * ys, x * zs
    yy, yz, zz = y * ys, y * zs, z * zs
    return [[1.0 - (yy + zz), xy + wz, xz - wy],
            [xy - wz, 1.0 - (xx + zz), yz + wx],
            [xz + wy, yz - wx, 1.0 - (xx + yy)]]


def mission_rotation_rows(axis_angle):
    """ConsoleType MatrixRotation setData 0x5ab090 and AngAxisF::setMatrix 0x5b07f0."""
    ax, ay, az, degrees = (f32(v) for v in axis_angle)
    angle = f32(degrees * 3.1415927410125732 / 180.0)
    half = f32(angle * 0.5)
    s = f32(math.sin(half))
    return quat_matrix_rows(f32(ax * s), f32(ay * s), f32(az * s), f32(math.cos(half)))


def caster_row(c):
    r = mission_rotation_rows(c["rotation"])
    return [r[0][0], r[0][1], r[0][2], c["position"][0], r[1][0], r[1][1], r[1][2], c["position"][1],
            r[2][0], r[2][1], r[2][2], c["position"][2]] + list(c["scale"]) + list(c["box"])


def static_casters(path):
    with open(path) as f:
        casters = json.load(f)["casters"]
    return [c for c in casters
            if c["kind"] in ("TSStatic", "ClientEditTSStatic", "StaticShape") and not c.get("noShadeLightmap")]


def main(casters_json, out):
    lines = [" ".join("%.9g" % v for v in caster_row(c)) for c in static_casters(casters_json)]
    open(out, "w").write("\n".join(lines) + "\n")
    print("exported", len(lines), "static casters")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
