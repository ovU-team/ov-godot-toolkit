"""The world release record and the client compatibility rule.

Protects: `release_metadata.compare` follows semantic-version precedence, `check_client` refuses a too-old or unreadable
client version with a stable code and a readable message and admits the rest, and the writer emits exactly the keys the
kit and the client read (including the one `world_version` counter), with the toolkit VERSION as the runtime version, and
the content format the converter writes equals the format the C++ runtime reports in join and travel.
Truth: the precedence chain printed in semver.org section 11 (1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-alpha.beta <
1.0.0-beta < 1.0.0-beta.2 < 1.0.0-beta.11 < 1.0.0-rc.1 < 1.0.0), hand-written expected strings, the repository VERSION file,
and the constant as written in runtime/godot/network/client_identity.hpp read as text.
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

from converters.packages import release_metadata as rm

SEMVER_ORG_CHAIN = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11",
                    "1.0.0-rc.1", "1.0.0"]


class ReleaseMetadata(unittest.TestCase):
    def test_precedence_follows_the_semver_chain(self):
        for lower, higher in zip(SEMVER_ORG_CHAIN, SEMVER_ORG_CHAIN[1:]):
            self.assertEqual(rm.compare(lower, higher), -1, (lower, higher))
            self.assertEqual(rm.compare(higher, lower), 1, (lower, higher))
        self.assertEqual(rm.compare("0.53.0-dev.1", "0.53.0-dev.1+build.7"), 0)
        self.assertEqual(rm.compare("0.10.0", "0.9.0"), 1)  # numeric, not textual
        self.assertEqual(rm.compare("0.53.0-dev.2", "0.53.0-dev.10"), -1)

    def test_a_too_old_client_is_refused_with_a_code_and_a_readable_message(self):
        got = rm.check_client("0.52.0", "0.53.0-dev.1")
        self.assertEqual(got, {"ok": False, "code": "client_too_old",
                               "message": "This world needs ovU 0.53.0-dev.1 or newer; you are running 0.52.0. Update ovU to enter it."})

    def test_equal_newer_and_unrequired_clients_pass(self):
        self.assertEqual(rm.check_client("0.53.0", "0.53.0"), {"ok": True})
        self.assertEqual(rm.check_client("0.53.0", "0.53.0-dev.1"), {"ok": True})
        self.assertEqual(rm.check_client("0.1.0", ""), {"ok": True})
        self.assertEqual(rm.check_client("garbage", None), {"ok": True})

    def test_a_client_version_that_is_not_readable_is_refused_when_a_minimum_exists(self):
        for bad in ("", None, "v1", "1.2", "1.2.x", 5):
            got = rm.check_client(bad, "0.53.0")
            self.assertFalse(got["ok"], bad)
            self.assertEqual(got["code"], "client_version_unknown", bad)

    def test_the_record_has_exactly_its_keys_and_real_versions(self):
        doc = rm.release_doc("Hub2012", "0.53.0", "0.51.0-dev.21")
        self.assertEqual(doc, {"schema": "ovu.world-release.v1", "world": "Hub2012", "format_version": 1,
                               "runtime_version": "0.51.0-dev.21", "min_client_version": "0.53.0", "world_version": 1})
        self.assertEqual(rm.release_doc("Hub2012", "0.53.0", "0.51.0-dev.21", world_version=4)["world_version"], 4)
        for broken in ({**doc, "extra": 1}, {**doc, "min_client_version": "0.53"}, {**doc, "format_version": 0},
                       {**doc, "format_version": True}, {**doc, "world": "../x"}, {**doc, "world_version": 0}, {**doc, "world_version": True},
                       {k: v for k, v in doc.items() if k != "world_version"}, {k: v for k, v in doc.items() if k != "world"}):
            with self.assertRaises(rm.ReleaseError, msg=broken):
                rm.validate(broken)

    def test_the_writer_uses_the_toolkit_version_as_the_runtime_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "release/Alpha.json"
            self.assertEqual(rm.main(["--world", "Alpha", "--min-client-version", "0.53.0", "--output", str(out)]), 0)
            doc = json.loads(out.read_text())
        self.assertEqual(doc["runtime_version"], (Path(rm.__file__).resolve().parents[2] / "VERSION").read_text().strip())
        self.assertEqual(doc["min_client_version"], "0.53.0")
        self.assertEqual(doc["world_version"], 1)

    def test_the_world_format_the_converter_writes_is_the_one_the_runtime_reports(self):
        header = (Path(rm.__file__).resolve().parents[2] / "runtime/godot/network/client_identity.hpp").read_text()
        match = re.search(r"WORLD_FORMAT_VERSION = (\d+);", header)
        self.assertIsNotNone(match)
        self.assertEqual(int(match.group(1)), rm.FORMAT_VERSION)


if __name__ == "__main__":
    unittest.main()
