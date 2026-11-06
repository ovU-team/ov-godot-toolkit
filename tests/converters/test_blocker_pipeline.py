"""Source blockers from the converter through the world catalog to both collision consumers.

Protects: the world catalog carries the converter's blocker records with a
verified path and sha256 that the client and authority loaders check, and
refuses blocker output that disagrees with its manifest or its objects; the
Godot step (tests/native_static/test_blocker_pipeline.gd) then loads that exact
output in the client and authority forms and walks into the blockers.
Truth: real converter output (compile_world on the mission in
blocker_pipeline_fixture.py) and the real catalog builder; counts and kinds
come from that hand-written mission (two ClientEditPlayerBlocker, one
ClientEditVehicleBlocker).

The Godot step runs only with GODOT (or godot on PATH) and
OV_TEST_NATIVE_RUNTIME_ADDON set to a packaged addons/ov_toolkit built from this
checkout; it copies the test script into a throwaway project, links the addon
and runs it through tools/native/run_fixture.py with OV_BLOCKER_FIXTURE
pointing at the fixture.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]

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
        """Protects: the catalog's blockers entry names the converter's records and scene with
        their real sha256 and counts, and marks each blocker object with its type mask.
        Truth: the hand-written fixture mission (two ClientEditPlayerBlocker, one
        ClientEditVehicleBlocker) and the original masks 0x04010000 / 0x00010000
        (PlayerBlocker ctor 0x497cf0, VehicleBlocker ctor 0x510360)."""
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
        """Protects: a records file edited after conversion is refused at catalog build.
        Truth: the placement manifest's sha256, written when the fixture was converted."""
        records = self.world / "blockers" / "blockers.json"
        records.write_bytes(records.read_bytes().replace(b'"query_actor":"player"', b'"query_actor":"vehicle"', 1))
        with self.assertRaisesRegex(ValueError, "placement manifest hashes"):
            build_catalog(WORLD, self.root / "generated")

    def test_catalog_refuses_blocker_objects_without_records(self):
        """Protects: a world with blocker objects but no blocker output is refused, so a
        catalog never ships blockers that the loaders would silently skip.
        Truth: the fixture mission holds three blocker objects."""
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

    @unittest.skipUnless(os.environ.get("OV_TEST_NATIVE_RUNTIME_ADDON") and shutil.which(os.environ.get("GODOT", "godot")),
                         "set OV_TEST_NATIVE_RUNTIME_ADDON (and GODOT or godot on PATH) for the Godot step")
    def test_client_and_authority_forms_walk_the_converted_blockers(self):
        """Protects: the converted blockers stop a walk at their face with the same trace and
        object id in the client and authority forms, and the vehicle blocker does not.
        Truth: face positions worked by hand from the fixture mission (see
        blocker_pipeline_fixture.py) and the 0.21 m avatar radius."""
        godot = shutil.which(os.environ.get("GODOT", "godot"))
        project = self.root / "project"
        (project / "addons").mkdir(parents=True)
        (project / "project.godot").write_text('config_version=5\n\n[application]\nconfig/name="blocker_pipeline"\n')
        (project / "addons" / "ov_toolkit").symlink_to(Path(os.environ["OV_TEST_NATIVE_RUNTIME_ADDON"]).resolve())
        script = project / "tests" / "native_static" / "test_blocker_pipeline.gd"
        script.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "tests" / "native_static" / "test_blocker_pipeline.gd", script)
        subprocess.run([godot, "--headless", "--path", str(project), "--import", "--quit"], capture_output=True, timeout=120)
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "native" / "run_fixture.py"), "--godot", godot,
                                 "--project", str(project), "--script", "res://tests/native_static/test_blocker_pipeline.gd",
                                 "--log", str(self.root / "godot.log"), "--marker", "BLOCKER_PIPELINE_OK"],
                                capture_output=True, text=True, env={**os.environ, "OV_BLOCKER_FIXTURE": str(self.root)}, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + (self.root / "godot.log").read_text())


if __name__ == "__main__":
    unittest.main()
