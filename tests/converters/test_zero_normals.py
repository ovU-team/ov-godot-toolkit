"""Stored zero normals of a shape are kept as zero.

Protects: the converter writes a DTS mesh's stored normals as they are, including all-zero ones (tree leaf cards), instead of
replacing them with face normals.
Truth: original data and code: tree_holmoak.dts stores all-zero float normals on its leaf meshes (348 vertices in the detail
the converter exports), and the 2015 client submits those float normals unchanged (glNormalPointer from 0x61f7b0; no loader
step replaces a zero normal: 0x622a00, 0x620580).
Needs OV_ORIGINAL_CORPUS_ROOT (the recovered `onverse` folder); skipped otherwise.
"""
import os
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(os.environ.get("OV_ORIGINAL_CORPUS_ROOT"),
                     "OV_ORIGINAL_CORPUS_ROOT (the recovered `onverse` folder) is not set; tree_holmoak.dts is not available")
class ZeroNormalTests(unittest.TestCase):
    def test_holmoak_leaf_normals_stay_zero(self):
        from converters.packages.static_assets import export_dts
        shape = Path(os.environ["OV_ORIGINAL_CORPUS_ROOT"]) / "data/live_assets/shapes/static/nature/trees/tree_holmoak.dts"
        with tempfile.TemporaryDirectory() as out:
            document = export_dts(shape, "tree_holmoak", Path(out), {})
            lines = (Path(out) / document["mesh"]["obj"]).read_text(encoding="utf-8").splitlines()
        normals = [[float(x) for x in line.split()[1:]] for line in lines if line.startswith("vn ")]
        zero = sum(1 for n in normals if n == [0.0, 0.0, 0.0])
        self.assertEqual(zero, 348)
        self.assertEqual(document["mesh"]["orientation"]["zero_normals"], 348)
        # The trunk keeps its stored, non-zero normals.
        self.assertEqual(len(normals) - zero, 84)

    def test_zero_normal_vertices_carry_colour_zero(self):
        """Protects: a vertex whose stored normal is zero is written with vertex colour 0 0 0 and every other vertex with 1 1 1, so the
        fact survives Godot's octahedral normal storage (a zero normal imports as (0, 0, -1)).
        Truth: the same holm oak data: 348 zero-normal vertices and 84 others in the exported detail (counted from the shape's own
        stored normals by test_holmoak_leaf_normals_stay_zero), the 'vn' line and the 'v' line of one vertex share an index."""
        from converters.packages.static_assets import export_dts
        shape = Path(os.environ["OV_ORIGINAL_CORPUS_ROOT"]) / "data/live_assets/shapes/static/nature/trees/tree_holmoak.dts"
        with tempfile.TemporaryDirectory() as out:
            document = export_dts(shape, "tree_holmoak", Path(out), {})
            lines = (Path(out) / document["mesh"]["obj"]).read_text(encoding="utf-8").splitlines()
        positions = [line.split()[1:] for line in lines if line.startswith("v ")]
        normals = [[float(x) for x in line.split()[1:]] for line in lines if line.startswith("vn ")]
        self.assertEqual(len(positions), len(normals))
        self.assertTrue(all(len(p) == 6 for p in positions))
        for p, n in zip(positions, normals):
            self.assertEqual([float(c) for c in p[3:]], [0.0, 0.0, 0.0] if n == [0.0, 0.0, 0.0] else [1.0, 1.0, 1.0])
        self.assertEqual(sum(1 for p in positions if p[3:] == ["0", "0", "0"]), 348)


if __name__ == "__main__":
    unittest.main()
