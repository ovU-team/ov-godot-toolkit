"""skills/debug-panel/scaffold_panel.py writes a category, its registration and a test."""
from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills/debug-panel/scaffold_panel.py"
REGISTRY = Path("runtime/resources/debug/debug_categories.gd")


class ScaffoldPanelTest(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        (self.root / REGISTRY).parent.mkdir(parents=True)
        shutil.copy(ROOT / REGISTRY, self.root / REGISTRY)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def scaffold(self, *arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.root), *arguments],
                              text=True, capture_output=True)

    def test_writes_category_registration_and_test(self) -> None:
        result = self.scaffold("--id", "lighting", "--title", "Lighting")
        self.assertEqual(result.returncode, 0, result.stderr)
        category = (self.root / "runtime/resources/debug/categories/lighting_category.gd").read_text()
        self.assertIn('id = "lighting"', category)
        self.assertIn('title = "Lighting"', category)
        test = (self.root / "tests/debug/test_lighting_category.gd").read_text()
        self.assertIn('const CATEGORY_ID: String = "lighting"', test)
        self.assertIn("checks.layout_matrix(CATEGORY_ID)", test)
        registry = (self.root / REGISTRY).read_text()
        preload = 'const LIGHTING = preload("categories/lighting_category.gd")'
        self.assertLess(registry.index("# scaffold:preloads begin"), registry.index(preload))
        self.assertLess(registry.index(preload), registry.index("# scaffold:preloads end"))
        self.assertLess(registry.index("\t\tLIGHTING.new(),"), registry.index("# scaffold:instances end"))

    def test_second_category_follows_the_first(self) -> None:
        self.assertEqual(self.scaffold("--id", "lighting", "--title", "Lighting").returncode, 0)
        self.assertEqual(self.scaffold("--id", "animation", "--title", "Animation").returncode, 0)
        registry = (self.root / REGISTRY).read_text()
        self.assertLess(registry.index("LIGHTING.new()"), registry.index("ANIMATION.new()"))

    def test_refuses_existing_and_invalid_ids(self) -> None:
        self.assertEqual(self.scaffold("--id", "lighting", "--title", "Lighting").returncode, 0)
        before = (self.root / REGISTRY).read_text()
        self.assertNotEqual(self.scaffold("--id", "lighting", "--title", "Again").returncode, 0)
        self.assertNotEqual(self.scaffold("--id", "Bad-Id", "--title", "Bad").returncode, 0)
        self.assertEqual((self.root / REGISTRY).read_text(), before)

    def test_refuses_registry_without_markers(self) -> None:
        (self.root / REGISTRY).write_text("extends RefCounted\n")
        result = self.scaffold("--id", "lighting", "--title", "Lighting")
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
