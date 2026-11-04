"""Exercise the pinned Web linker's cross-TU inline allocator relocation."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


class AllocatorVisibilityTest(unittest.TestCase):
    def test_hidden_callback_fails_and_visible_callback_passes(self):
        emxx = os.environ.get("OV_EMXX") or shutil.which("em++")
        node = os.environ.get("OV_NODE") or shutil.which("node")
        if not emxx or not node:
            self.skipTest("Set OV_EMXX and OV_NODE to run the Web ABI regression")
        version = subprocess.check_output([emxx, "--version"], text=True)
        self.assertIn("4.0.20", version)
        self.assertIn("6913738ec5371a88c4af5a80db0ab42bad3de681", version)
        fixtures = Path(__file__).with_name("fixtures")
        with tempfile.TemporaryDirectory(prefix="ov-web-allocator-") as directory:
            work = Path(directory)
            for source in fixtures.iterdir():
                shutil.copy2(source, work / source.name)

            def compile_source(unit, output, standard, visibility):
                subprocess.run([
                    emxx, "-std=" + standard, "-O3", "-g0", "-fPIC",
                    "-fvisibility=" + visibility, "-fno-exceptions", "-c",
                    str(work / (unit + ".cpp")), "-o", str(work / output),
                ], check=True, capture_output=True, text=True)

            compile_source("entry", "entry.o", "c++20", "default")
            compile_source("memory", "memory.o", "c++17", "hidden")
            compile_source("caller", "caller.o", "c++17", "hidden")
            compile_source("caller", "caller-visible.o", "c++17", "default")
            # Extension objects precede the dependency archive in the real link.
            for caller, artifact in [
                ("caller.o", "hidden-entry-first.wasm"),
                ("caller-visible.o", "visible-entry-first.wasm"),
            ]:
                subprocess.run([
                    emxx, "-O3", "-g0", "-sSIDE_MODULE=1", "-sSUPPORT_LONGJMP=wasm",
                    str(work / "entry.o"), str(work / caller), str(work / "memory.o"),
                    "-o", str(work / artifact),
                ], check=True, capture_output=True, text=True)
            result = subprocess.check_output([node, str(work / "verify.mjs"), str(work)], text=True)
            report = json.loads(result)
            self.assertIn("function signature mismatch", report["hidden"]["error"])
            self.assertEqual(report["visible"]["result"], 4096)
            self.assertEqual(report["hiddenTemplate"]["result"], 4096)


if __name__ == "__main__":
    unittest.main()
