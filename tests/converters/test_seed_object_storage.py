import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
import urllib.request
from pathlib import Path

from converters.packages import seed_object_storage as seed

META = dict(client_version="0.50.0-dev.1", toolkit_version="0.51.0-dev.21", toolkit_revision="1fe0ce6")


def make_output(root: Path, payload: bytes = b"PCK-fixture-bytes") -> Path:
    out = root / "Hub2012"
    out.mkdir()
    (out / "base.pck").write_bytes(payload)
    (out / "catalog-manifest.json").write_text(json.dumps({
        "world_id": "Hub2012", "base_package_sha256": hashlib.sha256(payload).hexdigest(),
        "import_provenance": {"uid_registry_sha256": "ab" * 32}}))
    return out


def run(storage: Path, out: Path, *extra: str) -> int:
    return seed.main(["--storage", str(storage), "--client-version", META["client_version"],
                      "--toolkit-version", META["toolkit_version"], "--toolkit-revision", META["toolkit_revision"],
                      "--converter-output", str(out), "--world", "Hub2012", *extra])


def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(root.rglob("*")) if p.is_file()}


class SeedObjectStorageTest(unittest.TestCase):
    def setUp(self):
        stdout = contextlib.redirect_stdout(io.StringIO())
        stdout.__enter__()
        self.addCleanup(stdout.__exit__, None, None, None)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.storage = self.root / "storage"
        self.storage.mkdir()
        self.out = make_output(self.root)

    def test_layout(self):
        """Protects: a world descriptor built from a package that records no registry path names its entry scene and UID registry under the current world folder.
        Truth: the hand-written package fixture of make_output (PCK-fixture-bytes and its manifest) and the literal paths asserted below, which use the approved folder name `world`."""
        self.assertEqual(run(self.storage, self.out), 0)
        digest = hashlib.sha256(b"PCK-fixture-bytes").hexdigest()
        self.assertEqual((self.storage / "packages/hub2012-base.pck.sha256").read_text(), digest + "\n")
        self.assertEqual((self.storage / "packages/hub2012-base.pck").read_bytes(), b"PCK-fixture-bytes")
        world = json.loads((self.storage / "worlds/hub2012.json").read_text())
        self.assertEqual(world["packages"], ["hub2012-base"])
        self.assertEqual(world["entry_scene"], "res://generated/world/Hub2012/Hub2012.tscn")
        self.assertEqual(world["uid_registry"]["path"], "res://generated/world/Hub2012/resource-uids.json")
        meta = json.loads((self.storage / "catalog-meta.json").read_text())
        self.assertEqual(meta["toolkit"], {"version": META["toolkit_version"], "revision": META["toolkit_revision"]})
        self.assertEqual([p.name for p in self.storage.rglob("*.tmp")], [])

    def test_rerun_changes_nothing(self):
        run(self.storage, self.out)
        before = snapshot(self.storage)
        self.assertEqual(run(self.storage, self.out), 0)
        self.assertEqual(snapshot(self.storage), before)

    def test_different_package_is_refused_before_any_write(self):
        run(self.storage, self.out)
        before = snapshot(self.storage)
        (self.root / "other").mkdir()
        other = make_output(self.root / "other", b"other-bytes")
        self.assertEqual(run(self.storage, other), 1)
        self.assertEqual(snapshot(self.storage), before)

    def test_content_addressed_generations_and_idempotence(self):
        first = hashlib.sha256(b"PCK-fixture-bytes").hexdigest()
        self.assertEqual(run(self.storage, self.out, "--content-addressed"), 0)
        before = snapshot(self.storage)
        self.assertEqual(run(self.storage, self.out, "--content-addressed"), 0)
        self.assertEqual(snapshot(self.storage), before)
        (self.root / "other").mkdir()
        other = make_output(self.root / "other", b"second generation")
        second = hashlib.sha256(b"second generation").hexdigest()
        self.assertEqual(run(self.storage, other, "--content-addressed"), 0)
        self.assertEqual((self.storage / f"packages/{first}.pck").read_bytes(), b"PCK-fixture-bytes")
        self.assertEqual((self.storage / f"packages/{second}.pck").read_bytes(), b"second generation")
        self.assertEqual((self.storage / f"packages/{first}.pck.sha256").read_text(), first + "\n")
        self.assertEqual((self.storage / f"packages/{second}.pck.sha256").read_text(), second + "\n")
        self.assertEqual(json.loads((self.storage / "worlds/hub2012.json").read_text())["packages"], [second])
        before = snapshot(self.storage)
        self.assertEqual(run(self.storage, other, "--content-addressed"), 0)
        self.assertEqual(snapshot(self.storage), before)

    def test_content_addressed_rejects_mismatch_and_flag_combinations(self):
        (self.out / "base.pck").write_bytes(b"edited")
        self.assertEqual(run(self.storage, self.out, "--content-addressed"), 1)
        self.assertEqual(run(self.storage, self.out, "--content-addressed", "--package", "x=missing"), 1)
        self.assertEqual(seed.main(["--storage", str(self.storage), "--client-version", "v",
                                    "--toolkit-version", "v", "--toolkit-revision", "r",
                                    "--content-addressed"]), 1)
        self.assertEqual(list(self.storage.iterdir()), [])

    def test_tampered_stored_package_is_reported(self):
        run(self.storage, self.out)
        pck = self.storage / "packages/hub2012-base.pck"
        pck.write_bytes(b"tampered")
        with self.assertRaisesRegex(seed.SeedError, "corrupt in storage"):
            seed.seed(self.storage, **META, world_id="hub2012", title="Hub2012",
                      entry_scene="res://generated/a/b.tscn", packages=[("hub2012-base", self.out / "base.pck")])
        self.assertEqual(pck.read_bytes(), b"tampered")

    def test_converter_output_hash_must_match_manifest(self):
        (self.out / "base.pck").write_bytes(b"edited")
        self.assertEqual(run(self.storage, self.out), 1)
        self.assertEqual(list(self.storage.iterdir()), [])

    def test_meta_change_needs_flag(self):
        run(self.storage, self.out)
        with self.assertRaisesRegex(seed.SeedError, "different client/toolkit pair"):
            seed.seed(self.storage, **{**META, "toolkit_revision": "other"}, world_id="hub2012", title="Hub2012",
                      entry_scene="res://generated/a/b.tscn", packages=[("hub2012-base", self.out / "base.pck")])

    def test_bad_world_id(self):
        with self.assertRaises(seed.SeedError):
            seed.seed(self.storage, **META, world_id="Hub2012", title="t", entry_scene="res://generated/a.tscn",
                      packages=[("p", self.out / "base.pck")])

    @unittest.skipUnless(os.environ.get("ONV_CATALOG_HOST"), "set ONV_CATALOG_HOST to the built ovU-backend catalog_host example")
    def test_backend_catalog_lists_seeded_world(self):
        run(self.storage, self.out)
        host = subprocess.Popen([os.environ["ONV_CATALOG_HOST"], str(self.storage)], stdout=subprocess.PIPE, text=True)
        try:
            base = host.stdout.readline().split()[1]
            with urllib.request.urlopen(base + "/v1/worlds/catalog") as response:
                catalog = json.load(response)
            package = catalog["worlds"][0]["packages"][0]
            digest = hashlib.sha256(b"PCK-fixture-bytes").hexdigest()
            self.assertEqual((catalog["worlds"][0]["id"], package["id"], package["sha256"], package["bytes"]),
                             ("hub2012", "hub2012-base", digest, 17))
            with urllib.request.urlopen(package["url"]) as response:
                self.assertEqual(response.read(), b"PCK-fixture-bytes")
            (self.storage / "packages/hub2012-base.pck").write_bytes(b"tampered-bytes!!")
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(package["url"])
            self.assertEqual(caught.exception.code, 409)
        finally:
            host.terminate()
            host.wait()


if __name__ == "__main__":
    unittest.main()
