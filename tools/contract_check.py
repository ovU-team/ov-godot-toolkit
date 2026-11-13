#!/usr/bin/env python3
"""List every class and public API that lacks a contract comment.

Usage::

    python3 tools/contract_check.py [--format text|json] [--baseline FILE]
                                    [--write-baseline FILE] <root>...

Contract placement rules (the truth the checker enforces):

* C++ (``.h``, ``.hpp``): a Doxygen comment (``/** */``, ``/*! */``, ``///`` or
  ``//!``) ending on the line directly above a class or struct declared at
  namespace scope, and above each member function declaration or definition in
  a ``public:`` section of such a class. ``private:``/``protected:`` sections,
  ``GDCLASS``-style upper-case macros, ``_bind_methods``, deleted functions, functions declared ``override`` or
  ``final`` (Doxygen inherits the base documentation) and
  constructors or destructors without parameters are skipped. Nested types are
  not inspected.
* GDScript (``.gd``): only scripts that declare ``class_name`` are inspected,
  together with their inner classes. The class needs a ``##`` block on the line
  directly after its ``extends``/``class_name`` header (inner classes: directly
  after ``class X:``). Class-level ``func``, ``signal``, ``const`` and ``var``
  declarations whose names do not start with an underscore need a ``##`` block
  directly above; annotation-only lines between the block and the declaration
  are transparent.
* Python (``.py``): public (non-underscore) classes, functions and methods of
  public classes need a docstring (PEP 257). ``test_*.py`` and ``tests/`` are
  skipped. Property setters, deleters and ``overload`` stubs are skipped.

Files under ``third_party``, ``build``, ``.git``, ``.godot``, ``.worktrees``,
``node_modules`` and ``__pycache__`` are never visited.

Output paths are the root as given on the command line joined to the relative
file path, made relative to the working directory when they lie under it. A
baseline is a file of ``path:kind:name`` lines (``#`` comments allowed); a
missing contract listed there does not fail the run, so the baseline can only
shrink. Exit status is 1 when any missing contract is not in the baseline.

Cost: every file is read once and scanned in O(n) time and memory in its
character count n; the whole run is O(total characters) plus O(M log M) to sort
the M findings.
"""
import argparse
import ast
import json
import os
import re
import sys
from dataclasses import dataclass

SKIP_DIRS = {"third_party", "build", ".git", ".godot", ".worktrees", "node_modules", "__pycache__"}
LANGUAGES = ("cpp", "gdscript", "python")
EXTENSIONS = {".h": "cpp", ".hpp": "cpp", ".gd": "gdscript", ".py": "python"}


@dataclass(frozen=True)
class Finding:
    """One class or API that needs a contract comment.

    Attributes:
        language: One of ``cpp``, ``gdscript``, ``python``.
        path: Display path (see the module contract).
        line: 1-based line of the declaration.
        kind: ``class``, ``method``, ``function``, ``signal``, ``constant`` or ``variable``.
        name: Qualified name, ``Outer::name`` in C++ and ``Outer.name`` elsewhere.
        documented: Whether a contract comment was found.
    """

    language: str
    path: str
    line: int
    kind: str
    name: str
    documented: bool

    def key(self):
        """Return the baseline key ``path:kind:name`` (no line number)."""
        return f"{self.path}:{self.kind}:{self.name}"


# ---------------------------------------------------------------- C++

