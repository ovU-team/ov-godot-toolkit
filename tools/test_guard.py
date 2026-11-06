#!/usr/bin/env python3
"""Diff-scoped mutation check: is each changed source hunk guarded by a test?

Changed lines of non-test Python/GDScript sources between ``--base`` and
``--head`` are mutated one textual mutant at a time inside an isolated copy of
the head revision (``git archive`` into a temp dir; the checked-out worktree is
never written). A mutant is killed when the test command fails. A hunk window
with mutants but no kills is UNPROTECTED and makes the exit code nonzero unless
listed in the ``--allow`` file with a reason.

Allow file: one entry per line, ``path[:first-last]  # reason`` (reason
required, ``#`` lines and blank lines ignored).
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

SOURCE_EXTS = {".py": "py", ".gd": "gd"}
CPP_EXTS = {".cpp", ".hpp", ".cc", ".h"}
ALL_EXTS = {**SOURCE_EXTS, **{e: "cpp" for e in CPP_EXTS}}
DEFAULT_TEST_CMD = "python3 -m unittest discover -s tests -t . -p 'test_*.py'"


# ---------------------------------------------------------------- git helpers

def git(repo: Path, *args: str, check: bool = True) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def is_test_path(path: str) -> bool:
    return path.split("/")[0] == "tests" or "/tests/" in path


def changed_hunks(repo: Path, base: str, head: str) -> dict[str, list[tuple[int, int]]]:
    """Added/modified line ranges (new side, 1-based inclusive) per path."""
    merge_base = git(repo, "merge-base", base, head, check=False).strip() or base
    diff = git(repo, "diff", "-U0", "--no-renames", "--diff-filter=AM", merge_base, head)
    out: dict[str, list[tuple[int, int]]] = {}
    path = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@") and path:
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", line)
            start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            if count > 0:
                out.setdefault(path, []).append((start, start + count - 1))
    return out


def file_at(repo: Path, rev: str, path: str) -> str:
    return git(repo, "show", f"{rev}:{path}")


# ------------------------------------------------- test function discovery

@dataclass
class TestFunc:
    path: str
    name: str
    qualname: str
    start: int
    end: int
    doc: str          # header text that applies to this function (docstring / comments)
    class_doc: str = ""  # class docstring (python) or file header comment (gdscript)


def _gd_comment_block(lines: list[str], idx: int) -> str:
    """Comment lines directly above line index idx, skipping annotation lines."""
    j = idx - 1
    while j >= 0 and lines[j].lstrip().startswith("@"):
        j -= 1
    block = []
    while j >= 0 and lines[j].lstrip().startswith("#"):
        block.append(re.sub(r"^\s*#+\s?", "", lines[j]))
        j -= 1
    return "\n".join(reversed(block))


def _gd_file_header(lines: list[str]) -> str:
    block = []
    for line in lines:
        s = line.strip()
        if s.startswith("#"):
            block.append(re.sub(r"^\s*#+\s?", "", line))
        elif s == "" or s.startswith(("extends", "class_name", "@tool")):
            continue
        else:
            break
    return "\n".join(block)


def find_test_functions(path: str, text: str) -> list[TestFunc]:
    funcs: list[TestFunc] = []
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return funcs

        def visit(node, cls: ast.ClassDef | None):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.ClassDef):
                    visit(child, child)
                elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if child.name.startswith("test"):
                        q = f"{cls.name}.{child.name}" if cls else child.name
                        funcs.append(TestFunc(path, child.name, q, child.lineno, child.end_lineno or child.lineno,
                                              ast.get_docstring(child) or "",
                                              (ast.get_docstring(cls) or "") if cls else ""))
        visit(tree, None)
    elif path.endswith(".gd"):
        lines = text.splitlines()
        header = _gd_file_header(lines)
        starts = [i for i, l in enumerate(lines) if re.match(r"(static\s+)?func\s+\w+", l)]
        for i in starts:
            m = re.match(r"(?:static\s+)?func\s+(test\w*)\s*\(", lines[i])
            if not m:
                continue
            nxt = next((k for k in range(i + 1, len(lines))
                        if re.match(r"(static\s+)?func\s|class\s|@", lines[k])), len(lines))
            end = nxt
            while end > i + 1 and (lines[end - 1].strip() == "" or lines[end - 1].lstrip().startswith("#")):
                end -= 1
            funcs.append(TestFunc(path, m.group(1), m.group(1), i + 1, end,
                                  _gd_comment_block(lines, i), header))
    return funcs


def changed_test_functions(repo: Path, base: str, head: str) -> list[TestFunc]:
    out = []
    for path, ranges in changed_hunks(repo, base, head).items():
        if not is_test_path(path) or not path.endswith((".py", ".gd")):
            continue
        for fn in find_test_functions(path, file_at(repo, head, path)):
            if any(a <= fn.end and b >= fn.start for a, b in ranges):
                out.append(fn)
    return out


# ------------------------------------------------------------- masking/lexing

def mask_lines(lines: list[str]) -> tuple[list[str], list[int]]:
    """Blank out strings and comments (same length) and give bracket depth at each line start."""
    masked, depths = [], []
    depth = 0
    triple = None
    for line in lines:
        depths.append(depth)
        out = []
        i = 0
        quote = None
        while i < len(line):
            c = line[i]
            if triple:
                if line.startswith(triple, i):
                    out.append(triple)
                    i += 3
                    triple = None
                else:
                    out.append("x")
                    i += 1
                continue
            if quote:
                if c == "\\" and i + 1 < len(line):
                    out.append("xx")
                    i += 2
                    continue
                if c == quote:
                    quote = None
                    out.append(c)
                else:
                    out.append("x")
                i += 1
                continue
            if c == "#":
                out.append(" " * (len(line) - i))
                break
            if line.startswith('"""', i) or line.startswith("'''", i):
                triple = line[i:i + 3]
                out.append(triple)
                i += 3
                continue
            if c in "\"'":
                quote = c
                out.append(c)
                i += 1
                continue
            if c in "([{":
                depth += 1
            elif c in ")]}":
                depth = max(0, depth - 1)
            out.append(c)
            i += 1
        masked.append("".join(out))
    return masked, depths


