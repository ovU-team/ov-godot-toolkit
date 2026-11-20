"""Residual classification of a terrain page against the original: sign, size and group count."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/lighting"))
import classify_residual  # noqa: E402

SIDE = 512


def page(lit):
    """A page whose every lexel has the 5-bit value 20 in all channels, with the given (row, col) -> (b, g, r) overrides."""
    data = bytearray([20]) * (SIDE * SIDE * 3)
    for (row, col), bgr in lit.items():
        data[(row * SIDE + col) * 3:(row * SIDE + col) * 3 + 3] = bytes(bgr)
    return bytes(data)


class TestClassifyResidual(unittest.TestCase):
    def test_sign_size_and_groups(self):
        """Protects: the buckets of the residual report that the step-6 findings quote (a missing shadow = ours brighter by
        9 steps or more; a streak = an 8-connected group of 30 lexels or more).
        Truth: hand count on a page of all 20s against an original that differs at: a 1 x 30 strip (row 10) darker by
        3 per channel = 9 steps, one lexel (row 100) the same 9 steps, one lexel (row 150) darker by 3 steps on one
        channel, one (row 200) darker by 1 step, and one (row 300) brighter by 1 step. Ours is therefore brighter by 9+
        at 31 lexels in 2 groups (one of 30), brighter by 1..3 at 2 lexels and darker at 1."""
        ref = {(10, c): (17, 17, 17) for c in range(30)}  # ours 20 each: brighter by 9 per lexel
        ref[(100, 5)] = (17, 17, 17)  # a second, single-lexel group of 9 steps
        ref[(150, 5)] = (17, 20, 20)  # 3 steps
        ref[(200, 5)] = (19, 20, 20)  # 1 step
        ref[(300, 5)] = (21, 20, 20)  # ours darker by 1
        got = classify_residual.classify(page({}), page(ref))
        self.assertEqual(got, {"brighter_9_up": 31, "brighter_4_to_8": 0, "brighter_1_to_3": 2, "darker": 1,
                               "groups_9_up": 2, "groups_9_up_of_30_or_more": 1})

    def test_rejects_wrong_size(self):
        """Protects: refusing a page that is not the 512 x 512 terrain page, so a wrong dump is not summarised.
        Truth: hand-derived size 512 * 512 * 3 = 786432 bytes (the page size dump_terrain_reference.py writes)."""
        with self.assertRaises(ValueError):
            classify_residual.classify(bytes(10), bytes(10))


if __name__ == "__main__":
    unittest.main()