def _blank_cpp(src):
    """Blank comments, strings and preprocessor lines of C++ source.

    Args:
        src: Raw source text.

    Returns:
        A pair ``(clean, doc_end)``: ``clean`` has the same length and line
        layout as ``src`` with every blanked character replaced by a space, and
        ``doc_end`` is the set of 1-based lines on which a Doxygen comment ends.
        O(len(src)).
    """
    out = list(src)
    doc_end = set()
    n = len(src)
    i = 0
    line = 1
    at_line_start = True

    def blank(a, b):
        for k in range(a, b):
            if out[k] != "\n":
                out[k] = " "

    while i < n:
        ch = src[i]
        if ch == "\n":
            line += 1
            at_line_start = True
            i += 1
            continue
        if ch in " \t\r":
            i += 1
            continue
        if at_line_start and ch == "#":
            j = i
            while j < n and src[j] != "\n":
                if src[j] == "\\" and j + 1 < n and src[j + 1] == "\n":
                    line += 1
                    j += 1
                j += 1
            blank(i, j)
            i = j
            continue
        at_line_start = False
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            if (src.startswith("///", i) and not src.startswith("////", i)) or src.startswith("//!", i):
                doc_end.add(line)
            blank(i, j)
            i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            is_doc = (src.startswith("/**", i) and not src.startswith("/**/", i)) or src.startswith("/*!", i)
            line += src.count("\n", i, j)
            if is_doc:
                doc_end.add(line)
            blank(i, j)
            i = j
        elif ch == '"':
            m = re.compile(r'R"([^()\\ ]{0,16})\(').match(src, i - 1) if i > 0 and src[i - 1] == "R" else None
            if m:
                end = src.find(")" + m.group(1) + '"', m.end())
                j = n if end < 0 else end + len(m.group(1)) + 2
            else:
                j = i + 1
                while j < n and src[j] != '"' and src[j] != "\n":
                    j += 2 if src[j] == "\\" else 1
                j = min(j + 1, n)
            line += src.count("\n", i, j)
            blank(i, j)
            i = j
        elif ch == "'" and not (i > 0 and src[i - 1].isalnum()):
            j = i + 1
            while j < n and src[j] != "'" and src[j] != "\n":
                j += 2 if src[j] == "\\" else 1
            j = min(j + 1, n)
            blank(i, j)
            i = j
        else:
            i += 1
    return "".join(out), doc_end


def _strip_template(text):
    """Remove leading ``template<...>`` clauses and ``[[attributes]]`` from a declaration."""
    text = re.sub(r"\[\[[^\]]*\]\]", " ", text).strip()
    while text.startswith("template"):
        k = text.find("<")
        if k < 0:
            break
        depth = 0
        j = k
        while j < len(text):
            depth += text[j] == "<"
            depth -= text[j] == ">"
            j += 1
            if depth == 0:
                break
        text = text[j:].strip()
    return text


def _class_name(header):
    """Return the class name of a ``class``/``struct`` header text, or None."""
    head = re.split(r"(?<!:):(?!:)", header, maxsplit=1)[0]
    words = [w for w in re.findall(r"[A-Za-z_]\w*", head) if w not in ("class", "struct", "final")]
    return words[-1] if words else None


def _member_function(text, class_name):
    """Classify a class-body statement as a function needing a contract.

    Args:
        text: Statement text with comments removed.
        class_name: Name of the enclosing class (to recognise constructors).

    Returns:
        The function name, or None when the statement is not a function that
        needs a contract (data member, typedef, macro, deleted function,
        parameterless constructor or destructor, ``_bind_methods``).
    """
    t = _strip_template(re.sub(r"\s+", " ", text).strip())
    t = re.sub(r"^(?:[A-Z_][A-Z0-9_]*\([^()]*\)\s*)+", "", t)
    if not t or "(" not in t:
        return None
    if re.match(r"(using|typedef|friend|static_assert|enum|struct|class|union|namespace)\b", t):
        return None
    m = re.search(r"operator\s*(?:\(\s*\)|[^\s(]+)", t)
    if m:
        name = re.sub(r"\s+", "", m.group(0))
        open_at = m.end()
    else:
        open_at = t.index("(")
        before = t[:open_at]
        if "=" in before:
            return None
        nm = re.search(r"(~?\w+)\s*$", before)
        if not nm:
            return None
        name = nm.group(1)
    if re.match(r"\s*[*&]", t[open_at + 1:]) and not m:
        return None
    if (re.match(r"[A-Z][A-Z0-9_]*$", name) and name != class_name) or name == "_bind_methods":
        return None
    if re.search(r"=\s*delete\b", t) or re.search(r"\)[^)]*\b(override|final)\b", t):
        return None
    depth = 0
    params = ""
    for j in range(open_at, len(t)):
        depth += t[j] == "("
        depth -= t[j] == ")"
        if depth == 0:
            params = t[open_at + 1:j]
            break
    if name in (class_name, "~" + str(class_name)) and params.strip() in ("", "void"):
        return None
    return name


