import hashlib
import tempfile
import unittest
from pathlib import Path

from converters.ui.convert_loading_tips import convert_tips


class LoadingTipConversionTests(unittest.TestCase):
    def test_text_conversion_keeps_exact_source_identity_and_inactive_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "global").mkdir()
            data = b'<font:Arial:18><color:ffff00ff>Original\r\n<a:https://example.invalid/>[text]</a>'
            _ = (root / "global/tip.txt").write_bytes(data)
            tip = convert_tips(root)["tips"][0]
            self.assertEqual(tip["sha256"], hashlib.sha256(data).hexdigest())
            self.assertEqual(tip["byte_end"], len(data))
            self.assertEqual(tip["text"].encode(), data)
            self.assertEqual(tip["links"], ["https://example.invalid/"])
            self.assertEqual(tip["diagnostics"], [])
            self.assertIn("[font_size=18]", tip["bbcode"])
            self.assertIn("[color=#ffff00ff]", tip["bbcode"])
            self.assertIn("[lb]text[rb]", tip["bbcode"])
            self.assertNotIn("[url", tip["bbcode"])

    def test_bitmap_ad_is_inventoried_but_not_silently_rendered_as_blank_tip(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "32").mkdir()
            _ = (root / "32/ad.txt").write_text("<bitmap:missing.png>")
            tip = convert_tips(root)["tips"][0]
            self.assertEqual(tip["group"], "32")
            self.assertTrue(tip["diagnostics"])
            self.assertEqual(tip["bbcode"], "")


if __name__ == "__main__":
    _ = unittest.main()