# ------------------------------------------------------------------ mutation

@dataclass
class Mutant:
    path: str
    line: int
    kind: str
    old: str
    new: str   # full replacement line text

    def diff(self) -> str:
        return f"{self.path}:{self.line}\n- {self.old.strip()}\n+ {self.new.strip()}"


KW_NO_DELETE = re.compile(r"^(def|class|if|elif|else|for|while|try|except|finally|with|import|from|match|case|"
                          r"func|var|const|signal|extends|class_name|enum|static|pass|break|continue|@)\b|^@")


def _sub_at(line: str, start: int, end: int, repl: str) -> str:
    return line[:start] + repl + line[end:]


def line_mutations(lang: str, line: str, masked: str, depth0: int) -> list[tuple[str, str]]:
    """(kind, mutated_line) candidates for one source line."""
    out: list[tuple[str, str]] = []
    stripped = masked.strip()
    if not stripped or stripped.startswith(('"', "'")):
        return out
    flips = [(r"==", "!="), (r"!=", "=="), (r"<=", ">"), (r">=", "<"),
             (r"(?<![<>=!\-])<(?![<=])", ">="), (r"(?<![<>=!\-])>(?![>=])", "<=")]
    for pat, repl in flips:
        for m in re.finditer(pat, masked):
            out.append(("cmp", _sub_at(line, m.start(), m.end(), repl)))
            break
    for m in re.finditer(r"\band\b", masked):
        out.append(("andor", _sub_at(line, m.start(), m.end(), "or")))
        break
    for m in re.finditer(r"\bor\b", masked):
        out.append(("andor", _sub_at(line, m.start(), m.end(), "and")))
        break
    if lang in ("gd", "cpp"):
        for a, b in (("&&", "||"), ("||", "&&")):
            i = masked.find(a)
            if i >= 0:
                out.append(("andor", _sub_at(line, i, i + 2, b)))
    m = re.match(r"^(\s*)(if|elif|while)\s+(.*\S)\s*:\s*$", masked)
    if m and depth0 == 0:
        cond = line[m.start(3):m.end(3)]
        out.append(("negate", _sub_at(line, m.start(3), m.end(3), f"not ({cond})")))
    swaps = {"True": "False", "False": "True"} if lang == "py" else {"true": "false", "false": "true"}
    for m in re.finditer(r"\b(" + "|".join(swaps) + r")\b", masked):
        out.append(("bool", _sub_at(line, m.start(), m.end(), swaps[m.group(1)])))
        break
    m = re.match(r"^(\s*)return\s+(\S.*)$", masked)
    if m and lang != "cpp" and depth0 == 0 and masked.count("(") + masked.count("[") + masked.count("{") == \
            masked.count(")") + masked.count("]") + masked.count("}"):
        none = "None" if lang == "py" else "null"
        if m.group(2).strip() != none:
            out.append(("return", f"{m.group(1)}return {none}"))
    for m in re.finditer(r"(?<![\w.])(\d+\.\d+|\d+)(?![\w.])", masked):
        tok = line[m.start():m.end()]
        if "." in tok:
            if float(tok) != 0.0:
                out.append(("num", _sub_at(line, m.start(), m.end(), "-" + tok)))
        else:
            n = int(tok)
            out.append(("num", _sub_at(line, m.start(), m.end(), str(n + 1))))
            if n > 0:
                out.append(("num", _sub_at(line, m.start(), m.end(), str(n - 1))))
        break
    s = stripped
    if (depth0 == 0 and not s.endswith((":", ",", "\\", "(", "[", "{")) and not KW_NO_DELETE.match(s)
            and masked.count("(") + masked.count("[") + masked.count("{")
            == masked.count(")") + masked.count("]") + masked.count("}")):
        indent = line[:len(line) - len(line.lstrip())]
        if lang == "cpp":
            if s.endswith(";") and not s.startswith(("return", "break", "continue", "using", "typedef")):
                out.append(("delete", f"{indent};"))
        else:
            out.append(("delete", f"{indent}pass"))
    # Stable de-duplication.
    seen, uniq = set(), []
    for kind, new in out:
        if new != line and new not in seen:
            seen.add(new)
            uniq.append((kind, new))
    return uniq


