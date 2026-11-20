#!/usr/bin/env python3
"""Describe how our terrain page differs from an original .lm page: sign, size and shape of the differences.

Usage: classify_residual.py OURS.bgr REF.bgr
Both inputs are 512 x 512 lexels of B, G, R bytes (5-bit light values, as dump_terrain_reference.py writes them).
The difference of a lexel is the sum over its three channels of (ours - original), in 5-bit steps.
Prints one line: lexels where ours is brighter by >= 9 steps (a whole shadow missing), by 4..8, by 1..3, where ours
is darker, and the 8-connected groups of the >= 9 kind: how many, and how many hold at least 30 lexels (a streak).
Read-only on its inputs. Time O(L) for L = 262144 lexels, memory O(L).
"""
import sys

SIDE = 512


def classify(ours: bytes, ref: bytes) -> dict:
    """Return the counts described in the module text. Raises ValueError for a page that is not 512 * 512 * 3 bytes."""
    if len(ours) != SIDE * SIDE * 3 or len(ref) != SIDE * SIDE * 3:
        raise ValueError("a page is 512 * 512 * 3 bytes")
    counts = {"brighter_9_up": 0, "brighter_4_to_8": 0, "brighter_1_to_3": 0, "darker": 0}
    big = bytearray(SIDE * SIDE)
    for i in range(SIDE * SIDE):
        d = sum(ours[i * 3 + c] - ref[i * 3 + c] for c in range(3))
        if d >= 9:
            counts["brighter_9_up"] += 1
            big[i] = 1
        elif d >= 4:
            counts["brighter_4_to_8"] += 1
        elif d > 0:
            counts["brighter_1_to_3"] += 1
        elif d < 0:
            counts["darker"] += 1
    sizes = []
    for start in range(SIDE * SIDE):
        if not big[start]:
            continue
        big[start] = 0
        stack, size = [start], 0
        while stack:
            p = stack.pop()
            size += 1
            y, x = divmod(p, SIDE)
            for yy in range(max(0, y - 1), min(SIDE, y + 2)):
                for xx in range(max(0, x - 1), min(SIDE, x + 2)):
                    q = yy * SIDE + xx
                    if big[q]:
                        big[q] = 0
                        stack.append(q)
        sizes.append(size)
    counts["groups_9_up"] = len(sizes)
    counts["groups_9_up_of_30_or_more"] = sum(1 for s in sizes if s >= 30)
    return counts


if __name__ == "__main__":
    with open(sys.argv[1], "rb") as a, open(sys.argv[2], "rb") as b:
        print(classify(a.read(), b.read()))
