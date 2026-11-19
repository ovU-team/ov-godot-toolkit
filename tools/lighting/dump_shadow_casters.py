#!/usr/bin/env python3
"""List the objects of a mission that can cast a sun shadow onto its terrain, with the bounds the original uses.

Read-only on the source tree. Usage: dump_shadow_casters.py MISSION.mis DATA_ROOT OUT.json

DATA_ROOT is the folder that "~/" stands for in the mission (the client's onverse folder). The original builds
its caster box from the object's own bounding box (SceneObject mObjBox at +0x148 / +0x154, transform at +0xbc,
scale at +0x13c; SceneLighting::TerrainProxy::sgMarkStaticShadow, Windows 0x65ac20): the shape's bounds for a
TSStatic, the detail-0 interior bounding box for an InteriorInstance. Casters are TSStatic and StaticShape
(SceneLighting::sgIsCorrectStaticObjectType 0x652550) and interiors (markInteriorShadow 0x65a9f0). Objects that
name a datablock (InteractiveObject) get the shapeFile of that datablock from server/datablocks/interactiveObjects.builder.cs
and are kept as their own kind: whether the original treats them as StaticShape casters is not established.
Prints the count by kind. dtslib must be importable (converters/dtslib_loader.py).
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from converters.dtslib_loader import require_dtslib  # noqa: E402

require_dtslib()
from dtslib import read_shape_file  # noqa: E402
from converters.interiors.dif.reader import read_dif  # noqa: E402

SHAPE_KINDS = ("TSStatic", "ClientEditTSStatic", "StaticShape")
INTERIOR_KINDS = ("InteriorInstance", "ClientEditInteriorInstance")
DATABLOCK_KINDS = ("InteractiveObject", "ClientEditInteractiveObject")
DATABLOCK_FILE = "server/datablocks/interactiveObjects.builder.cs"


def numbers(text: str | None, count: int, default: float) -> list[float]:
    values = [float(v) for v in (text or "").split()]
    return (values + [default] * count)[:count]


def main(mission: Path, root: Path, out: Path) -> None:
    text = mission.read_text(errors="replace")
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"new (\w+)\(", text)]
    bounds: dict[str, list[float] | None] = {}
    shape_of_datablock: dict[str, str] = {}
    datablocks = root / DATABLOCK_FILE
    if datablocks.is_file():
        for match in re.finditer(r"datablock \w+\((\w+)\)\s*\{(.*?)\n\};", datablocks.read_text(errors="replace"), re.S):
            shape = re.search(r'\bshapeFile\s*=\s*"([^"]*)"', match.group(2))
            if shape:
                shape_of_datablock[match.group(1)] = shape.group(1)

    def box_of(kind: str, relative: str) -> list[float] | None:
        key = kind + ":" + relative
        if key not in bounds:
            path = root / relative.removeprefix("~/")
            try:
                if kind in SHAPE_KINDS:
                    bounds[key] = [float(v) for v in read_shape_file(str(path)).bounds]
                else:
                    bounds[key] = [float(v) for v in read_dif(path).detail_levels[0].bounding_box]
            except Exception as error:  # reported below, never guessed
                bounds[key] = None
                bounds[key + ":error"] = str(error)[:120]
        return bounds[key]

    casters, unresolved = [], []
    for index, (start, kind) in enumerate(starts):
        end = starts[index + 1][0] if index + 1 < len(starts) else len(text)
        span = text[start:end]
        if kind not in SHAPE_KINDS + INTERIOR_KINDS + DATABLOCK_KINDS:
            continue
        field = lambda name: (re.search(r'\b' + name + r'\s*=\s*"([^"]*)"', span) or [None, None])[1]
        position, rotation, scale = numbers(field("position"), 3, 0.0), numbers(field("rotation"), 4, 0.0), numbers(field("scale"), 3, 1.0)
        if kind in DATABLOCK_KINDS:
            file = shape_of_datablock.get(str(field("dataBlock")))
            if not file:
                unresolved.append({"kind": kind, "reason": "datablock " + str(field("dataBlock")), "position": position})
                continue
        else:
            file = field("shapeName") if kind in SHAPE_KINDS else field("interiorFile")
        box = box_of("TSStatic" if kind in SHAPE_KINDS + DATABLOCK_KINDS else kind, file) if file else None
        if box is None:
            unresolved.append({"kind": kind, "reason": "no bounds for " + str(file), "position": position})
            continue
        casters.append({"kind": kind, "file": file, "position": position, "rotation": rotation, "scale": scale, "box": box})
    out.write_text(json.dumps({"mission": mission.name, "casters": casters, "unresolved": unresolved}, indent=1))
    print("casters", len(casters), dict(Counter(c["kind"] for c in casters)))
    print("unresolved", len(unresolved), dict(Counter(u["kind"] + " (" + u["reason"].split(" ")[0] + ")" for u in unresolved)))
    errors = sorted({v for k, v in bounds.items() if k.endswith(":error")})
    if errors:
        print("bounds errors", errors[:3])


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))