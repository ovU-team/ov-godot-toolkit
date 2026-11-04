#!/usr/bin/env python3
"""Thin CLI for the bounded TGE source-manifest and IR pipeline.

This command inventories and links recovered sources; it never executes
TorqueScript or recovered binaries.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

# Allow invocation as `python transpilers/tge_to_godot.py` from a checkout.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from transpilers.tge_pipeline.common import write_json
from transpilers.tge_pipeline.pipeline import build_pipeline
from transpilers.tge_pipeline.manifest import canonical_source_root


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "inventory"):
        p = sub.add_parser(command, help=f"run the {command} pipeline")
        p.add_argument("--source-root", required=True, type=Path)
        p.add_argument("--version-id")
        p.add_argument("--output", type=Path, help="output directory (defaults outside source tree)")
        p.add_argument("--entrypoint", action="append", default=[], help="source-relative required entrypoint; repeatable")
        p.add_argument("--dialect", default="tge-torque")
        p.add_argument("--dependency-profile", default="default")
        p.add_argument("--data-format-profile", action="append", default=[], metavar="NAME", help="retain an explicitly recognized data-only format profile; repeatable")
        p.add_argument("--manifest", type=Path, help="select and revalidate an immutable version manifest")
    verify = sub.add_parser("verify", help="verify an existing output bundle")
    verify.add_argument("--output", required=True, type=Path)
    verify.add_argument("--manifest", type=Path, help="revalidate this selected immutable manifest")
    verify.add_argument("--source-root", type=Path, help="source root recorded by --manifest")
    return parser


def _default_output(version_id: str) -> Path:
    return Path(tempfile.gettempdir()) / "tge-to-godot" / version_id


def _run(args: argparse.Namespace) -> int:
    if args.command == "verify":
        try:
            selected_path = args.manifest or (args.output / "manifest.json")
            selected = json.loads(selected_path.read_text(encoding="utf-8"))
            source_root = args.source_root or Path(selected["source_root"])
            bundle = build_pipeline(
                source_root,
                version_id=selected.get("version_id", ""),
                selected_manifest=selected,
            )
            expected = {
                "manifest.json": bundle["manifest"],
                "inventory.json": bundle["inventory"],
                "coverage.json": bundle["coverage"],
            }
            if (args.output / "ir.json").exists():
                expected["ir.json"] = bundle["ir"]
            for name, value in expected.items():
                actual = json.loads((args.output / name).read_text(encoding="utf-8"))
                if actual != value:
                    raise ValueError(f"artifact differs from selected source manifest: {name}")
            status = bundle["coverage"]["publication_status"]
        except (OSError, KeyError, TypeError, json.JSONDecodeError, ValueError) as exc:
            print(f"verify: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({"publication_status": status, "output": str(args.output.resolve()), "manifest_revalidated": True}, sort_keys=True))
        return 0 if status in {"ready", "inventory_only"} else 2

    selected_manifest = None
    if args.manifest:
        try:
            selected_manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"{args.command}: cannot read selected manifest: {exc}", file=sys.stderr)
            return 2
    version_id = (selected_manifest or {}).get("version_id") or args.version_id
    if not version_id:
        print(f"{args.command}: --version-id is required unless --manifest is selected", file=sys.stderr)
        return 2
    output = (args.output or _default_output(version_id)).expanduser().resolve()
    source_root = args.source_root.expanduser().resolve()
    try:
        output.relative_to(source_root)
    except ValueError:
        pass
    else:
        print(f"{args.command}: output must be outside source root: {output}", file=sys.stderr)
        return 2
    try:
        bundle = build_pipeline(
            args.source_root,
            version_id=version_id,
            entrypoints=args.entrypoint,
            dialect=args.dialect,
            dependency_profile=args.dependency_profile,
            profiles={"data_only_formats": {name: {"disposition": "retained_metadata"} for name in sorted(set(args.data_format_profile))}},
            selected_manifest=selected_manifest,
        )
    except (OSError, ValueError) as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 2
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "manifest.json", bundle["manifest"])
    write_json(output / "inventory.json", bundle["inventory"])
    if args.command == "build":
        write_json(output / "ir.json", bundle["ir"])
        write_json(output / "coverage.json", bundle["coverage"])
    else:
        # Inventory mode remains inspectable without claiming a conversion IR.
        write_json(output / "coverage.json", {
            "schema_version": 1,
            "version_id": args.version_id,
            "source_root": bundle["manifest"]["source_root"],
            "source_root_sha256": bundle["manifest"]["source_root_sha256"],
            "publication_status": "inventory_only",
            "coverage": bundle["ir"]["coverage"],
        })
    print(json.dumps({"command": args.command, "output": str(output), "source_root": bundle["manifest"]["source_root"], "publication_status": bundle["coverage"]["publication_status"]}, sort_keys=True))
    return 0 if args.command == "inventory" or bundle["coverage"]["publication_status"] == "ready" else 2


def main(argv: list[str] | None = None) -> int:
    return _run(_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