def check_cpp(src, path):
    """Check one C++ header for missing Doxygen contracts.

    Args:
        src: Header text.
        path: Display path used in the findings.

    Returns:
        A list of `Finding`, documented and undocumented. O(len(src)).
    """
    clean, doc_end = _blank_cpp(src)
    findings = []
    # scope: [kind, access, name]; kind is ns, class or skip(type|func|other)
    scopes = [["ns", None, None]]
    stmt = []
    stmt_line = None
    line = 1
    paren = 0
    discard = False

    def record(kind, name, at):
        findings.append(Finding("cpp", path, at, kind, name, (at - 1) in doc_end))

    def member(text, at):
        cur = scopes[-1]
        if cur[0] == "class" and cur[1] == "public":
            fn = _member_function(text, cur[2])
            if fn:
                record("method", f"{cur[2]}::{fn}", at)

    for ch in clean:
        if ch == "\n":
            line += 1
        if paren > 0:
            stmt.append(ch)
            paren += ch == "("
            paren -= ch == ")"
            continue
        if ch == "(":
            paren += 1
        elif ch in ";{}":
            text = "".join(stmt).strip()
            cur = scopes[-1]
            if ch == ";":
                if discard:
                    discard = False
                elif text:
                    member(text, stmt_line)
            elif ch == "{":
                h = _strip_template(re.sub(r"\s+", " ", text))
                if cur[0] == "skip":
                    scopes.append(["skip", "other", None])
                elif re.match(r"namespace\b", h) or re.match(r"extern\s*$", h):
                    scopes.append(["ns", None, None])
                elif re.match(r"(class|struct)\b", h):
                    name = _class_name(h)
                    if cur[0] == "ns" and name:
                        record("class", name, stmt_line)
                        scopes.append(["class", "public" if h.startswith("struct") else "private", name])
                    else:
                        scopes.append(["skip", "type", None])
                elif re.match(r"(enum|union)\b", h):
                    scopes.append(["skip", "type", None])
                else:
                    member(text, stmt_line)
                    scopes.append(["skip", "func" if "(" in h else "type", None])
            else:
                if len(scopes) > 1:
                    popped = scopes.pop()
                    if popped[0] == "class" or popped[1] == "type":
                        discard = True
            stmt, stmt_line = [], None
            continue
        elif ch == ":" and re.fullmatch(r"(?:[A-Z_][A-Z0-9_]*\([^()]*\)\s*)*(public|private|protected)",
                                        "".join(stmt).strip()):
            scopes[-1][1] = "".join(stmt).split()[-1]
            stmt, stmt_line = [], None
            continue
        if not ch.isspace() and stmt_line is None:
            stmt_line = line
        stmt.append(ch)
    return findings


# ---------------------------------------------------------------- GDScript

def _gd_code(line, state):
    """Strip the comment and string contents from one GDScript line.

    Args:
        line: Physical line.
        state: Mutable dict with ``depth`` (open brackets) and ``triple``
            (the open triple-quote delimiter or None); updated in place.

    Returns:
        The code part of the line with string contents blanked. O(len(line)).
    """
    out = []
    i = 0
    n = len(line)
    while i < n:
        if state["triple"]:
            j = line.find(state["triple"], i)
            if j < 0:
                return "".join(out)
            i = j + 3
            state["triple"] = None
            continue
        ch = line[i]
        if ch == "#":
            break
        if line.startswith('"""', i) or line.startswith("'''", i):
            state["triple"] = line[i:i + 3]
            i += 3
            continue
        if ch in "\"'":
            j = i + 1
            while j < n and line[j] != ch:
                j += 2 if line[j] == "\\" else 1
            out.append('""')
            i = j + 1
            continue
        state["depth"] += ch in "([{"
        state["depth"] -= ch in ")]}"
        out.append(ch)
        i += 1
    return "".join(out)


_GD_DECLS = (
    ("function", re.compile(r"(?:static\s+)?func\s+(\w+)")),
    ("signal", re.compile(r"signal\s+(\w+)")),
    ("constant", re.compile(r"const\s+(\w+)")),
    ("variable", re.compile(r"(?:static\s+)?var\s+(\w+)")),
)


