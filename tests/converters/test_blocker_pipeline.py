"""Source blockers from the converter through the world catalog.

Protects: the world catalog carries the converter's blocker records with a
verified path and sha256 that the client and authority loaders check, and
refuses blocker output that disagrees with its manifest or its objects.
Truth: real converter output (compile_world on the mission in
blocker_pipeline_fixture.py) and the real catalog builder; counts and kinds
come from that hand-written mission (two ClientEditPlayerBlocker, one
ClientEditVehicleBlocker).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

try:
    from tests.converters.blocker_pipeline_fixture import WORLD, build
    from converters.packages.catalog import build_catalog, validate_catalog
    import converters.packages.sli008_static_assets  # noqa: F401  (needs dtslib)
    MISSING = ""
except ImportError as missing:  # dtslib is fetched separately (converters/fetch_dtslib.py)
    MISSING = f"needs dtslib: {missing}"


@unittest.skipIf(MISSING, MISSING)
class BlockerPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.catalog_path = build(self.root)
        self.world = self.root / "generated" / "sli008" / WORLD

    def tearDown(self):
        self.temp.cleanup()

    def test_catalog_carries_verified_blocker_records(self):
        catalog = json.loads(self.catalog_path.read_text())
        # The fixture has no assets, so only the blocker rules must hold.
        self.assertEqual([e for e in validate_catalog(catalog) if "blocker" in e], [])
        blockers = catalog["blockers"]
        records = self.world / blockers["records_file"]
        self.assertEqual(blockers["records_sha256"], hashlib.sha256(records.read_bytes()).hexdigest())
        self.assertEqual(blockers["scene_sha256"], hashlib.sha256((self.world / blockers["scene"]).read_bytes()).hexdigest())
        self.assertEqual((blockers["player_count"], blockers["vehicle_count"], blockers["converted_count"]), (2, 1, 3))
        self.assertEqual((catalog["stats"]["player_blockers"], catalog["stats"]["vehicle_blockers"]), (2, 1))
        objects = [o for o in catalog["objects"].values() if o["class"].endswith("Blocker")]
        self.assertEqual(len(objects), 3)
        for obj in objects:
            self.assertEqual(obj["collision_profile"], "blocker")
            self.assertEqual(obj["blocker_collider"]["source_type_mask"],
                             0x04010000 if obj["class"] == "ClientEditPlayerBlocker" else 0x00010000)

    def test_catalog_refuses_tampered_blocker_records(self):
        records = self.world / "blockers" / "blockers.json"
        records.write_bytes(records.read_bytes().replace(b'"query_actor":"player"', b'"query_actor":"vehicle"', 1))
        with self.assertRaisesRegex(ValueError, "placement manifest hashes"):
            build_catalog(WORLD, self.root / "generated")

    def test_catalog_refuses_blocker_objects_without_records(self):
        manifest_path = self.world / "placement_manifest.json"
        manifest = json.loads(manifest_path.read_text())
        del manifest["blocker_colliders"]
        manifest_path.write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, "without blocker_colliders"):
            build_catalog(WORLD, self.root / "generated")

    def test_world_package_carries_the_blocker_files(self):
        """Protects: the client's world package includes the blocker records and scene, so
        the client loads the same verified file the authority does.
        Truth: the catalog's records_file and scene paths, which both consumers read
        relative to generated/sli008/<world>."""
        from converters.packages.sli009_streaming import _package_sources
        catalog = json.loads(self.catalog_path.read_text())
        packaged = {path.relative_to(self.world).as_posix() for path in _package_sources(WORLD, self.root, {})
                    if path.is_relative_to(self.world)}
        self.assertIn(catalog["blockers"]["records_file"], packaged)
        self.assertIn(catalog["blockers"]["scene"], packaged)


if __name__ == "__main__":
    unittest.main()
