"""TER v5 files whose script text has no readable length fields still decode (UNB-204).

Protects: `decode_legacy_ter_heightmap` keeps heights, base map, materials and alpha planes for a terrain whose tail does
not follow the texture/height script length layout (Ancient_Moon, Candy_Coast, Guidehall), treating everything after the
alpha planes as opaque suffix with `script_fields == "unparsed"`, while a file with the usual layout stays "parsed".
Truth: byte layout of tempNewBuilder_ter_10017.ter (usual: texture-script length 0, height-script length 0, then the tail) and
tempNewBuilder_ter_10022.ter (after the alpha planes: 00 00 00 00 00 20 03 00 00 "starter.fps/..."); the fixtures below
rebuild those tails around known heights.
"""
import struct
import tempfile
import unittest
from pathlib import Path

from converters.packages.sli005_world_packages import decode_legacy_ter_heightmap

COUNT = 256 * 256


def ter(tail: bytes) -> bytes:
    heights = struct.pack("<H", 0x4321) * COUNT
    materials = b"".join(bytes([len(name)]) + name for name in (b"a.jpg", b"b.jpg", b"c.jpg", b"d.jpg", b"e.jpg", b"f.jpg", b"g.jpg", b"h.jpg"))
    return bytes([5]) + heights + bytes(COUNT) + materials + bytes(8 * COUNT) + tail


def decode(tail: bytes):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "t.ter"
        path.write_bytes(ter(tail))
        return decode_legacy_ter_heightmap(path)


class TerScriptFieldTests(unittest.TestCase):
    def test_usual_layout_is_parsed(self):
        result = decode(struct.pack("<II", 0, 0) + b"tail-bytes")
        self.assertEqual(result["script_fields"], "parsed")
        self.assertEqual(result["opaque_suffix_bytes"], len(b"tail-bytes"))

    def test_variant_layout_is_kept_as_opaque_suffix(self):
        tail = b"\x00\x00\x00\x00\x00\x20\x03\x00\x00starter.fps/data/terrains/grass"
        result = decode(tail)
        self.assertEqual(result["script_fields"], "unparsed")
        self.assertEqual(result["opaque_suffix_bytes"], len(tail))
        self.assertEqual(result["samples"][0], 0x4321)
        self.assertEqual(len(result["materials"]), 8)


if __name__ == "__main__":
    unittest.main()