def hunk_windows(ranges: list[tuple[int, int]], size: int) -> list[tuple[int, int]]:
    out = []
    for a, b in ranges:
        while a <= b:
            out.append((a, min(b, a + size - 1)))
            a += size
    return out


def generate_mutants(path: str, text: str, a: int, b: int, limit: int) -> tuple[list[Mutant], int]:
    """Up to ``limit`` mutants for lines a..b, spread across the window. Returns (mutants, candidates)."""
    lang = ALL_EXTS[Path(path).suffix]
    lines = text.splitlines()
    masked, depths = mask_lines(lines)
    stmt_lines = None
    if lang == "py":
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return [], 0
        stmt_lines = {n.lineno for n in ast.walk(tree)
                      if isinstance(n, ast.stmt) and not isinstance(n, (ast.Import, ast.ImportFrom))}
    per_line: list[list[Mutant]] = []
    for ln in range(a, b + 1):
        idx = ln - 1
        if idx >= len(lines):
            break
        cands = []
        for kind, new in line_mutations(lang, lines[idx], masked[idx], depths[idx]):
            if kind in ("delete", "return", "negate") and stmt_lines is not None and ln not in stmt_lines:
                continue
            candidate = lines[:idx] + [new] + lines[idx + 1:]
            if lang == "py":
                try:
                    ast.parse("\n".join(candidate) + "\n")
                except (SyntaxError, ValueError):
                    continue
            cands.append(Mutant(path, ln, kind, lines[idx], new))
        if cands:
            per_line.append(cands)
    total = sum(len(c) for c in per_line)
    chosen: list[Mutant] = []
    rnd = 0
    while len(chosen) < limit and any(rnd < len(c) for c in per_line):
        for c in per_line:
            if rnd < len(c) and len(chosen) < limit:
                chosen.append(c[rnd])
        rnd += 1
    return sorted(chosen, key=lambda m: m.line), total


