import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.images.texture_import_sidecar import write_mipmapped_texture_import_sidecar
from converters.terrain.sli008_sky import export_sky, parse_dml

ARCHIVE_ROOT = Path(os.environ["SKY_ARCHIVE"]) if os.environ.get("SKY_ARCHIVE") else None
HUB_DML = "~/data/live_assets/textures/skies/hub_dawn/sky_hub_dawn.dml"
DESERT_DML = "~/data/live_assets/textures/skies/island/sky_desert.dml"


class TestSkyConversion(unittest.TestCase):
    def test_copied_texture_import_states_a_mip_chain(self):
        """Protects: UNB-049 distant material textures. A copied source texture imports with
        mipmaps/generate=true instead of relying on Godot's 3D-use detection.
        Truth: Interior::prepForRendering builds mips (0x66a9f5) and samples trilinearly (0x66a4bb);
        the import parameter name is Godot's documented `mipmaps/generate`."""
        with tempfile.TemporaryDirectory() as tmp:
            texture = Path(tmp) / "t.png"
            texture.write_bytes(b"x")
            sidecar = write_mipmapped_texture_import_sidecar(texture)
            lines = sidecar.read_text().splitlines()
            self.assertIn("mipmaps/generate=true", lines)
            self.assertIn("mipmaps/limit=-1", lines)

    def test_dml_entry_order_is_kept(self):
        """Protects: UNB-051 sky records keep the recovered material-list order that selects box faces and clouds.
        Truth: the recovered sky_hub_dawn.dml, listed in file order in the UNB-029 archaeology report."""
        text = "dawn_0001\r\ndawn_0002\r\n\r\ncloudsb\r\n"
        self.assertEqual(parse_dml(text), ["dawn_0001", "dawn_0002", "cloudsb"])

    @unittest.skipUnless(ARCHIVE_ROOT, "set SKY_ARCHIVE to the recovered 'onverse' folder")
    def test_hub_sky_roles_and_textures(self):
        """Protects: UNB-051 the Hub2012 Sky object converts to five box faces, a disabled bottom, a
        skipped entry 6 and three cloud layers, each with its copied texture.
        Truth: Sky::loadDml 0x5fe040 (entries 0-5 clamped, 6 skipped, 7+ clouds) and the ten entries
        of sky_hub_dawn.dml; face table checked by image edge continuity."""
        record = {"world_id": "Hub2012", "object_id": "x", "properties": {"materialList": HUB_DML, "visibleDistance": 400}}
        with tempfile.TemporaryDirectory() as tmp:
            result = export_sky(record, ARCHIVE_ROOT, Path(tmp))
            self.assertEqual(result["diagnostics"], [])
            roles = [e["role"] for e in result["entries"]]
            self.assertEqual(roles, ["box_face"] * 5 + ["bottom", "unused"] + ["cloud"] * 3)
            self.assertEqual([e["face"] for e in result["entries"][:6]], ["y-", "x+", "y+", "x-", "top", "bottom"])
            self.assertEqual(result["entries"][0]["name"], "dawn_0001")
            for entry in result["entries"]:
                if entry["role"] != "unused":
                    self.assertTrue((Path(tmp) / entry["file"]).is_file())
                    self.assertTrue((Path(tmp) / (entry["file"] + ".import")).is_file())
            self.assertTrue((Path(tmp) / "sky/sky.json").is_file())

    @unittest.skipUnless(ARCHIVE_ROOT, "set SKY_ARCHIVE to the recovered 'onverse' folder")
    def test_missing_sky_texture_is_a_diagnostic(self):
        """Protects: UNB-051 failure rule: a missing sky texture is named, never replaced silently.
        Truth: UNB-051 failure_recovery text; the Volcano sky_desert.dml lists day_0001..7 and cloud1."""
        record = {"world_id": "Volcano_Island", "object_id": "y", "properties": {"materialList": "~/data/live_assets/textures/skies/island/nope.dml"}}
        with tempfile.TemporaryDirectory() as tmp:
            result = export_sky(record, ARCHIVE_ROOT, Path(tmp))
            self.assertEqual(result["diagnostics"][0]["code"], "sky_material_list_not_found")


if __name__ == "__main__":
    unittest.main()
