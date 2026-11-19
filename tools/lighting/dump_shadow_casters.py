#!/usr/bin/env python3
"""List the objects of a mission that can cast a sun shadow onto its terrain, with the bounds the original uses.

Read-only on the source tree. Usage: dump_shadow_casters.py MISSION.mis DATA_ROOT OUT.json

DATA_ROOT is the folder that "~/" stands for in the mission (the client's onverse folder). The original builds
its caster box from the object's own bounding box (SceneObject mObjBox at +0x148 / +0x154, transform at +0xbc,
scale at +0x13c; SceneLighting::TerrainProxy::sgMarkStaticShadow, Windows 0x65ac20): the shape's bounds for a
TSStatic, the detail-0 interior bounding box for an InteriorInstance. Casters are TSStatic and StaticShape
(SceneLighting::sgIsCorrectStaticObjectType 0x652550, an RTTI test) and interiors (markInteriorShadow 0x65a9f0).
InteractiveObject is neither: the 2015 executable's RTTI (class hierarchy descriptors) gives it the bases ShapeBase,
GameBase, SceneObject, NetObject, SimObject, ConsoleObject and no TSStatic or StaticShape, so the test fails for it and
it never casts onto the terrain. Such objects are not listed in "casters"; they are counted under "excluded".
A TSStatic with noShadeLightmap = "1" is skipped by TerrainProxy::light (0x65b550 tests the byte at +0x62, which
TSStatic::initPersistFields 0x4bfd70 binds to noShadeLightmap) and is listed with noShadeLightmap true.
Replicators (fxShapeReplicator, ClientEditShapeReplicator) are listed under "replicators" with every field CreateShapes
(0x4d1c60) reads; one without a field or bounds goes to "unresolved", never guessed.
Water blocks (WaterBlock, ClientEditWaterBlock) are listed under "water" with position, scale, ShoreDepth and tile, the data of the box a segment is cast
against (WaterBlock::castRay 0x612110) and of its footprint (fluid::SetInfo 0x5f9a40); one that is rotated, lacks a field or sets removeWetEdges is unresolved.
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
REPLICATOR_KINDS = ("fxShapeReplicator", "ClientEditShapeReplicator")
WATER_KINDS = ("WaterBlock", "ClientEditWaterBlock")
# Every field fxShapeReplicator::CreateShapes (Windows 0x4d1c60) reads, as the mission names it (initPersistFields 0x4d0d60).
REPLICATOR_FIELDS = ("HideReplications", "shapeFile", "Seed", "ShapeCount", "ShapeRetries", "InnerRadiusX", "InnerRadiusY", "OuterRadiusX",
                     "OuterRadiusY", "AllowOnTerrain", "AllowOnInteriors", "AllowOnStatics", "AllowOnWater", "AllowWaterSurface",
                     "AlignToTerrain", "Interactions", "AllowedTerrainSlope", "TerrainAlignment", "FixShapeAspect", "ShapeScaleMin",
                     "ShapeScaleMax", "ShapeRotateMin", "ShapeRotateMax", "OffsetZ")
EXCLUDED_KINDS = ("InteractiveObject", "ClientEditInteractiveObject")


def numbers(text: str | None, count: int, default: float) -> list[float]:
    values = [float(v) for v in (text or "").split()]
    return (values + [default] * count)[:count]


def main(mission: Path, root: Path, out: Path) -> None:
    text = mission.read_text(errors="replace")
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"new (\w+)\(", text)]
    bounds: dict[str, list[float] | None] = {}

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

    casters, unresolved, excluded, replicators, water = [], [], Counter(), [], []
    for index, (start, kind) in enumerate(starts):
        end = starts[index + 1][0] if index + 1 < len(starts) else len(text)
        span = text[start:end]
        if kind in WATER_KINDS:
            field = lambda name: (re.search(r'\b' + name + r'\s*=\s*"([^"]*)"', span) or [None, None])[1]
            angle = numbers(field("rotation"), 4, 0.0)[3]
            missing = [name for name in ("position", "scale", "ShoreDepth", "tile", "removeWetEdges") if field(name) is None]
            if angle != 0.0 or missing or field("removeWetEdges").strip() not in ("0", "false"):
                reason = "water block with a rotation" if angle != 0.0 else ("water block without " + ", ".join(missing) if missing else "water block with removeWetEdges (the flood fill of 0x5f9510 is not ported)")
                unresolved.append({"kind": kind, "reason": reason, "position": numbers(field("position"), 3, 0.0)})
                continue
            water.append({"kind": kind, "position": numbers(field("position"), 3, 0.0), "scale": numbers(field("scale"), 3, 1.0),
                          "shoreDepth": float(field("ShoreDepth")), "tile": field("tile").strip() in ("1", "true")})
            continue
        if kind in REPLICATOR_KINDS:
            field = lambda name: (re.search(r'\b' + name + r'\s*=\s*"([^"]*)"', span, re.I) or [None, None])[1]
            missing = [name for name in REPLICATOR_FIELDS if field(name) is None]
            file = field("shapeFile")
            box = box_of("TSStatic", file) if file else None
            if missing or box is None:
                unresolved.append({"kind": kind, "reason": "replicator without " + (", ".join(missing) or "bounds for " + str(file)), "position": numbers(field("position"), 3, 0.0)})
                continue
            replicators.append({"kind": kind, "position": numbers(field("position"), 3, 0.0), "rotation": numbers(field("rotation"), 4, 0.0),
                                "scale": numbers(field("scale"), 3, 1.0), "file": file, "box": box,
                                "fields": {name: field(name) for name in REPLICATOR_FIELDS if name != "shapeFile"}})
            continue
        if kind in EXCLUDED_KINDS:
            excluded[kind] += 1
            continue
        if kind not in SHAPE_KINDS + INTERIOR_KINDS:
            continue
        field = lambda name: (re.search(r'\b' + name + r'\s*=\s*"([^"]*)"', span) or [None, None])[1]
        position, rotation, scale = numbers(field("position"), 3, 0.0), numbers(field("rotation"), 4, 0.0), numbers(field("scale"), 3, 1.0)
        file = field("shapeName") if kind in SHAPE_KINDS else field("interiorFile")
        box = box_of("TSStatic" if kind in SHAPE_KINDS else kind, file) if file else None
        if box is None:
            unresolved.append({"kind": kind, "reason": "no bounds for " + str(file), "position": position})
            continue
        casters.append({"kind": kind, "file": file, "position": position, "rotation": rotation, "scale": scale, "box": box,
                        "noShadeLightmap": field("noShadeLightmap") == "1" if kind in SHAPE_KINDS else None})
    out.write_text(json.dumps({"mission": mission.name, "casters": casters, "replicators": replicators, "water": water, "unresolved": unresolved, "excluded": dict(excluded)}, indent=1))
    print("casters", len(casters), dict(Counter(c["kind"] for c in casters)))
    print("water blocks", len(water))
    print("replicators", len(replicators), "with ShapeCount total", sum(int(r["fields"]["ShapeCount"]) for r in replicators))
    print("excluded (not StaticShape or TSStatic by RTTI)", dict(excluded))
    print("unresolved", len(unresolved), dict(Counter(u["kind"] + " (" + u["reason"].split(" ")[0] + ")" for u in unresolved)))
    errors = sorted({v for k, v in bounds.items() if k.endswith(":error")})
    if errors:
        print("bounds errors", errors[:3])


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))