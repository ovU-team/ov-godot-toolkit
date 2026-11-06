"""Tests for tools/test_guard.py and tools/test_header_lint.py on a throwaway git repository."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "tools" / "test_guard.py"
LINT = ROOT / "tools" / "test_header_lint.py"

STRONG_SRC = '''\
def tier(n):
    if n >= 10:
        return "high"
    return "low"
'''
WEAK_SRC = '''\
def scale(x):
    return x * 2 + 1
'''
STRONG_TEST = '''\
import unittest
from toy_strong import tier


class TierTest(unittest.TestCase):
    def test_boundary(self):
        """Protects: tier() switches to "high" exactly at 10.

        Truth: the threshold 10 is hand-derived from the toy spec, not read from tier().
        """
        self.assertEqual(tier(10), "high")
        self.assertEqual(tier(9), "low")
'''
WEAK_TEST = '''\
import unittest
from toy_weak import scale


class ScaleTest(unittest.TestCase):
    def test_runs(self):
        """Protects: scale() runs.

        Truth: hand-derived.
        """
        self.assertGreaterEqual(len(repr(scale(3))), 0)
'''


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


class ToyRepo:
    def __init__(self, case):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        self.git("init", "-q", "-b", "main")
        (self.path / "tests").mkdir()
        (self.path / "tests" / "__init__.py").write_text("")
        (self.path / "README").write_text("toy\n")
        (self.path / "tests" / "test_base.py").write_text(
            "import unittest\n\n\nclass B(unittest.TestCase):\n    def test_b(self):\n        pass\n")
        self.commit("base")
        self.git("tag", "base")
        case.addCleanup(self.tmp.cleanup)

    def git(self, *args):
        r = run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                 "-c", "commit.gpgsign=false", *args], self.path)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def write(self, name, content):
        p = self.path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)

    def guard(self, *extra):
        env = {**os.environ, "PYTHONPATH": str(self.path)}
        return subprocess.run([sys.executable, str(GUARD), "--repo", str(self.path), "--base", "base",
                               "--test-cmd", "python3 -m unittest discover -s tests -t . -p 'test_*.py'",
                               *extra], capture_output=True, text=True, env=env)

    def lint(self, *extra):
        return run([sys.executable, str(LINT), "--repo", str(self.path), "--base", "base", *extra], self.path)


class GuardTest(unittest.TestCase):
    def test_weak_test_leaves_hunk_unprotected_and_strong_test_protects(self):
        """Protects: a hunk only guarded by a test that cannot fail is UNPROTECTED (exit 1),
        while a hunk with a boundary-checking test is PROTECTED.

        Truth: toy sources written in this test; tier(10)/tier(9) expectations are hand-derived
        from the toy spec, and the verdicts are what a human reading the toy tests would give.
        """
        repo = ToyRepo(self)
        repo.write("toy_strong.py", STRONG_SRC)
        repo.write("toy_weak.py", WEAK_SRC)
        repo.write("tests/test_strong.py", STRONG_TEST)
        repo.write("tests/test_weak.py", WEAK_TEST)
        repo.commit("feat: toy")
        out = Path(repo.path) / "report.json"
        result = repo.guard("--json", str(out))
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        report = json.loads(out.read_text())
        status = {h["file"]: h for h in report["hunks"]}
        self.assertEqual(status["toy_weak.py"]["status"], "UNPROTECTED")
        self.assertEqual(status["toy_weak.py"]["killed"], 0)
        self.assertGreater(status["toy_weak.py"]["mutants"], 0)
        self.assertTrue(status["toy_weak.py"]["survivors"])
        self.assertEqual(status["toy_strong.py"]["status"], "PROTECTED")
        self.assertGreater(status["toy_strong.py"]["killed"], 0)
        names = {t["test"]: t["killed_a_mutant"] for t in report["changed_tests"]}
        self.assertTrue(names["TierTest.test_boundary"])
        self.assertFalse(names["ScaleTest.test_runs"])

    def test_allow_file_turns_unprotected_into_allowed(self):
        """Protects: an --allow entry with a reason downgrades UNPROTECTED to ALLOWED (exit 0).

        Truth: toy repo built in this test; the exit-code contract is stated in the tool's docstring.
        """
        repo = ToyRepo(self)
        repo.write("toy_weak.py", WEAK_SRC)
        repo.write("tests/test_weak.py", WEAK_TEST)
        repo.commit("feat: toy")
        allow = repo.path / "allow.txt"
        allow.write_text("toy_weak.py  # pure toy, no behaviour to pin\n")
        result = repo.guard("--allow", str(allow))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ALLOWED", result.stdout)

    def test_cpp_hunks_are_listed_not_mutated(self):
        """Protects: C++ hunks are reported as manual and never run a mutant by default.

        Truth: the requirement text for the tool (cpp needs a native rebuild); toy repo built here.
        """
        repo = ToyRepo(self)
        repo.write("runtime/x.cpp", "int f(int a) { return a > 3; }\n")
        repo.commit("feat: cpp")
        result = repo.guard()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("MANUAL: needs rebuild", result.stdout)


class LintTest(unittest.TestCase):
    def test_missing_headers_rejected_and_proper_header_accepted(self):
        """Protects: the lint exits 1 for a test with no Protects/Truth and 0 for a test that has both.

        Truth: toy test files written in this test; the required header lines come from the task spec.
        """
        repo = ToyRepo(self)
        repo.write("tests/test_bare.py", "import unittest\n\n\nclass T(unittest.TestCase):\n"
                   "    def test_a(self):\n        self.assertTrue(True)\n")
        repo.commit("test: bare")
        bad = repo.lint()
        self.assertEqual(bad.returncode, 1, bad.stdout)
        self.assertIn("missing or empty 'Protects:'", bad.stdout)
        self.assertIn("missing or empty 'Truth:'", bad.stdout)

        repo2 = ToyRepo(self)
        repo2.write("tests/test_good.py", STRONG_TEST.replace("from toy_strong import tier\n", "tier = len\n"))
        repo2.commit("test: good")
        good = repo2.lint()
        self.assertEqual(good.returncode, 0, good.stdout)

    def test_empty_value_fails_and_self_referential_truth_warns(self):
        """Protects: an empty Truth fails, and a Truth that only names the code under test warns.

        Truth: toy test files written in this test; the warning examples ("the converter", "the
        implementation") are quoted from the task spec.
        """
        repo = ToyRepo(self)
        body = ('import unittest\n\n\nclass T(unittest.TestCase):\n'
                '    def test_empty(self):\n        """Protects: x.\n\n        Truth:\n        """\n        pass\n\n'
                '    def test_self(self):\n        """Protects: y.\n\n        Truth: the converter output.\n        """\n        pass\n')
        repo.write("tests/test_h.py", body)
        repo.commit("test: h")
        r = repo.lint()
        self.assertEqual(r.returncode, 1)
        self.assertIn("[FAIL] tests/test_h.py::T.test_empty", r.stdout)
        self.assertIn("[WARN] tests/test_h.py::T.test_self", r.stdout)

    def test_gdscript_header_above_function_or_at_file_top(self):
        """Protects: GDScript headers are read from the comment block above the func or the file top.

        Truth: toy .gd files written here; header placement rules are from the task spec.
        """
        repo = ToyRepo(self)
        repo.write("tests/test_a.gd", "extends SceneTree\n\n## Protects: x.\n## Truth: original 2015 address table.\n"
                   "func test_a():\n\tpass\n")
        repo.write("tests/test_b.gd", "# Protects: file-wide.\n# Truth: hand-derived.\nextends SceneTree\n\n"
                   "func test_b():\n\tpass\n")
        repo.write("tests/test_c.gd", "extends SceneTree\n\nfunc test_c():\n\tpass\n")
        repo.commit("test: gd")
        r = repo.lint()
        self.assertEqual(r.returncode, 1)
        self.assertIn("[ok] tests/test_a.gd::test_a", r.stdout)
        self.assertIn("[ok] tests/test_b.gd::test_b", r.stdout)
        self.assertIn("[FAIL] tests/test_c.gd::test_c", r.stdout)


if __name__ == "__main__":
    unittest.main()