def check_gdscript(src, path):
    """Check one GDScript file for missing ``##`` contracts.

    Args:
        src: Script text.
        path: Display path used in the findings.

    Returns:
        A list of `Finding`; empty when the script has no ``class_name``.
        O(len(src)).
    """
    lines = src.splitlines()
    top = None
    for ln in lines:
        m = re.match(r"class_name\s+(\w+)", ln)
        if m:
            top = m.group(1)
            break
    if top is None:
        return []
    findings = []
    state = {"depth": 0, "triple": None}
    # stack entry: [header_indent, body_indent, name, checked]
    stack = [[-1, None, top, True]]
    doc = False
    members_seen = False
    header_end = None
    class_line = 1
    for idx, raw in enumerate(lines):
        in_continuation = state["depth"] > 0 or state["triple"] is not None
        stripped = raw.strip()
        code = _gd_code(raw, state)
        if in_continuation:
            continue
        if not stripped:
            doc = False
            continue
        if stripped.startswith("##"):
            doc = True
            continue
        if stripped.startswith("#"):
            doc = False
            continue
        indent = len(raw) - len(raw.lstrip())
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        cur = stack[-1]
        if cur[1] is None:
            cur[1] = indent
        if indent != cur[1]:
            doc = False
            continue
        body = code.strip()
        if re.fullmatch(r"@\w+(\(.*\))?", body):
            continue
        while True:
            m = re.match(r"@\w+(\([^)]*\))?\s*", body)
            if not m:
                break
            body = body[m.end():]
        qual = ".".join(e[2] for e in stack[1:]) if len(stack) > 1 else ""
        if len(stack) == 1 and re.match(r"(class_name|extends)\b", body) and not members_seen:
            header_end = idx
            if body.startswith("class_name"):
                class_line = idx + 1
            doc = False
            continue
        cm = re.match(r"class\s+(\w+)", body)
        if cm:
            name = cm.group(1)
            checked = cur[3] and not name.startswith("_")
            full = ".".join([e[2] for e in stack] + [name])
            if checked:
                nxt = lines[idx + 1].strip() if idx + 1 < len(lines) else ""
                findings.append(Finding("gdscript", path, idx + 1, "class", full, nxt.startswith("##")))
            stack.append([indent, None, name, checked])
            members_seen = True
            doc = False
            continue
        members_seen = True
        for kind, rx in _GD_DECLS:
            m = rx.match(body)
            if m:
                name = m.group(1)
                if cur[3] and not name.startswith("_"):
                    owner = ".".join(e[2] for e in stack)
                    findings.append(Finding("gdscript", path, idx + 1, kind, f"{owner}.{name}", doc))
                break
        doc = False
    if header_end is None:
        header_end = class_line - 1
    nxt = lines[header_end + 1].strip() if header_end + 1 < len(lines) else ""
    findings.append(Finding("gdscript", path, class_line, "class", top, nxt.startswith("##")))
    return findings


# ---------------------------------------------------------------- Python

def check_python(src, path):
    """Check one Python module for missing docstrings.

    Args:
        src: Module text.
        path: Display path used in the findings.

    Returns:
        A list of `Finding` for public classes, functions and methods of public
        classes. Raises `SyntaxError` when the module does not parse.
        O(len(src)).
    """
    tree = ast.parse(src)
    findings = []

    def skipped(node):
        for d in node.decorator_list:
            text = ast.unparse(d)
            if text.endswith((".setter", ".deleter")) or text.split(".")[-1] == "overload":
                return True
        return False

    def visit(body, owner):
        for node in body:
            if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                full = f"{owner}.{node.name}" if owner else node.name
                findings.append(Finding("python", path, node.lineno, "class", full, ast.get_docstring(node) is not None))
                visit(node.body, full)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                if skipped(node):
                    continue
                full = f"{owner}.{node.name}" if owner else node.name
                findings.append(Finding("python", path, node.lineno, "method" if owner else "function", full, ast.get_docstring(node) is not None))

    visit(tree.body, "")
    return findings


# ---------------------------------------------------------------- driver

def _is_test(rel_parts, name):
    """Return True for Python test files and files under a ``tests`` directory."""
    return name.startswith("test_") or "tests" in rel_parts