def apply_mutant(text: str, m: Mutant) -> str:
    lines = text.split("\n")
    lines[m.line - 1] = m.new
    return "\n".join(lines)


# ------------------------------------------------------------------- running

@dataclass
class RunResult:
    killed: bool
    status: str       # killed | survived | timeout | error
    failed_tests: list[str] = field(default_factory=list)
    seconds: float = 0.0


FAIL_RE = re.compile(r"^(?:FAIL|ERROR): (\w+) \(([\w.]+)\)", re.M)


def run_cmd(cmd: list[str] | str, cwd: Path, timeout: int, shell: bool = False) -> tuple[int, str, bool]:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        r = subprocess.run(cmd, cwd=cwd, shell=shell, capture_output=True, text=True, timeout=timeout, env=env)
        return r.returncode, r.stdout + r.stderr, False
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"")
        out = out.decode(errors="replace") if isinstance(out, bytes) else out
        return 124, out, True


def parse_allow(path: Path | None) -> list[tuple[str, int, int, str]]:
    entries = []
    if not path:
        return entries
    for n, raw in enumerate(path.read_text().splitlines(), 1):
        raw = raw.strip()
        if not raw or raw.startswith("#"):
            continue
        spec, _, reason = raw.partition("#")
        if not reason.strip():
            raise SystemExit(f"{path}:{n}: allow entry needs a '# reason'")
        spec = spec.strip()
        m = re.match(r"^(.*?):(\d+)-(\d+)$", spec)
        if m:
            entries.append((m.group(1), int(m.group(2)), int(m.group(3)), reason.strip()))
        else:
            entries.append((spec, 0, 10 ** 9, reason.strip()))
    return entries


def allowed_reason(allow, path: str, a: int, b: int) -> str | None:
    for p, lo, hi, reason in allow:
        if p == path and a <= hi and b >= lo:
            return reason
    return None


