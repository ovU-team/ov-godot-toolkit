#!/usr/bin/env python3
"""Scaffold a debug shell category: its script, its registration and a layout test.

Writes, relative to --root (the toolkit repository root by default):

  runtime/resources/debug/categories/<id>_category.gd   the category
  runtime/resources/debug/debug_categories.gd           preload and instance added
                                                        between the scaffold markers
  tests/debug/test_<id>_category.gd                     registration, provider and
                                                        layout-matrix test

The generated category reads a host provider returning {row key: value} and
shows "-" for missing keys. Edit its ROWS, value_sample() and refresh() to fit
the system it shows; keep the test passing.

Example:
  python3 skills/debug-panel/scaffold_panel.py --id lighting --title Lighting
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

REGISTRY = Path("runtime/resources/debug/debug_categories.gd")
CATEGORIES = Path("runtime/resources/debug/categories")
TESTS = Path("tests/debug")
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,31}$")

CATEGORY_TEMPLATE = '''extends "../debug_category.gd"
## {title}: {summary}
##
## Provider contract: provider.call() returns a Dictionary {{row key: value}}.
## A key the provider leaves out shows OVDebugStyle.UNKNOWN. Hosts set it with
## OVDebugShell.set_provider("{id}", callable).

const ROWS: Array[Dictionary] = [
	{{"key": "status", "label": "Status", "color": Color(0.6, 0.85, 1.0)}},
]

func _init() -> void:
	id = "{id}"
	title = "{title}"

func rows() -> Array[Dictionary]:
	return ROWS

func value_sample() -> String:
	return "-000000.00"

func refresh() -> void:
	var values: Dictionary = {{}}
	if provider.is_valid():
		var provided: Variant = provider.call()
		if provided is Dictionary:
			values = provided
	for row: Dictionary in ROWS:
		var key: String = row["key"]
		if values.has(key):
			set_value(key, str(values[key]))
		else:
			set_value(key, Style.UNKNOWN, "muted")
'''

TEST_TEMPLATE = '''extends SceneTree
## {title} category: registered with the built-in categories, shows its
## provider's values ("-" when missing), and its panels fit every window size,
## display scale and reserved band at every compactness level.

const Checks = preload("res://tests/debug/debug_layout_checks.gd")
const Categories = preload("res://addons/ov_toolkit/resources/debug/debug_categories.gd")
const CATEGORY_ID: String = "{id}"

var checks: RefCounted

func _initialize() -> void:
	_run.call_deferred()

func _run() -> void:
	checks = Checks.new(self)
	var ids: Array[String] = []
	for category: Node3D in Categories.create_all():
		ids.append(category.get("id"))
		category.free()
	checks.check(ids.count(CATEGORY_ID) == 1, "registered_once")
	await _check_provider()
	await checks.layout_matrix(CATEGORY_ID)
	checks.finish("debug_{id}_category")

func _check_provider() -> void:
	var made: Array = checks.make(Vector2i(1280, 720), 1.0, 0.0)
	var shell: Node3D = made[1]
	shell.call("set_active_category", CATEGORY_ID)
	shell.call("set_mode", 2)
	var category: Node3D = shell.call("get_category", CATEGORY_ID)
	var first: String = category.call("rows")[0]["key"]
	shell.call("refresh")
	checks.check(category.call("value_text", first) == "-", "missing_value_shows_unknown")
	shell.call("set_provider", CATEGORY_ID, func() -> Dictionary: return {{first: 42}})
	shell.call("refresh")
	await checks.settle()
	var label: Label = shell.call("value_label", first)
	checks.check(label != null and label.text == "42", "provider_value_on_screen")
	made[0].free()
'''


def insert_between(text: str, begin: str, end: str, line: str) -> str:
    start = text.find(begin)
    stop = text.find(end)
    if start < 0 or stop < 0 or stop < start:
        raise SystemExit(f"registry is missing the '{begin}' / '{end}' markers")
    indent = text[text.rfind("\n", 0, stop) + 1:stop]
    return text[:stop] + line.strip() + "\n" + indent + text[stop:]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--id", required=True, help="lowercase category id, e.g. lighting")
    parser.add_argument("--title", required=True, help="tab title, e.g. Lighting")
    parser.add_argument("--summary", default="values reported by its host provider.",
                        help="one sentence for the category's class description")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2],
                        help="toolkit repository root (default: this script's repository)")
    args = parser.parse_args()
    if not ID_PATTERN.match(args.id):
        parser.error("--id must be lowercase letters, digits and underscores, starting with a letter")
    root = args.root.resolve()
    registry = root / REGISTRY
    category = root / CATEGORIES / f"{args.id}_category.gd"
    test = root / TESTS / f"test_{args.id}_category.gd"
    if not registry.is_file():
        parser.error(f"{registry} not found; is --root the toolkit repository?")
    for path in (category, test):
        if path.exists():
            parser.error(f"{path} already exists")
    constant = args.id.upper()
    text = registry.read_text()
    if re.search(rf"^const {constant} = ", text, re.MULTILINE):
        parser.error(f"{constant} is already registered in {registry}")
    text = insert_between(text, "# scaffold:preloads begin", "# scaffold:preloads end",
                          f'const {constant} = preload("categories/{args.id}_category.gd")')
    text = insert_between(text, "# scaffold:instances begin", "# scaffold:instances end", f"{constant}.new(),")
    category.parent.mkdir(parents=True, exist_ok=True)
    test.parent.mkdir(parents=True, exist_ok=True)
    category.write_text(CATEGORY_TEMPLATE.format(id=args.id, title=args.title, summary=args.summary))
    test.write_text(TEST_TEMPLATE.format(id=args.id, title=args.title))
    registry.write_text(text)
    for path in (category, registry, test):
        print(path.relative_to(root))
    return 0


if __name__ == "__main__":
    sys.exit(main())