def collect(roots):
    """Walk the roots and return ``(display_path, file_path, language)`` triples.

    Args:
        roots: Files or directories.

    Returns:
        Sorted triples. Skipped directories are pruned during the walk, so the
        cost is O(entries visited).
    """
    cwd = os.getcwd()
    found = []

    def show(p):
        p = os.path.normpath(p)
        absolute = os.path.abspath(p)
        if absolute == cwd or absolute.startswith(cwd + os.sep):
            return os.path.relpath(absolute, cwd)
        return p

    for root in roots:
        if os.path.isfile(root):
            lang = EXTENSIONS.get(os.path.splitext(root)[1])
            if lang:
                found.append((show(root), root, lang))
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            rel_parts = os.path.relpath(dirpath, root).split(os.sep)
            for fn in sorted(filenames):
                lang = EXTENSIONS.get(os.path.splitext(fn)[1])
                if lang is None:
                    continue
                if lang == "python" and _is_test(rel_parts, fn):
                    continue
                full = os.path.join(dirpath, fn)
                found.append((show(full), full, lang))
    return sorted(found)


def run_checks(roots):
    """Run every checker over the roots.

    Args:
        roots: Files or directories.

    Returns:
        A pair ``(findings, errors)``: all `Finding` sorted by path and line,
        and ``path: message`` strings for files that could not be read or parsed.
    """
    checkers = {"cpp": check_cpp, "gdscript": check_gdscript, "python": check_python}
    findings, errors = [], []
    for shown, full, lang in collect(roots):
        try:
            with open(full, encoding="utf-8", errors="replace") as fh:
                src = fh.read()
            findings.extend(checkers[lang](src, shown))
        except (OSError, SyntaxError) as exc:
            errors.append(f"{shown}: {exc}")
    findings.sort(key=lambda f: (f.path, f.line, f.kind, f.name))
    return findings, errors


def read_baseline(path):
    """Read a baseline file into a set of ``path:kind:name`` keys.

    Args:
        path: Baseline file; blank lines and ``#`` comments are ignored.
    """
    keys = set()
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if raw and not raw.startswith("#"):
                keys.add(raw)
    return keys


def main(argv=None):
    """Command-line entry point; returns the process exit status (0 or 1)."""
    ap = argparse.ArgumentParser(description="List classes and public APIs without a contract comment.")
    ap.add_argument("roots", nargs="+", metavar="root")
    ap.add_argument("--format", choices=("text", "json"), default="text")
    ap.add_argument("--baseline", help="file of path:kind:name lines that are tolerated")
    ap.add_argument("--write-baseline", metavar="FILE", help="write the current missing set and exit 0")
    args = ap.parse_args(argv)

    findings, errors = run_checks(args.roots)
    missing = [f for f in findings if not f.documented]
    if args.write_baseline:
        with open(args.write_baseline, "w", encoding="utf-8") as fh:
            fh.write("# contract_check baseline: path:kind:name. This file may only shrink.\n")
            for key in sorted({f.key() for f in missing}):
                fh.write(key + "\n")
    allowed = read_baseline(args.baseline) if args.baseline else set()
    new = [f for f in missing if f.key() not in allowed]

    summary = {}
    for lang in LANGUAGES:
        mine = [f for f in findings if f.language == lang]
        miss = [f for f in mine if not f.documented]
        summary[lang] = {
            "checked": len(mine),
            "missing": len(miss),
            "baselined": len(miss) - len([f for f in miss if f in new]),
            "new": len([f for f in miss if f in new]),
        }
    if args.format == "json":
        json.dump({
            "missing": [dict(language=f.language, path=f.path, line=f.line, kind=f.kind, name=f.name,
                             baselined=f not in new) for f in missing],
            "summary": summary, "errors": errors}, sys.stdout, indent=2)
        sys.stdout.write("\n")
    else:
        for f in new:
            print(f"{f.path}:{f.line}: {f.kind} {f.name}")
        for lang in LANGUAGES:
            s = summary[lang]
            extra = f" baselined={s['baselined']} new={s['new']}" if args.baseline else ""
            print(f"{lang}: checked={s['checked']} missing={s['missing']}{extra}")
    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    if args.write_baseline:
        return 0
    return 1 if new else 0


if __name__ == "__main__":
    sys.exit(main())
