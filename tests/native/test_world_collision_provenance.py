"""World collision provenance export: one row per collider, with its flags."""
import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/native"))
import world_collision_provenance as provenance  # noqa: E402

BOUNDS = {"space": "asset_local", "godot_min": [-1.0, 0.0, -1.0], "godot_max": [1.0, 2.0, 1.0]}
MESH = {"triangle_count": 12}


def placed(object_id, cls, asset_id, profile, position=(0.0, 0.0, 0.0)):
    return {"object_id": object_id, "class": cls, "asset_id": asset_id, "collision_profile": profile, "bounds": BOUNDS,
            "transform": {"position": list(position), "rotation": [0.0, 1.0, 0.0, 1.5707963267948966], "scale": [2.0, 1.0, 1.0]},
            "source_transform": {"position": [position[0], -position[2], position[1]]}, "source_file": "Fixture.mis",
            "source_span": {"start_line": 3, "end_line": 9, "sha256": "f" * 64}}


class TestWorldCollisionProvenance(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / "assets").mkdir()
        metadata = {"collision": {"status": "source", "shape_resource": "collisions/aa/collision.tres", "shape_sha256": "b" * 64,
                                  "triangle_count": 12, "skipped_empty_details": ["Collision-1"],
                                  "details": [{"name": "Collision-1", "status": "empty"}, {"name": "Collision-2", "status": "source"}]}}
        (self.root / "assets/aa.json").write_text(json.dumps(metadata))
        self.catalog = {
            "world_id": "Fixture",
            "assets": {
                "terrain:t1": {"asset_id": "terrain:t1", "source_path": "fixture.ter", "source_sha256": "c" * 64, "status": "verified_source"},
                "rock.dts": {"asset_id": "rock.dts", "source_sha256": "a" * 64, "resource": {"metadata": "assets/aa.json", "mesh": MESH}},
                "sign.dts": {"asset_id": "sign.dts", "source_sha256": "d" * 64, "resource": {"metadata": "assets/dd.json", "mesh": MESH}},
                "hall.dif": {"asset_id": "hall.dif", "kind": "interior", "source_sha256": "e" * 64,
                             "resource": {"mesh": MESH, "collision": {"status": "source", "shape_count": 7}}},
            },
            "objects": {
                "rock": placed("rock", "ClientEditTSStatic", "rock.dts", "source", (10.0, 0.0, 0.0)),
                "sign": placed("sign", "ClientEditTSStatic", "sign.dts", "unknown"),
                "hall": placed("hall", "ClientEditInteriorInstance", "hall.dif", "source"),
                "gate": {"object_id": "gate", "class": "ClientEditPlayerBlocker", "asset_id": None, "collision_profile": "unknown",
                         "bounds": None, "transform": {"position": [1.0, 2.0, 3.0]}},
            },
        }

    def tearDown(self):
        self.directory.cleanup()

    def rows(self):
        return {(row["kind"], row["object_id"]): row for row in provenance.export(self.catalog, self.root)["colliders"]}

    def test_every_collider_kind_with_its_converter_step(self):
        rows = self.rows()
        self.assertEqual(sorted(rows), [("interior_hull", "hall"), ("legacy_box", "rock"), ("legacy_box", "sign"),
                                        ("static_mesh", "rock"), ("terrain", "t1"), ("volume", "gate")])
        self.assertEqual(rows[("static_mesh", "rock")]["step"], "dts collision mesh")
        self.assertEqual(rows[("interior_hull", "hall")]["hulls"], 7)
        self.assertEqual(rows[("static_mesh", "rock")]["shape_resource"], "collisions/aa/collision.tres")
        self.assertEqual(rows[("static_mesh", "rock")]["source_sha256"], "a" * 64)

    def test_step_labels_and_components_match_the_debug_panel(self):
        """Protects: every provenance row carries a plain step label and the ledger component ID as its
        own field, and the CSV export and the in-game debug panel table hold the same pairs.
        Truth: the component IDs in docs/reference/onverse-unbounded.md (toolkit.converters writes
        hull, mesh, blocker and catalog-volume geometry; toolkit.godot.content samples the terrain
        heightfield and draws the legacy visual box), spelled out here by hand, and the real debug
        panel source for the parity check."""
        expected = {"terrain": ("terrain heightfield", "toolkit.godot.content"),
                    "interior_hull": ("dif hull", "toolkit.converters"),
                    "static_mesh": ("dts collision mesh", "toolkit.converters"),
                    "legacy_box": ("legacy visual box", "toolkit.godot.content"),
                    "volume": ("catalog volume", "toolkit.converters")}
        for kind, pair in expected.items():
            self.assertEqual(provenance.STEPS[kind], pair)
        rows = self.rows()
        self.assertEqual((rows[("terrain", "t1")]["step"], rows[("terrain", "t1")]["component"]), expected["terrain"])
        self.assertEqual((rows[("volume", "gate")]["step"], rows[("volume", "gate")]["component"]), expected["volume"])
        self.assertIn("component", provenance.FIELDS)
        panel = (ROOT / "runtime/resources/debug/world_collision_index.gd").read_text(encoding="utf-8")
        for step, component in (*expected.values(), ("source blocker", "toolkit.converters")):
            self.assertIn('{"step": "%s", "component": "%s"}' % (step, component), panel)

    def test_flags_and_loaded_state(self):
        rows = self.rows()
        box = rows[("legacy_box", "sign")]
        self.assertTrue(box["legacy_box"] and box["no_original_source"] and box["loaded_before"])
        self.assertFalse(box["loaded_after"])
        mesh = rows[("static_mesh", "rock")]
        self.assertTrue(mesh["loaded_after"] and not mesh["loaded_before"] and not mesh["no_original_source"])
        self.assertTrue(mesh["unclear_source"], "a skipped empty Collision-* part is listed for the maintainer")
        self.assertFalse(rows[("volume", "gate")]["loaded_after"])

    def test_legacy_box_matches_the_rotated_scaled_native_box(self):
        box = self.rows()[("legacy_box", "rock")]
        # 2 m wide in x scaled by 2, then turned 90 degrees about y: 2 m along x, 4 m along z.
        self.assertEqual(box["aabb_min"], "9.000 0.000 -2.000")
        self.assertEqual(box["aabb_max"], "11.000 2.000 2.000")

    def test_command_writes_json_and_csv(self):
        catalog = self.root / "catalog.json"
        catalog.write_text(json.dumps(self.catalog))
        out = self.root / "out"
        subprocess.run([sys.executable, str(ROOT / "tools/native/world_collision_provenance.py"), "--catalog", str(catalog),
                        "--world-root", str(self.root), "--out", str(out)], check=True, capture_output=True)
        document = json.loads((out / "Fixture_collision_provenance.json").read_text())
        self.assertEqual(document["summary"]["loaded_after"], {"terrain": 1, "interior_hull": 1, "static_mesh": 1})
        self.assertEqual(document["summary"]["no_original_source_loaded_after"], 0)
        with (out / "Fixture_collision_provenance.csv").open() as handle:
            self.assertEqual(len(list(csv.DictReader(handle))), 6)


if __name__ == "__main__":
    unittest.main()
