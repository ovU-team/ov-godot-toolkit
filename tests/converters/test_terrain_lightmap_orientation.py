"""Terrain lightmap orientation is the original's texture-coordinate rule, not a fitted flip."""
import unittest

from converters.lighting import terrain_lightmap as tl


class OrientationIsTheOriginalRule(unittest.TestCase):
    """Protects: the page maps source x to the column and source y to the row with no flip and no extra offset, two texels per
    square, so a change of axis order, a flip or a scale error shows here.
    Truth: the original's texgen planes (0x610528-0x6105ac): u = x / (256 * squareSize), v = y / (256 * squareSize), measured
    from the block corner (-128 * squareSize), page 512 texels wide = 2 per square (hand derivation below).
    """

    def test_u_follows_x_and_v_follows_y_without_flip(self):
        # squareSize 8: block corner -1024, extent 2048 m. 32 squares along x = 256 m -> u = 256 / 2048 = 0.125 = texel 64 of 512.
        u, v = tl.source_to_page_uv(-1024 + 256, -1024, 8)
        self.assertEqual((u, v), (0.125, 0.0))
        self.assertEqual(u * tl.PAGE_SIZE, 2 * 32)
        # 32 squares along y moves v, not u.
        self.assertEqual(tl.source_to_page_uv(-1024, -1024 + 256, 8), (0.0, 0.125))

    def test_scale_is_one_over_256_squares(self):
        # squareSize 6: extent 1536; 3 squares = 18 m -> u = 18 / 1536.
        u, _ = tl.source_to_page_uv(-768 + 18, -768, 6)
        self.assertAlmostEqual(u, 18 / 1536)

    def test_the_record_cites_the_addresses_not_an_empirical_choice(self):
        # Truth: the original addresses named in the rule above; the record must carry them and no "best of" fit.
        self.assertIn("0x610528", tl.__doc__)
        self.assertNotIn("best of 8", tl.__doc__)
        self.assertNotIn("empirical", tl.__doc__)


if __name__ == "__main__":
    unittest.main()