def module_of(path: str) -> str:
    return path[:-3].replace("/", ".")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="base revision; the merge-base with --head is used")
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--repo", default=".", type=Path)
    ap.add_argument("--test-cmd", default=DEFAULT_TEST_CMD, help="shell command run in the isolated copy")
    ap.add_argument("--changed-tests-only", action="store_true",
                    help="replace the default test command with unittest over the test modules changed on the branch")
    ap.add_argument("--godot-test", action="append", default=[], metavar="RES_SCRIPT",
                    help="res:// GDScript test run via tools/native/run_fixture.py for .gd mutants (repeatable)")
    ap.add_argument("--godot-bin", default="godot")
    ap.add_argument("--godot-marker", help="completion marker passed to run_fixture.py")
    ap.add_argument("--overlay", action="append", default=[], type=Path,
                    help="directory copied over the isolated copy before running (e.g. a staged project/addon)")
    ap.add_argument("--cpp-build-cmd")
    ap.add_argument("--cpp-test-cmd")
    ap.add_argument("--max-mutants-per-hunk", type=int, default=4)
    ap.add_argument("--hunk-lines", type=int, default=40, help="split larger hunks into windows of this many lines")
    ap.add_argument("--timeout", type=int, default=300, help="seconds per test run (a timeout counts as killed)")
    ap.add_argument("--max-runtime", type=int, default=0, help="stop starting new mutants after this many seconds")
    ap.add_argument("--allow", type=Path)
    ap.add_argument("--json", type=Path, dest="json_out")
    args = ap.parse_args(argv)

    repo = Path(git(args.repo.resolve(), "rev-parse", "--show-toplevel").strip())
    allow = parse_allow(args.allow)
    hunks = changed_hunks(repo, args.base, args.head)
    test_funcs = changed_test_functions(repo, args.base, args.head)
    changed_test_files = sorted(p for p in hunks if is_test_path(p))

    test_cmd = args.test_cmd
    if args.changed_tests_only:
        mods = [module_of(p) for p in changed_test_files if p.endswith(".py")]
        if not mods:
            print("--changed-tests-only: no Python test modules changed; falling back to the full command",
                  file=sys.stderr)
        else:
            test_cmd = "python3 -m unittest " + " ".join(mods)

    work = Path(tempfile.mkdtemp(prefix="test-guard-"))
    root = work / "copy"
    root.mkdir()
    started = time.time()
    try:
        archive = subprocess.run(["git", "-C", str(repo), "archive", args.head], capture_output=True)
        if archive.returncode:
            raise SystemExit("git archive failed: " + archive.stderr.decode())
        subprocess.run(["tar", "-x", "-C", str(root)], input=archive.stdout, check=True)
        for ov in args.overlay:
            shutil.copytree(ov, root, dirs_exist_ok=True)

        def py_run(cmd) -> RunResult:
            t = time.time()
            code, out, timed_out = run_cmd(cmd, root, args.timeout, shell=isinstance(cmd, str))
            failed = [f"{m.group(2)}" for m in FAIL_RE.finditer(out)]
            status = "timeout" if timed_out else ("killed" if code else "survived")
            return RunResult(code != 0, status, failed, time.time() - t)

        def gd_cmd() -> list[list[str]]:
            cmds = []
            for i, script in enumerate(args.godot_test):
                c = [sys.executable, "tools/native/run_fixture.py", "--godot", args.godot_bin,
                     "--project", str(root), "--script", script, "--log", str(work / f"godot{i}.log")]
                if args.godot_marker:
                    c += ["--marker", args.godot_marker]
                cmds.append(c)
            return cmds

        def gd_run() -> RunResult:
            t = time.time()
            for c in gd_cmd():
                code, out, timed_out = run_cmd(c, root, args.timeout)
                if code:
                    return RunResult(True, "timeout" if timed_out else "killed", [], time.time() - t)
            return RunResult(False, "survived", [], time.time() - t)

        def cpp_run_one() -> RunResult:
            t = time.time()
            code, out, timed_out = run_cmd(args.cpp_build_cmd, root, args.timeout, shell=True)
            if code:  # a mutant that does not build is not a test kill
                return RunResult(False, "error", [], time.time() - t)
            code, out, timed_out = run_cmd(args.cpp_test_cmd, root, args.timeout, shell=True)
            return RunResult(code != 0, "timeout" if timed_out else ("killed" if code else "survived"), [],
                             time.time() - t)

        baseline = py_run(test_cmd)
        if baseline.killed:
            print(f"baseline test command fails on {args.head}; fix it before mutating:\n  {test_cmd}",
                  file=sys.stderr)
            return 2
        baseline_gd = gd_run() if args.godot_test else None
        if baseline_gd and baseline_gd.killed:
            print("baseline Godot test fails; see --godot-test / --overlay in the README", file=sys.stderr)
            return 2

        report_hunks = []
        ignored = []
        for path in sorted(hunks):
            ext = Path(path).suffix
            if is_test_path(path):
                continue
            cpp_run = bool(args.cpp_build_cmd and args.cpp_test_cmd)
            if ext in CPP_EXTS and not cpp_run:
                for a, b in hunks[path]:
                    entry = {"file": path, "lines": [a, b], "kind": "cpp", "mutants": 0, "killed": 0,
                             "survivors": [], "status": "MANUAL: needs rebuild"}
                    report_hunks.append(entry)
                continue
            if ext not in ALL_EXTS:
                ignored.append(path)
                continue
            text = file_at(repo, args.head, path)
            for a, b in hunk_windows(hunks[path], args.hunk_lines):
                mutants, cands = generate_mutants(path, text, a, b, args.max_mutants_per_hunk)
                entry = {"file": path, "lines": [a, b], "kind": ALL_EXTS[ext], "candidates": cands,
                         "mutants": 0, "killed": 0, "survivors": [], "killed_by": []}
                is_gd = ext == ".gd"
                if is_gd and not args.godot_test:
                    entry["status"] = "MANUAL: no --godot-test given"
                    report_hunks.append(entry)
                    continue
                if not mutants:
                    entry["status"] = "NO-MUTANTS"
                    report_hunks.append(entry)
                    continue
                target = root / path
                for m in mutants:
                    if args.max_runtime and time.time() - started > args.max_runtime:
                        entry.setdefault("skipped", 0)
                        entry["skipped"] += 1
                        continue
                    target.write_text(apply_mutant(text, m))
                    try:
                        res = gd_run() if is_gd else (cpp_run_one() if ext in CPP_EXTS else py_run(test_cmd))
                    finally:
                        target.write_text(text)
                    if res.status == "error":  # mutant did not build: neither killed nor survived
                        continue
                    entry["mutants"] += 1
                    if res.killed:
                        entry["killed"] += 1
                        entry["killed_by"].extend(res.failed_tests)
                    else:
                        entry["survivors"].append({"kind": m.kind, "line": m.line, "diff": m.diff()})
                entry["killed_by"] = sorted(set(entry["killed_by"]))
                if entry["mutants"] == 0:
                    entry["status"] = "SKIPPED (time budget)"
                elif entry["killed"]:
                    entry["status"] = "PROTECTED"
                else:
                    reason = allowed_reason(allow, path, a, b)
                    entry["status"] = "ALLOWED" if reason else "UNPROTECTED"
                    if reason:
                        entry["allow_reason"] = reason
                report_hunks.append(entry)

        killers = {k for h in report_hunks for k in h.get("killed_by", [])}
        tests_report = []
        for fn in test_funcs:
            mod = module_of(fn.path)
            hit = fn.path.endswith(".py") and any(k.startswith(mod + ".") and k.endswith("." + fn.name) for k in killers)
            tests_report.append({"file": fn.path, "test": fn.qualname, "lines": [fn.start, fn.end],
                                 "killed_a_mutant": hit if fn.path.endswith(".py") else None})
    finally:
        shutil.rmtree(work, ignore_errors=True)

    summary = {"base": args.base, "head": args.head, "test_cmd": test_cmd, "hunks": report_hunks,
               "changed_tests": tests_report, "ignored_files": ignored,
               "seconds": round(time.time() - started, 1)}
    if args.json_out:
        args.json_out.write_text(json.dumps(summary, indent=2) + "\n")
    print_summary(summary)
    return 1 if any(h["status"] == "UNPROTECTED" for h in report_hunks) else 0


