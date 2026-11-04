import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from transpilers.tge_pipeline import build_manifest, build_pipeline, hash_source_root
from transpilers.tge_pipeline.common import stable_json
from transpilers.tge_pipeline.manifest import canonical_source_root


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "fixture"
        (self.root / "client").mkdir(parents=True)
        (self.root / "client" / "main.cs").write_text('exec("sub.cs");\nloadBitmap("images/icon.png");\n', encoding="utf-8")
        (self.root / "client" / "sub.cs").write_text('function hello() { }\n', encoding="utf-8")
        (self.root / "client" / "orphan.cs.dso").write_bytes(b"compiled")
        (self.root / "client" / "main.cs.dso").write_bytes(b"compiled")
        (self.root / "opaque.xyz").write_bytes(b"??")
        (self.root / "images").mkdir()
        (self.root / "images" / "icon.png").write_bytes(b"png")

    def tearDown(self):
        self.temp.cleanup()

    def run_pipeline(self, **kwargs):
        return build_pipeline(self.root, version_id="fixture-v1", **kwargs)

    def test_explicit_source_root_is_a_selected_version(self):
        manifest = build_manifest(self.root, version_id="fixture-v1")
        self.assertEqual(Path(manifest["source_root"]), self.root.resolve())
        with self.assertRaisesRegex(ValueError, "explicit source corpus"):
            canonical_source_root()

    def test_manifest_hashes_are_deterministic_and_bind_bytes(self):
        first_hash, first_files = hash_source_root(self.root)
        second_hash, second_files = hash_source_root(self.root)
        self.assertEqual((first_hash, first_files), (second_hash, second_files))
        expected = hashlib.sha256((self.root / "client" / "main.cs").read_bytes()).hexdigest()
        self.assertEqual(next(x["sha256"] for x in first_files if x["path"] == "client/main.cs"), expected)
        manifest = build_manifest(self.root, version_id="fixture-v1", profiles={"data_only_formats": {"csv": {"mode": "retained_metadata"}}})
        self.assertEqual(manifest["profiles"]["data_only_formats"]["csv"]["mode"], "retained_metadata")
        with self.assertRaisesRegex(ValueError, "unsupported top-level manifest field"):
            build_manifest(self.root, version_id="fixture-v1", extra_fields={"producer": {"revision": 3}})
        self.assertEqual(stable_json(manifest), stable_json(build_manifest(self.root, version_id="fixture-v1", profiles={"data_only_formats": {"csv": {"mode": "retained_metadata"}}})))

    def test_inventory_counts_unknowns_and_source_less_dso(self):
        bundle = self.run_pipeline()
        inventory = bundle["inventory"]
        self.assertEqual(inventory["counts"]["total"], 6)
        self.assertEqual(inventory["counts"]["source_less_dso"], 1)
        self.assertEqual(inventory["source_less_dso"], ["client/orphan.cs.dso"])
        self.assertEqual(inventory["unknown_files"], ["opaque.xyz"])
        self.assertEqual(inventory["counts"]["by_category"]["script_source"], 2)

    def test_graph_edges_and_unresolved_diagnostics(self):
        (self.root / "client" / "main.cs").write_text('exec("sub.cs");\nexec("lost.cs");\n', encoding="utf-8")
        bundle = self.run_pipeline(entrypoints=["client/main.cs"])
        graph = bundle["graph"]
        self.assertIn({"source": "client/main.cs", "target": "client/sub.cs", "reference": "sub.cs"}, graph["edges"])
        self.assertEqual(graph["unresolved"]["client/main.cs"], ["lost.cs"])
        self.assertEqual(graph["publication_status"], "blocked")
        self.assertEqual(bundle["coverage"]["publication_status"], "blocked")

    def test_ir_records_source_spans_hashes_references_and_dispositions(self):
        bundle = self.run_pipeline(entrypoints=["client/main.cs"])
        record = next(x for x in bundle["ir"]["records"] if x["source_file"] == "client/main.cs")
        self.assertEqual(record["source_span"], {"file": "client/main.cs", "start_line": 1, "end_line": 2})
        self.assertEqual(record["source_hash"], hashlib.sha256((self.root / "client" / "main.cs").read_bytes()).hexdigest())
        self.assertEqual(record["dependencies"], ["client/sub.cs", "images/icon.png"])
        self.assertEqual(record["disposition"], "blocked")
        self.assertEqual(bundle["ir"]["coverage"]["transpiled"], 0)
        self.assertEqual(bundle["coverage"]["publication_status"], "blocked")

    def test_required_syntax_failure_blocks_publication(self):
        (self.root / "client" / "main.cs").write_text('function broken() {\n', encoding="utf-8")
        bundle = self.run_pipeline(entrypoints=["client/main.cs"])
        self.assertEqual(bundle["coverage"]["publication_status"], "blocked")
        self.assertTrue(bundle["coverage"]["required_syntax_failures"])
        record = next(x for x in bundle["ir"]["records"] if x["source_file"] == "client/main.cs")
        self.assertEqual(record["disposition"], "blocked")

    def test_external_symlink_is_rejected_fail_closed(self):
        outside = Path(self.temp.name) / "outside.cs"
        outside.write_text("external", encoding="utf-8")
        link = self.root / "client" / "escape.cs"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlink creation unavailable")
        with self.assertRaisesRegex(ValueError, "symlink escaping root"):
            build_manifest(self.root, version_id="fixture-v1")

    def test_version_and_entrypoint_validation_is_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "version_id"):
            build_manifest(self.root, version_id="bad/version")
        with self.assertRaisesRegex(ValueError, "traversal"):
            build_manifest(self.root, version_id="fixture-v1", entrypoints=["../client/main.cs"])
        with self.assertRaisesRegex(ValueError, "relative path"):
            build_manifest(self.root, version_id="fixture-v1", entrypoints=["/client/main.cs"])

    def test_cli_rejects_output_inside_source_root_before_mutation(self):
        output = self.root / "generated"
        result = subprocess.run([
            sys.executable, str(ROOT / "transpilers" / "tge_to_godot.py"), "build",
            "--source-root", str(self.root), "--version-id", "fixture-cli",
            "--entrypoint", "client/main.cs", "--output", str(output),
        ], text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("outside source root", result.stderr)
        self.assertFalse(output.exists())

    def test_selected_manifest_rejects_invalid_version_and_traversal(self):
        manifest = build_manifest(self.root, version_id="fixture-v1")
        invalid_version = dict(manifest, version_id="bad/version")
        with self.assertRaisesRegex(ValueError, "version_id"):
            build_pipeline(self.root, version_id="fixture-v1", selected_manifest=invalid_version)
        invalid_entry = dict(manifest, entrypoints=["../escape.cs"])
        with self.assertRaisesRegex(ValueError, "traversal"):
            build_pipeline(self.root, version_id="fixture-v1", selected_manifest=invalid_entry)

    def test_cli_build_writes_inspectable_bundle_and_reports_exit(self):
        with tempfile.TemporaryDirectory() as output:
            result = subprocess.run([
                sys.executable, str(ROOT / "transpilers" / "tge_to_godot.py"), "build",
                "--source-root", str(self.root), "--version-id", "fixture-cli",
                "--entrypoint", "client/main.cs", "--output", output,
                "--data-format-profile", "csv",
            ], text=True, capture_output=True)
            self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
            for name in ("manifest.json", "inventory.json", "ir.json", "coverage.json"):
                self.assertTrue((Path(output) / name).is_file())
            manifest_path = Path(output) / "manifest.json"
            manifest = json.loads(manifest_path.read_text())
            self.assertIn("csv", manifest["profiles"]["data_only_formats"])
            verify = subprocess.run([sys.executable, str(ROOT / "transpilers" / "tge_to_godot.py"), "verify", "--output", output], text=True, capture_output=True)
            self.assertEqual(verify.returncode, 2, (verify.stdout, verify.stderr))
            (self.root / "client" / "sub.cs").write_text("function changed() {}\n", encoding="utf-8")
            changed = subprocess.run([sys.executable, str(ROOT / "transpilers" / "tge_to_godot.py"), "verify", "--output", output], text=True, capture_output=True)
            self.assertEqual(changed.returncode, 1)
            self.assertIn("source_root_sha256", changed.stderr)

    def test_manifest_edges_and_binary_terrain_fail_closed(self):
        for profiles in ([], {"csv": []}):
            with self.assertRaises(ValueError):
                build_manifest(self.root, version_id="fixture", profiles=profiles)
        for value in (".", ".."):
            with self.assertRaises(ValueError):
                build_manifest(self.root, version_id=value)
        (self.root / "terrain.ter").write_bytes(b"\x00{\xff")
        bundle = self.run_pipeline(entrypoints=["terrain.ter"])
        self.assertFalse(any(d.get("code", "").startswith("SYN-") and d.get("file") == "terrain.ter" for d in bundle["ir"]["diagnostics"]))
        self.assertFalse(any(d.get("code") == "DEP-003" and d.get("file") == "terrain.ter" for d in bundle["ir"]["diagnostics"]))
        selected = build_manifest(self.root, version_id="fixture")
        for key, value in (("profiles", []), ("engine_dialect", ""), ("dependency_profile", ""), ("schema_version", True), ("source_root", None)):
            candidate = dict(selected)
            candidate[key] = value
            with self.assertRaises((ValueError, TypeError)):
                build_pipeline(self.root, version_id="fixture", selected_manifest=candidate)


if __name__ == "__main__":
    unittest.main()
