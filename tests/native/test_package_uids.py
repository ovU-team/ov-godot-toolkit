"""Tests that the packaged runtime resources are unchanged when Godot imports them."""
from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
RESOURCES = ROOT / "runtime/resources"
UID_SOURCES = (".gd", ".gdshader", ".gdshaderinc")
SPEC = importlib.util.spec_from_file_location("package_runtime", ROOT / "tools/native/package_runtime.py")
assert SPEC and SPEC.loader
packager = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packager)

# An ELF64 little-endian ET_DYN arm64 header: enough for the packager's header check.
FAKE_ELF = b"\x7fELF\x02\x01\x01" + bytes(9) + (3).to_bytes(2, "little") + (183).to_bytes(2, "little") + bytes(40)


def missing_uids(resources: Path) -> list[str]:
    """Files the packager would ship whose Godot resource kind needs a sibling .uid but has none."""
    return sorted(path.relative_to(resources).as_posix() for path in resources.rglob("*")
                  if path.is_file() and path.suffix in UID_SOURCES and not Path(str(path) + ".uid").is_file())


def snapshot(project: Path) -> dict[str, str]:
    """SHA-256 of every file in the project except Godot's own cache folder."""
    return {path.relative_to(project).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(project.rglob("*")) if path.is_file() and ".godot" not in path.relative_to(project).parts}


class PackagedResourceUidTests(unittest.TestCase):
    def test_every_packaged_script_and_shader_has_a_uid(self) -> None:
        """Protects: the package ships a .uid for every .gd, .gdshader and .gdshaderinc, so Godot has nothing to write.
        Truth: the file list Godot 4.7.2 itself added to the ad07793 package on import (the three shader files
        original_lightmap.gdshaderinc, source_terrain_blend.gdshaderinc, source_terrain_lightmap.gdshader), and
        the packager's own file rule (every file under runtime/resources is shipped)."""
        self.assertEqual(missing_uids(RESOURCES), [])

    def test_missing_uid_detector_flags_a_script_without_one(self) -> None:
        """Protects: the static check itself reports a missing .uid instead of passing everything.
        Truth: a hand-made folder with one shader that has a .uid and one that has none."""
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "a.gdshader").write_text("shader_type spatial;\n")
            (folder / "a.gdshader.uid").write_text("uid://aaaaaaaaaaaaa\n")
            (folder / "b.gdshaderinc").write_text("\n")
            self.assertEqual(missing_uids(folder), ["b.gdshaderinc"])

    def test_godot_import_leaves_the_package_unchanged(self) -> None:
        """Protects: a Godot 4 import adds or changes no file under the packaged addon, which the backend runners require.
        Truth: a real headless Godot import (godot --headless --import) of a package built by the packager
        from runtime/resources; the file hashes before and after are the comparison, not the code under test."""
        godot = os.environ.get("GODOT") or shutil.which("godot")
        if not godot:
            self.skipTest("no Godot executable: set GODOT or put godot on PATH")
        with tempfile.TemporaryDirectory() as temp:
            temp_dir = Path(temp)
            library = temp_dir / "lib.so"
            library.write_bytes(FAKE_ELF)
            project = temp_dir / "project"
            packager.package(project, "0.0.0-test", {"linux.arm64": library}, "sha256:" + "0" * 64,
                             ROOT / "tools/native/dependencies.json", RESOURCES, "0" * 40, None)
            (project / "project.godot").write_text('config_version=5\n\n[application]\nconfig/name="uid-check"\n')
            before = snapshot(project)
            result = subprocess.run([godot, "--headless", "--path", str(project), "--import"],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180, check=False)
            after = snapshot(project)
            added = sorted(set(after) - set(before))
            changed = sorted(name for name in before if name in after and before[name] != after[name])
            removed = sorted(set(before) - set(after))
            self.assertEqual((added, changed, removed), ([], [], []), result.stdout.decode(errors="replace")[-2000:])


if __name__ == "__main__":
    unittest.main()
