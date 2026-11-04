"""Compile recovered loading-tip text with exact source identities."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import TypedDict

from converters.ui.ui_profiles import convert_torque_markup


class Tip(TypedDict):
    source: str
    sha256: str
    byte_start: int
    byte_end: int
    group: str
    text: str
    bbcode: str
    links: list[str]
    diagnostics: list[str]


class TipCatalog(TypedDict):
    schema: str
    tips: list[Tip]


def convert_tips(source_root: Path) -> TipCatalog:
    tips: list[Tip] = []
    for path in sorted(source_root.rglob("*.txt")):
        data = path.read_bytes()
        text = data.decode("utf-8")
        # Keep original link targets as provenance, without reviving old
        # advertising/navigation actions in the loading overlay.
        links = re.findall(r"<a:([^>]+)>", text)
        display_text = re.sub(r"<a:[^>]+>|</a>", "", text)
        bbcode, diagnostics = convert_torque_markup(display_text)
        tips.append({
            "source": path.relative_to(source_root).as_posix(),
            "sha256": hashlib.sha256(data).hexdigest(),
            "byte_start": 0,
            "byte_end": len(data),
            "group": path.parent.relative_to(source_root).as_posix(),
            "text": text,
            "bbcode": bbcode if not diagnostics else "",
            "links": links,
            "diagnostics": [str(row["rule"]) for row in diagnostics],
        })
    return {"schema": "onv.loading-tips/v1", "tips": tips}


def main() -> None:
    source_root, output = (Path(value) for value in sys.argv[1:])
    catalog = convert_tips(source_root)
    output.parent.mkdir(parents=True, exist_ok=True)
    _ = output.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Converted {sum(not tip['diagnostics'] for tip in catalog['tips'])} text tips; inventoried {len(catalog['tips'])} source files")


if __name__ == "__main__":
    main()
