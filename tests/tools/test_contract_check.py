"""Tests for tools/contract_check.py on hand-written fixture trees in a temp directory."""
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import contract_check  # noqa: E402

CHECKER = ROOT / "tools" / "contract_check.py"


class ContractCheckTest(unittest.TestCase):
    """Each test writes a fixture file and reads the checker's findings back."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def write(self, rel, text):
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text), encoding="utf-8")
        return p

    def findings(self):
        found, errors = contract_check.run_checks([str(self.dir)])
        self.assertEqual(errors, [])
        return {(f.kind, f.name): f.documented for f in found}

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(CHECKER), *args], capture_output=True, text=True, cwd=self.dir)

    # ---- C++

    def test_cpp_class_and_public_method_need_doxygen(self):
        """Protects: C++ classes and public methods without a Doxygen comment directly above are reported.
        Truth: Doxygen's rule, hand-written fixture: `/** */` or `///` on the line above documents the
        declaration; a plain `//` or `/* */` does not."""
        self.write("a.hpp", """\
            /** @brief A documented class. */
            class Good {
            public:
                /// Documented method.
                void ok();
                // plain comment is not a contract
                void bad();
                /** Documented with a block. */
                int ok2(int x);
                int bad2(int x);
            };
            class Bad {
            };
            struct SBad { void m(int a); };
            """)
        f = self.findings()
        self.assertEqual(f[("class", "Good")], True)
        self.assertEqual(f[("method", "Good::ok")], True)
        self.assertEqual(f[("method", "Good::ok2")], True)
        self.assertEqual(f[("method", "Good::bad")], False)
        self.assertEqual(f[("method", "Good::bad2")], False)
        self.assertEqual(f[("class", "Bad")], False)
        self.assertEqual(f[("class", "SBad")], False)
        self.assertEqual(f[("method", "SBad::m")], False)  # struct members are public by default

    def test_cpp_skips_private_boilerplate_and_trivial_ctors(self):
        """Protects: private/protected sections, GDCLASS, _bind_methods, parameterless ctors/dtors,
        deleted functions and data members are not demanded.
        Truth: the packet's skip list, applied to a hand-written class."""
        self.write("a.hpp", """\
            /** Doc. */
            class K : public Node {
                GDCLASS(K, Node)
            private:
                void hidden();
            protected:
                static void _bind_methods();
            public:
                K();
                ~K();
                K(const K &) = delete;
                int data_member = compute(3);
                static void _bind_methods();
                explicit K(int seed);
                void shown(int a);
            };
            """)
        f = self.findings()
        self.assertEqual(sorted(n for (_, n) in f), ["K", "K::K", "K::shown"])
        self.assertEqual(f[("method", "K::K")], False)  # constructor with a parameter needs a contract

    def test_cpp_ignores_function_bodies_comments_and_strings(self):
        """Protects: braces and `public:` text inside bodies, comments or strings do not corrupt scoping.
        Truth: hand-written fixture; only `Real::after` is a public declaration after the tricky body."""
        self.write("a.hpp", """\
            /** Doc. */
            class Real {
            public:
                /** Doc. */
                void body() { if (x) { y(); } const char *s = "}"; /* } */ }
                void after(int a);
            };
            """)
        f = self.findings()
        self.assertEqual(f[("method", "Real::body")], True)
        self.assertEqual(f[("method", "Real::after")], False)

    def test_cpp_override_and_final_methods_are_exempt(self):
        """Protects: methods declared override or final are not demanded, plain virtuals still are.
        Truth: Doxygen INHERIT_DOCS copies the base class documentation to overrides (the maintainer-approved
        convention), hand-written fixture."""
        self.write("a.hpp", """\
            /** Doc. */
            class D : public B {
            public:
                void over(int a) override;
                int fin(int a) const final;
                void body(int a) override { work(); }
                virtual void plain(int a);
            };
            """)
        f = self.findings()
        self.assertEqual(sorted(n for (k, n) in f if k == "method"), ["D::plain"])

    # ---- GDScript

    def test_gdscript_members_need_double_hash_block(self):
        """Protects: class_name scripts need `##` above each public func, signal, const and var.
        Truth: Godot's documentation-comment rule (`##` block directly above the member), hand-written fixture."""
        self.write("a.gd", """\
            class_name Good
            extends Node
            ## Script contract.

            ## Documented signal.
            signal done
            signal undone

            ## Documented constant.
            const A = 1
            const B = 2

            ## Documented var.
            @export var v := 1
            var w := 2

            ## Documented func.
            func ok(a, b):
                var local = 1

            func bad():
                pass
            """)
        f = self.findings()
        self.assertEqual(f[("class", "Good")], True)
        self.assertEqual(f[("signal", "Good.done")], True)
        self.assertEqual(f[("signal", "Good.undone")], False)
        self.assertEqual(f[("constant", "Good.A")], True)
        self.assertEqual(f[("constant", "Good.B")], False)
        self.assertEqual(f[("variable", "Good.v")], True)
        self.assertEqual(f[("variable", "Good.w")], False)
        self.assertEqual(f[("function", "Good.ok")], True)
        self.assertEqual(f[("function", "Good.bad")], False)
        self.assertNotIn(("variable", "Good.local"), f)

    def test_gdscript_class_block_must_follow_header(self):
        """Protects: a `##` block elsewhere does not document the class; underscore names and scripts
        without class_name are skipped; inner classes need their own block.
        Truth: Godot places the script contract right after extends/class_name; hand-written fixture."""
        self.write("a.gd", """\
            ## Not after the header.
            class_name Bad
            extends Node

            var x
            func _private():
                pass
            var _hidden
            class Inner:
                ## Inner contract.
                ## @brief more

                func m():
                    pass
            class Plain:
                func n():
                    pass
            """)
        self.write("b.gd", "extends Node\nfunc f():\n\tpass\n")
        f = self.findings()
        self.assertEqual(f[("class", "Bad")], False)
        self.assertEqual(f[("class", "Bad.Inner")], True)
        self.assertEqual(f[("class", "Bad.Plain")], False)
        self.assertEqual(f[("function", "Bad.Inner.m")], False)
        self.assertEqual(f[("function", "Bad.Plain.n")], False)
        names = {n for (_, n) in f}
        self.assertNotIn("Bad._private", names)
        self.assertNotIn("Bad._hidden", names)
        found, _ = contract_check.run_checks([str(self.dir)])
        self.assertEqual([x for x in found if x.path.endswith("b.gd")], [])  # no class_name: skipped

    # ---- Python

    def test_python_public_names_need_docstrings(self):
        """Protects: public classes, functions and methods need docstrings; underscore names do not.
        Truth: PEP 257 (docstring is the first statement of the body), hand-written fixture."""
        self.write("m.py", '''\
            class Good:
                """Doc."""
                def ok(self):
                    """Doc."""
                def bad(self):
                    pass
                def _private(self):
                    pass
            class Bad:
                pass
            def func_ok():
                """Doc."""
            def func_bad():
                # a comment is not a docstring
                pass
            def _hidden():
                pass
            ''')
        f = self.findings()
        self.assertEqual(f[("class", "Good")], True)
        self.assertEqual(f[("method", "Good.ok")], True)
        self.assertEqual(f[("method", "Good.bad")], False)
        self.assertEqual(f[("class", "Bad")], False)
        self.assertEqual(f[("function", "func_ok")], True)
        self.assertEqual(f[("function", "func_bad")], False)
        self.assertEqual(len(f), 6)

    def test_python_tests_and_third_party_are_skipped(self):
        """Protects: test_*.py, tests/ and third_party/ are never inspected.
        Truth: the packet's skip rule; every fixture file below has an undocumented public function."""
        for rel in ("test_x.py", "tests/y.py", "third_party/z.py", "third_party/z.hpp", "w.py"):
            self.write(rel, "class C:\n    pass\n" if rel.endswith(".py") else "class C {};\n")
        f = contract_check.run_checks([str(self.dir)])[0]
        self.assertEqual([x.path.split(os.sep)[-1] for x in f], ["w.py"])

    # ---- Baseline and output

    def test_baseline_suppresses_listed_miss_only(self):
        """Protects: exit status is 1 for a miss absent from the baseline and 0 when every miss is listed.
        Truth: the packet's rule (`path:kind:name`, no line numbers), checked on a two-miss fixture."""
        self.write("m.py", "def a():\n    pass\n\n\ndef b():\n    pass\n")
        r = self.run_cli(".")
        self.assertEqual(r.returncode, 1)
        self.assertIn("m.py:1: function a", r.stdout)
        self.assertIn("python: checked=2 missing=2", r.stdout)
        (self.dir / "base.txt").write_text("m.py:function:a\n", encoding="utf-8")
        r = self.run_cli("--baseline", "base.txt", ".")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("function a", r.stdout)
        self.assertIn("m.py:5: function b", r.stdout)
        (self.dir / "base.txt").write_text("m.py:function:a\nm.py:function:b\n", encoding="utf-8")
        r = self.run_cli("--baseline", "base.txt", ".")
        self.assertEqual(r.returncode, 0)
        self.assertIn("baselined=2 new=0", r.stdout)

    def test_baseline_survives_line_moves_and_write_baseline_round_trips(self):
        """Protects: baseline keys carry no line numbers and --write-baseline records the whole missing set.
        Truth: hand-written fixture; the file is shifted by two lines after the baseline is written."""
        self.write("m.py", "def a():\n    pass\n")
        r = self.run_cli("--write-baseline", "base.txt", ".")
        self.assertEqual(r.returncode, 0)
        self.assertIn("m.py:function:a", (self.dir / "base.txt").read_text(encoding="utf-8"))
        self.write("m.py", "\n\ndef a():\n    pass\n")
        self.assertEqual(self.run_cli("--baseline", "base.txt", ".").returncode, 0)

    def test_json_format(self):
        """Protects: --format json lists the same findings with a per-language summary.
        Truth: hand-written one-miss fixture."""
        import json
        self.write("m.py", "def a():\n    pass\n")
        data = json.loads(self.run_cli("--format", "json", ".").stdout)
        self.assertEqual(data["summary"]["python"]["missing"], 1)
        self.assertEqual(data["missing"][0]["name"], "a")

    def test_checker_passes_on_itself(self):
        """Protects: the checker carries its own contracts.
        Truth: the packet's requirement, judged by the checker on its own file (exit status 0)."""
        r = subprocess.run([sys.executable, str(CHECKER), str(CHECKER)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
