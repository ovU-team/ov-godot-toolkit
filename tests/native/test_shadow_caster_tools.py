"""Shadow caster tools: the footprint check against a hand-derived prism, and the caster list's unresolved path."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "tools/lighting/check_caster_footprints.py"
DUMP = ROOT / "tools/lighting/dump_shadow_casters.py"


def covered_rows_cols(caster, azimuth=0.0, elevation=45.0):
    """Run the footprint check on flat zero ground and return the set of covered (row, col) lexels."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "casters.json").write_text(json.dumps({"casters": [caster]}))
        (tmp / "t.ter").write_bytes(b"\0" + bytes(131072) + bytes(8))
        (tmp / "o.bgr").write_bytes(bytes(512 * 512 * 3))
        (tmp / "r.bgr").write_bytes(bytes(512 * 512 * 3))
        subprocess.run([sys.executable, str(CHECK), str(tmp / "casters.json"), str(tmp / "t.ter"), str(tmp / "o.bgr"),
                        str(tmp / "r.bgr"), str(azimuth), str(elevation), str(tmp / "cov.bin")], check=True, capture_output=True)
        data = (tmp / "cov.bin").read_bytes()
    return {(i // 512, i % 512) for i, v in enumerate(data) if v}


class TestFootprint(unittest.TestCase):
    def test_prism_of_a_box(self):
        """Protects: the ray-box test of the footprint check, in position, extent, and elevation.
        Truth: hand derivation. Box [-5, 6.5] x [-5, 5] x [-5, 5] at (0, 0, 20), sun azimuth 0 (towards +y) at 45
        degrees, ground z = 0: a ray from (x, y, 0) climbs z = t * .7071 while y grows by the same amount, so it meets
        the box when x is in [-5, 6.5] and y in [-H-10, -H+10] = [-30, -10]. Lexel centres are -1024 + 4 * (index + .5):
        columns 255, 256, 257 are x = -2, 2, 6 (inside), 254 and 258 are x = -6, 10 (outside)."""
        box = {"kind": "TSStatic", "file": "x", "position": [0.0, 0.0, 20.0], "rotation": [0, 0, 1, 0], "scale": [1, 1, 1],
               "box": [-5.0, -5.0, -5.0, 6.5, 5.0, 5.0]}
        got = covered_rows_cols(box)
        for row in (249, 250, 251, 252):  # y = -26 .. -14
            for col in (255, 256, 257):  # x = -2, 2, 6
                self.assertIn((row, col), got, (row, col))
        for cell in ((247, 255), (254, 255), (250, 254), (250, 258), (300, 256)):  # y -34, -6; x -6, 10; far
            self.assertNotIn(cell, got, cell)

    def test_scale_stretches_the_box(self):
        """Protects: object scale applied to the object-space bounds (SceneObject +0x13c).
        Truth: hand derivation. The same box scaled by 2 in x spans x in [-10, 10]; lexel centres are -6 (col 254, inside),
        -14 (col 252) and -18 (col 251), both outside."""
        box = {"kind": "TSStatic", "file": "x", "position": [0.0, 0.0, 20.0], "rotation": [0, 0, 1, 0], "scale": [2, 1, 1],
               "box": [-5.0, -5.0, -5.0, 5.0, 5.0, 5.0]}
        got = covered_rows_cols(box)
        self.assertIn((250, 254), got)
        self.assertNotIn((250, 252), got)
        self.assertNotIn((250, 251), got)


class TestRotation(unittest.TestCase):
    def test_rotating_a_long_box_swaps_its_extent(self):
        """Protects: the object rotation of the footprint check (SceneObject transform at +0xbc); either sense of the
        angle gives the same extent for 90 degrees.
        Truth: hand derivation. Box [-20, 20] x [-3, 3] x [-5, 5] at (0, 0, 20), sun azimuth 0 at 45 degrees. Unrotated, x
        spans [-20, 20] and the shadow rows y in [-H-8, -H+8] = [-28, -12] for the ray rule y + z in [-3, 3], z in
        [15, 25]. Turned 90 degrees about z, x spans [-3, 3] and y in [-45, 5]. Lexel (row 250, col 260) is x = 18, y = -22;
        lexel (row 245, col 256) is x = 2, y = -42."""
        flat = {"kind": "TSStatic", "file": "x", "position": [0.0, 0.0, 20.0], "rotation": [0, 0, 1, 0], "scale": [1, 1, 1],
                "box": [-20.0, -3.0, -5.0, 20.0, 3.0, 5.0]}
        turned = dict(flat, rotation=[0, 0, 1, 90])
        self.assertIn((250, 260), covered_rows_cols(flat))
        self.assertNotIn((245, 256), covered_rows_cols(flat))
        self.assertNotIn((250, 260), covered_rows_cols(turned))
        self.assertIn((245, 256), covered_rows_cols(turned))


class TestCasterList(unittest.TestCase):
    def test_unresolved_objects_are_listed_not_guessed(self):
        """Protects: an object whose shape file cannot be resolved is counted as unresolved with its reason.
        Truth: the synthetic mission below names a missing file."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "m.mis").write_text('new TSStatic() {\n position = "1 2 3";\n shapeName = "~/nope.dts";\n};\n')
            result = subprocess.run([sys.executable, str(DUMP), str(tmp / "m.mis"), str(tmp), str(tmp / "o.json")],
                                    capture_output=True, text=True, env=None)
            self.assertEqual(result.returncode, 0, result.stderr[-200:])
            data = json.loads((tmp / "o.json").read_text())
        self.assertEqual(data["casters"], [])
        self.assertEqual([u["kind"] for u in data["unresolved"]], ["TSStatic"])

    def test_interactive_objects_never_cast(self):
        """Protects: InteractiveObject (and its ClientEdit form) is left out of the casters, counted under "excluded", and
        not asked for a shape: sgIsCorrectStaticObjectType (Windows 0x652550) accepts only TSStatic and StaticShape by RTTI.
        Truth: the class hierarchy descriptor of InteractiveObject in the 2015 executable (sha256 0cc6d997...): bases
        ShapeBase, GameBase, SceneObject, NetObject, SimObject, ConsoleObject; TSStatic and StaticShape are not among them.
        The synthetic mission has one of each form and a datablock file whose shape exists nowhere."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "server/datablocks").mkdir(parents=True)
            (tmp / "server/datablocks/interactiveObjects.builder.cs").write_text(
                'datablock InteractiveObjectData(DB_0) {\n shapeFile = "~/missing.dts";\n};\n')
            (tmp / "m.mis").write_text('new InteractiveObject() {\n position = "4 5 6";\n dataBlock = "DB_0";\n};\n'
                                       'new ClientEditInteractiveObject() {\n position = "7 8 9";\n dataBlock = "DB_0";\n};\n')
            result = subprocess.run([sys.executable, str(DUMP), str(tmp / "m.mis"), str(tmp), str(tmp / "o.json")],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr[-200:])
            data = json.loads((tmp / "o.json").read_text())
        self.assertEqual(data["casters"], [])
        self.assertEqual(data["unresolved"], [])
        self.assertEqual(data["excluded"], {"InteractiveObject": 1, "ClientEditInteractiveObject": 1})


if __name__ == "__main__":
    unittest.main()