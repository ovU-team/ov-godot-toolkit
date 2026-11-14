import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

CHECK = """extends SceneTree
func _init():
	var compiler = load("res://tools/compile_streaming_package.gd").new()
	print("DIGEST_EMPTY=" + compiler._sha256(PackedByteArray()))
	print("DIGEST_ABC=" + compiler._sha256("abc".to_utf8_buffer()))
	quit()
"""


class PckEmptyEntryTests(unittest.TestCase):
    def test_empty_file_hashes_to_the_sha256_of_no_bytes(self):
        """Protects: a zero-byte package entry (a terrain's opaque-suffix.bin) hashes instead of
        failing the PCK compile with "Could not hash PCK entry".
        Truth: hashlib.sha256(b"") and hashlib.sha256(b"abc") from the Python standard library,
        the independent implementation of the same digest."""
        godot = shutil.which("godot")
        if not godot:
            self.skipTest("needs Godot")
        with tempfile.TemporaryDirectory(prefix="pck-empty-") as name:
            project = Path(name)
            (project / "tools").mkdir()
            shutil.copy(ROOT / "tools/compile_streaming_package.gd", project / "tools/compile_streaming_package.gd")
            # The compiler preloads its content-name table (UNB-209); without it the script fails to load and Godot hangs.
            shutil.copy(ROOT / "tools/content_names.gd", project / "tools/content_names.gd")
            (project / "project.godot").write_text('config_version=5\n[application]\nconfig/name="pck-empty"\n', encoding="utf-8")
            (project / "check.gd").write_text(CHECK, encoding="utf-8")
            result = subprocess.run([godot, "--headless", "--path", str(project), "--script", "res://check.gd"],
                                    capture_output=True, text=True, timeout=120)
        self.assertIn("DIGEST_EMPTY=" + hashlib.sha256(b"").hexdigest(), result.stdout, result.stdout + result.stderr)
        self.assertIn("DIGEST_ABC=" + hashlib.sha256(b"abc").hexdigest(), result.stdout)


if __name__ == "__main__":
    unittest.main()
