#!/usr/bin/env python3
"""Require a Protects:/Truth: header on every test added or changed versus --base.

Python: the test method docstring (or its class docstring). GDScript: the
``##``/``#`` comment block directly above the test function, or the comment
block at the top of the file. Missing or empty lines fail; a Truth that only
points back at the code under test is a warning (``--strict`` fails on it).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    from tools import test_guard
except ImportError:  # run as a script: tools/ is sys.path[0]
    import test_guard

HEADER_RE = re.compile(r"^\s*(Protects|Truth):[ \t]*(.*)$")
OTHER_HEADER_RE = re.compile(r"^\s*[A-Z][A-Za-z ]{0,20}:\s")

STRONG = re.compile(r"fixture|original|2015|hand[- ]?(derived|computed|calculated|written)|address|consumer|"
                    r"recovered|binary|\.exe|0x[0-9a-f]+|spec|reader|captured|real |independent|known|literal|"
                    r"reference|disassembl|ghidra|byte", re.I)
SELF_REF = re.compile(r"\b(the )?(converter|implementation|function'?s? output|function|code under test|"
                      r"output|result|generated output|code|module|tool|its own)\b", re.I)


def parse_headers(*blocks: str) -> dict[str, str]:
    """First non-empty value per header across blocks (earlier blocks win)."""
    found: dict[str, str] = {}
    for block in blocks:
        lines = block.splitlines()
        for i, line in enumerate(lines):
            m = HEADER_RE.match(line)
            if not m or m.group(1) in found and found[m.group(1)]:
                continue
            value = [m.group(2).strip()]
            for nxt in lines[i + 1:]:
                if not nxt.strip() or HEADER_RE.match(nxt) or OTHER_HEADER_RE.match(nxt):
                    break
                value.append(nxt.strip())
            found[m.group(1)] = " ".join(v for v in value if v).strip()
    return found


def check(fn: test_guard.TestFunc) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    h = parse_headers(fn.doc, fn.class_doc)
    for key in ("Protects", "Truth"):
        if not h.get(key):
            errors.append(f"missing or empty '{key}:'")
    truth = h.get("Truth", "")
    if truth and SELF_REF.search(truth) and not STRONG.search(truth):
        warnings.append("Truth only references the code under test; name an independent source")
    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--repo", default=".", type=Path)
    ap.add_argument("--strict", action="store_true", help="treat warnings as failures")
    ap.add_argument("--json", type=Path, dest="json_out")
    args = ap.parse_args(argv)
    repo = Path(test_guard.git(args.repo.resolve(), "rev-parse", "--show-toplevel").strip())
    results = []
    for fn in test_guard.changed_test_functions(repo, args.base, args.head):
        errors, warnings = check(fn)
        results.append({"file": fn.path, "test": fn.qualname, "lines": [fn.start, fn.end],
                        "errors": errors, "warnings": warnings})
    bad = [r for r in results if r["errors"] or (args.strict and r["warnings"])]
    for r in results:
        status = "FAIL" if r["errors"] else ("WARN" if r["warnings"] else "ok")
        print(f"[{status}] {r['file']}::{r['test']}")
        for msg in r["errors"] + r["warnings"]:
            print(f"      {msg}")
    print(f"{len(results)} test(s) checked, {len(bad)} failing, "
          f"{sum(1 for r in results if r['warnings'])} with warnings")
    if args.json_out:
        args.json_out.write_text(json.dumps(results, indent=2) + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