def print_summary(s: dict) -> None:
    print(f"test-guard {s['base']}..{s['head']}  ({s['seconds']}s)  test cmd: {s['test_cmd']}")
    counts: dict[str, int] = {}
    for h in s["hunks"]:
        key = h["status"].split(":")[0].split(" (")[0]
        counts[key] = counts.get(key, 0) + 1
        print(f"  [{h['status']}] {h['file']}:{h['lines'][0]}-{h['lines'][1]}  "
              f"mutants={h['mutants']} killed={h['killed']}")
        if h["status"] in ("UNPROTECTED", "ALLOWED") or h["survivors"]:
            for sv in h["survivors"]:
                print("      survivor (" + sv["kind"] + "): " + sv["diff"].replace("\n", "\n        "))
        if h.get("allow_reason"):
            print(f"      allowed: {h['allow_reason']}")
    print("hunk totals: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if s["changed_tests"]:
        print("tests added/changed on the branch:")
        for t in s["changed_tests"]:
            flag = {True: "killed a mutant", False: "killed no mutant", None: "n/a"}[t["killed_a_mutant"]]
            print(f"  {t['file']}::{t['test']}  ({flag})")
    if s["ignored_files"]:
        print("ignored (not py/gd/cpp): " + ", ".join(s["ignored_files"]))


if __name__ == "__main__":
    raise SystemExit(main())
