"""The version manifest checker refuses manifests that use the retired SLI keys (UNB-209)."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from converters.packages.version_manifest import build_manifest as bm  # noqa: E402

# Written by the c5345fe build_manifest with the profile "SLI-001": the last code that used SLI keys.
OLD = ROOT / "tests/converters/fixtures/version_manifest_retired_slice_keys.json"


class RetiredKeysTests(unittest.TestCase):
    def test_verify_names_the_retired_keys_and_the_fix(self):
        """Protects: a manifest with an SLI-0NN profile fails with a message that says the SLI keys are retired and
        the manifest must be regenerated, not with a schema or digest error.
        Truth: the fixture is the real output of the pre-rename build_manifest (c5345fe), profile key SLI-001."""
        manifest = json.loads(OLD.read_text(encoding="utf-8"))
        with self.assertRaises(bm.RetiredSliceKeysError) as caught:
            bm.verify_manifest(manifest, ROOT)
        self.assertIn("retired SLI keys", str(caught.exception))
        self.assertIn("regenerate", str(caught.exception))
        self.assertIn("SLI-001", str(caught.exception))

    def test_command_line_reports_it_as_a_failure_with_the_same_message(self):
        """Protects: `build_manifest.py verify` and `check-records` print the retired-keys message and exit 1.
        Truth: the exit status and JSON a maintainer sees when running the tool on the old file."""
        for command in (["verify"], ["check-records"]):
            done = subprocess.run([sys.executable, "-B", str(ROOT / "converters/packages/version_manifest/build_manifest.py"),
                                   *command, "--manifest", str(OLD)], capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertIn("retired SLI keys", json.loads(done.stdout)["error"])

    def test_current_keys_pass_the_check(self):
        """Protects: renamed keys are not mistaken for retired ones (also `slice` inside text values is ignored).
        Truth: hand-written manifest fragment with the new key names."""
        bm.require_current_keys({"profiles": {"world-packages": {"title": "slice of cake"}, "source_digests": {}}, "by_area": {}})


if __name__ == "__main__":
    unittest.main()
