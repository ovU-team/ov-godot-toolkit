from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "native"))
import verify_consumers as verifier


GODOT_VERSION = "4.7.2.stable.official.ed1daf0bf"
PLATFORM = "macos.arm64"
SOURCE_IDENTITY = "sha256:17def9530865acb9dce71674f1f08ce9c446f3159d7affdc5f0c44bd1bab16ec"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class TestVerifyConsumers(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.addon = self.root / "package" / "addons" / "ov_toolkit"
        (self.addon / "bin").mkdir(parents=True)
        files = {
            "bin/libov_toolkit.macos.arm64.dylib": b"fake-native-binary",
            "dependencies.json": json.dumps({"schema":"ov.native-dependencies/v1","godot":GODOT_VERSION,"precision":"single"}).encode(),
            "ov_toolkit.gdextension": b"[configuration]\nentry_symbol = \"ov_toolkit_library_init\"\ncompatibility_minimum = \"4.7\"\nreloadable = false\n\n[libraries]\nmacos.arm64 = \"res://addons/ov_toolkit/bin/libov_toolkit.macos.arm64.dylib\"\n",
        }
        for relative, content in files.items():
            path = self.addon / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.manifest = {"schema":"ov.runtime-package/v1", "version":verifier.EXPECTED_RUNTIME_VERSION,
            "godot":GODOT_VERSION, "precision":"single", "source_identity":SOURCE_IDENTITY,
            "platforms":[PLATFORM], "files":{name:sha(content) for name,content in files.items()}}
        self.write_package_manifest()
        self.examples = self.root / "examples"
        self.examples.mkdir()
        for project in verifier.EXPECTED_CONSUMERS:
            self.make_project(project)
        self.godot = self.root / "godot"
        self.godot.write_text("#!/bin/sh\nexit 0\n")
        self.godot.chmod(0o755)

    @property
    def manifest_path(self):
        return self.addon / "manifest.json"

    @property
    def manifest_sha256(self):
        return sha(self.manifest_path.read_bytes())

    def write_package_manifest(self):
        self.manifest_path.write_text(json.dumps(self.manifest, sort_keys=True), encoding="utf-8")

    def make_project(self, name):
        project = self.examples / name
        project.mkdir()
        (project / "project.godot").write_text("config_version=5\n", encoding="utf-8")
        markers = verifier.REQUIRED_API_MARKERS[name]
        (project / "verify.gd").write_text("# " + " ".join(markers) + "\n", encoding="utf-8")
        pin = {"manifest_sha256": self.manifest_sha256, "godot": GODOT_VERSION, "source_identity": SOURCE_IDENTITY}
        (project / "runtime-pin.json").write_text(json.dumps(pin), encoding="utf-8")

    def runner(self, response_overrides=None):
        calls = []
        response_overrides = response_overrides or {}
        def invoke(argv, **kwargs):
            argv = list(argv)
            calls.append(argv)
            if "--version" in argv:
                stdout, stderr, code = response_overrides.get("version", (GODOT_VERSION, "", 0))
            elif "--editor" in argv:
                stdout, stderr, code = response_overrides.get("import", ("", "", 0))
            else:
                project_path = Path(argv[argv.index("--path") + 1])
                project = project_path.name
                marker = verifier.REQUIRED_API_MARKERS[project][-1]
                stdout, stderr, code = response_overrides.get(f"fixture:{project}", (marker, "", 0))
            return subprocess.CompletedProcess(argv, code, stdout, stderr)
        return calls, invoke

    def test_package_file_closure_and_manifest_pin_are_verified(self):
        result = verifier.inspect_package(self.addon, self.manifest_sha256, PLATFORM)
        self.assertEqual(result["version"], verifier.EXPECTED_RUNTIME_VERSION)
        self.assertEqual(result["precision"], "single")
        self.assertEqual(result["file_count"], 3)
        with self.assertRaisesRegex(verifier.VerificationError, "does not match"):
            verifier.inspect_package(self.addon, "0" * 64, PLATFORM)

    def test_tampered_or_unmanifested_package_file_fails_before_engine_launch(self):
        library = self.addon / "bin/libov_toolkit.macos.arm64.dylib"
        library.write_bytes(b"changed")
        calls, runner = self.runner()
        with self.assertRaisesRegex(verifier.VerificationError, "hash mismatch"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)
        self.assertEqual(calls, [])
        library.write_bytes(b"fake-native-binary")
        (self.addon / "unexpected.txt").write_text("extra")
        with self.assertRaisesRegex(verifier.VerificationError, "file closure"):
            verifier.inspect_package(self.addon, self.manifest_sha256, PLATFORM)

    def test_engine_version_precision_api_and_platform_are_checked(self):
        self.manifest["precision"] = "double"
        self.write_package_manifest()
        with self.assertRaisesRegex(verifier.VerificationError, "precision"):
            verifier.inspect_package(self.addon, self.manifest_sha256, PLATFORM)
        self.manifest["precision"] = "single"
        self.manifest["version"] = "0.50.0"
        self.write_package_manifest()
        with self.assertRaisesRegex(verifier.VerificationError, "version"):
            verifier.inspect_package(self.addon, self.manifest_sha256, PLATFORM)
        self.manifest["version"] = verifier.EXPECTED_RUNTIME_VERSION
        self.write_package_manifest()
        with self.assertRaisesRegex(verifier.VerificationError, "platform"):
            verifier.inspect_package(self.addon, self.manifest_sha256, "win.x86_64")

    def test_path_traversal_and_missing_manifest_artifact_fail_closed(self):
        self.manifest["files"]["../outside"] = "0" * 64
        self.write_package_manifest()
        with self.assertRaisesRegex(verifier.VerificationError, "path traversal"):
            verifier.inspect_package(self.addon, self.manifest_sha256, PLATFORM)
        self.manifest["files"].pop("../outside")
        self.manifest["files"].pop("dependencies.json")
        self.write_package_manifest()
        with self.assertRaisesRegex(verifier.VerificationError, "file closure"):
            verifier.inspect_package(self.addon, self.manifest_sha256, PLATFORM)

    def test_project_pin_mismatch_prevents_godot_launch(self):
        pin_path = self.examples / "native-consumer-b" / "runtime-pin.json"
        pin = json.loads(pin_path.read_text())
        pin["source_identity"] = "sha256:" + "0" * 64
        pin_path.write_text(json.dumps(pin))
        calls, runner = self.runner()
        with self.assertRaisesRegex(verifier.VerificationError, "source pin differs"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)
        self.assertEqual(calls, [])

    def test_engine_version_mismatch_stops_before_project_import(self):
        calls, runner = self.runner({"version": ("4.7.1.stable", "", 0)})
        with self.assertRaisesRegex(verifier.VerificationError, "engine version mismatch"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)
        self.assertEqual(len(calls), 1)

    def test_independent_consumers_import_and_run_from_temporary_projects(self):
        before = {name: {file:sha((self.examples/name/file).read_bytes()) for file in verifier.CONSUMER_FILES}
            for name in verifier.EXPECTED_CONSUMERS}
        calls, runner = self.runner()
        report = verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)
        self.assertTrue(report["ok"])
        self.assertEqual([result["project"] for result in report["consumers"]], list(verifier.EXPECTED_CONSUMERS))
        self.assertEqual(len(calls), 5)  # version, then import and fixture for each isolated consumer
        import_calls = [call for call in calls if "--editor" in call]
        fixture_calls = [call for call in calls if "--script" in call]
        self.assertEqual(len(import_calls), 2)
        self.assertEqual(len(fixture_calls), 2)
        for call in calls[1:]:
            project_path = Path(call[call.index("--path") + 1])
            self.assertNotIn(self.examples, project_path.parents)
            self.assertFalse(project_path.exists())  # temporary consumer copies are removed on return
        after = {name: {file:sha((self.examples/name/file).read_bytes()) for file in verifier.CONSUMER_FILES}
            for name in verifier.EXPECTED_CONSUMERS}
        self.assertEqual(before, after)

    def test_verified_extension_is_bootstrapped_before_import_only_in_isolated_copy(self):
        calls, base_runner = self.runner()
        observed = []
        def invoke(argv, **kwargs):
            if "--editor" in argv:
                destination = Path(argv[argv.index("--path") + 1])
                extension_list = destination / ".godot/extension_list.cfg"
                self.assertEqual(extension_list.read_text(), verifier.EXTENSION_RESOURCE_PATH + "\n")
                self.assertNotEqual(destination.parent, self.examples)
                verifier.inspect_package(destination / "addons/ov_toolkit", self.manifest_sha256, PLATFORM)
                observed.append(sha(extension_list.read_bytes()))
            return base_runner(argv, **kwargs)
        report = verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, invoke)
        self.assertEqual(len(observed), 2)
        self.assertEqual([row["extension_list_sha256"] for row in report["consumers"]], observed)
        for name in verifier.EXPECTED_CONSUMERS:
            self.assertFalse((self.examples / name / ".godot").exists())
        for call in calls[1:]:
            self.assertEqual(call[call.index("--rendering-method") + 1], "gl_compatibility")
            self.assertEqual(call[call.index("--rendering-driver") + 1], "opengl3")

    def test_post_import_addon_tamper_stops_before_fixture(self):
        calls, base_runner = self.runner()
        def invoke(argv, **kwargs):
            if "--editor" in argv:
                project = Path(argv[argv.index("--path") + 1])
                (project / "addons/ov_toolkit/bin/libov_toolkit.macos.arm64.dylib").write_bytes(b"import changed library")
            return base_runner(argv, **kwargs)
        with self.assertRaisesRegex(verifier.VerificationError, "hash mismatch"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, invoke)
        self.assertFalse(any("--script" in command for command in calls))

    def test_import_must_preserve_bootstrapped_extension_list(self):
        calls, base_runner = self.runner()
        def invoke(argv, **kwargs):
            if "--editor" in argv:
                project = Path(argv[argv.index("--path") + 1])
                (project / ".godot/extension_list.cfg").write_text("res://unexpected.gdextension\n")
            return base_runner(argv, **kwargs)
        with self.assertRaisesRegex(verifier.VerificationError, "changed the validated extension list"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, invoke)
        self.assertFalse(any("--script" in command for command in calls))

    def test_import_signal_exit_stops_before_fixture(self):
        calls, runner = self.runner({"import": ("scan completed", "", -6)})
        with self.assertRaisesRegex(verifier.VerificationError, "exit -6"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)
        self.assertEqual(len(calls), 2)

    def test_only_exact_macos_certificate_notice_is_permitted(self):
        def invoke(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 0, "", verifier.MACOS_CA_NOTICE + "\n")
        with mock.patch.object(verifier.sys, "platform", "darwin"):
            verifier._run(invoke, ["engine"], "certificate check", 1)
            def changed(argv, **kwargs):
                return subprocess.CompletedProcess(argv, 0, "", verifier.MACOS_CA_NOTICE + " extra")
            with self.assertRaisesRegex(verifier.VerificationError, "engine errors"):
                verifier._run(changed, ["engine"], "certificate check", 1)
        with mock.patch.object(verifier.sys, "platform", "linux"), self.assertRaisesRegex(verifier.VerificationError, "engine errors"):
            verifier._run(invoke, ["engine"], "certificate check", 1)

    def test_parse_error_without_error_prefix_is_rejected(self):
        calls, runner = self.runner({"import": ("Parse Error: invalid project", "", 0)})
        with self.assertRaisesRegex(verifier.VerificationError, "engine errors"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)

    def test_zero_exit_with_script_error_or_missing_marker_fails(self):
        calls, runner = self.runner({"fixture:native-consumer-a": ("NATIVE_CORE_BINDING_OK", "SCRIPT ERROR: boom", 0)})
        with self.assertRaisesRegex(verifier.VerificationError, "engine errors"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)
        calls, runner = self.runner({"fixture:native-consumer-a": ("", "", 0)})
        with self.assertRaisesRegex(verifier.VerificationError, "did not emit"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)

    def test_import_error_fails_even_when_godot_returns_zero(self):
        calls, runner = self.runner({"import": ("", "ERROR: import failed", 0)})
        with self.assertRaisesRegex(verifier.VerificationError, "engine errors"):
            verifier.verify_consumers(self.addon, self.manifest_sha256, self.godot, PLATFORM, self.examples, runner)


if __name__ == "__main__":
    unittest.main()
