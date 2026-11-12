"""A mission cut off at end of file is closed there with a warning (UNB-204, HubNight).

Protects: `parse_builder_mis` turns a missing final closing brace into warnings (`unclosed_object_auto_closed`,
`unbalanced_braces_auto_closed`) and keeps every complete object, so the world can be packaged; a brace error in the
middle of a file (an extra closing brace) is still an error.
Truth: ovNow HubNight.builder.mis, which ends after the last inner object without the closing `};` of
SimGroup(LocationGroup) (hand-checked: tail of the file); the fixture below is that shape reduced to two objects.
"""
import tempfile
import unittest
from pathlib import Path

from converters.packages.sli005_world_packages import parse_builder_mis

TRUNCATED = """new SimGroup(LocationGroup) {
   canSaveDynamicFields = "1";

   new ClientEditPoiPoint(spawn) {
      PoiURLName = "spawn_main";
      position = "1 2 3";
   };

//--- OBJECT WRITE END ---
"""


def parse(text):
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "Fixture.builder.mis"
        path.write_text(text)
        return parse_builder_mis(path)


class TruncatedMissionTests(unittest.TestCase):
    def test_truncated_file_is_auto_closed_with_warnings(self):
        ir = parse(TRUNCATED)
        self.assertEqual([d for d in ir["diagnostics"] if d["level"] == "error"], [])
        self.assertEqual({d["code"] for d in ir["diagnostics"]}, {"unclosed_object_auto_closed", "unbalanced_braces_auto_closed"})
        self.assertTrue(any(r.get("class") == "ClientEditPoiPoint" for r in ir["records"]))

    def test_stray_closing_brace_is_still_an_error(self):
        ir = parse(TRUNCATED + "};\n};\n")
        self.assertTrue(any(d["level"] == "error" and d["code"] == "unbalanced_braces" for d in ir["diagnostics"]))


if __name__ == "__main__":
    unittest.main()
