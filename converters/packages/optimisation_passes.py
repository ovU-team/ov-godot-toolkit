"""Deterministic optimisation passes over a converted world (UNB-222).

A pass is a rule over converted data. It receives numbers and flags only (`MaterialFacts`): never an object, file or
world name, so the same data gets the same change wherever and under whatever name it appears. Passes run in the fixed
order of `PASSES`; each has an id, a version (bumped whenever its rule or a threshold changes) and a picture class:

- `identical`: the rendered picture must not change by a single pixel. Runs for the Classic and Faithful presets.
- `deviation`: the picture may change and the change is a recorded deviation. Runs for Faithful only.

With no pass selected (`none`, the default) the converter's output is byte-identical to a converter without this module.
Every change is listed in the world's `optimisation_report.json` with the rule and the facts that matched, which is the
evidence list for the picture comparison (UNB-223) and for the deviation record.

Cost: O(M) over the M materials of the converted assets per pass; the texture pixels were already read once by the
texture inspection of the asset export, so no pass reads a texel again.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

REPORT_SCHEMA = "ovu.optimisation-report.v1"
REPORT_FILE = "optimisation_report.json"
IDENTICAL = "identical"
DEVIATION = "deviation"
# Picture classes each preset runs. "none" is the converter without passes.
PRESETS: dict[str, tuple[str, ...]] = {"none": (), "classic": (IDENTICAL,), "faithful": (IDENTICAL, DEVIATION)}


@dataclass(frozen=True)
class MaterialFacts:
    """What a material pass may look at. Numbers and flags only, by design: no names, paths or ids.

    policy: the render policy in force before the pass ("opaque", "cutout", "blend", "additive").
    animated: the texture is an IFL frame list (several textures over time; the alpha facts cover the first frame only).
    alpha_channel_present: the source image has an alpha channel; None when the image could not be inspected.
    alpha_min: the lowest alpha value (0..255) of any texel; None when there is no channel or no statistics.
    """
    policy: str
    animated: bool
    alpha_channel_present: bool | None
    alpha_min: int | None


@dataclass(frozen=True)
class MaterialChange:
    """The outcome of a pass on one material: the new policy, the rule in words and the facts that matched it."""
    policy: str
    rule: str
    matched: dict[str, Any]


@dataclass(frozen=True)
class MaterialPass:
    id: str
    version: int
    picture: str
    cost: str
    decide: Callable[[MaterialFacts], "MaterialChange | None"]


def solid_texture_drawn_opaque(facts: MaterialFacts) -> MaterialChange | None:
    """UNB-224. An alpha-tested material whose texture has no texel below full alpha is drawn opaque.

    The original enables GL_ALPHA_TEST (GREATER 0.5) from a material flag alone (TSMesh::setMaterial 0x8390f00),
    whatever the texture holds. When every texel has alpha 255 (or the image has no alpha channel), every filtered and
    mip-mapped sample is 255 too, the test passes for every pixel and the result equals opaque drawing. Animated (IFL)
    materials are left alone: only their first frame was inspected. Measured on HubDay: 0 of 921,600 pixels change.
    """
    if facts.policy != "cutout" or facts.animated:
        return None
    if facts.alpha_channel_present is False:
        return MaterialChange("opaque", "alpha test on a texture without an alpha channel", {"alpha_channel_present": False})
    if facts.alpha_channel_present is True and facts.alpha_min == 255:
        return MaterialChange("opaque", "alpha test on a texture whose lowest alpha is 255", {"alpha_channel_present": True, "alpha_min": 255})
    return None


# The fixed order passes run in. Append; never reorder without bumping the versions of the passes that move.
PASSES: tuple[MaterialPass, ...] = (
    MaterialPass("solid-texture-drawn-opaque", 1, IDENTICAL, "O(M) materials, no texel read", solid_texture_drawn_opaque),
)


def select(preset: str) -> tuple[MaterialPass, ...]:
    """The passes of `preset` in run order. Raises ValueError for an unknown preset."""
    if preset not in PRESETS:
        raise ValueError(f"unknown optimisation preset {preset!r}; expected one of {sorted(PRESETS)}")
    return tuple(p for p in PASSES if p.picture in PRESETS[preset])


def describe(passes: tuple[MaterialPass, ...]) -> list[dict[str, Any]]:
    """The pass list as it is recorded in the report and the manifest."""
    return [{"id": p.id, "version": p.version, "picture": p.picture, "cost": p.cost} for p in passes]


def material_facts(material: dict[str, Any]) -> MaterialFacts:
    """Facts of one material record of an exported asset (`ovu.renderable` `materials[]`)."""
    texture = material.get("texture") or {}
    stats = texture.get("alpha_stats") or {}
    return MaterialFacts(policy=str(material.get("declared_policy")), animated=material.get("ifl_animation") is not None,
                         alpha_channel_present=texture.get("alpha_channel_present"), alpha_min=stats.get("min"))


def optimise_materials(materials: list[dict[str, Any]], passes: tuple[MaterialPass, ...]) -> list[dict[str, Any]]:
    """Run `passes` over the material records of one asset, in place, and return one change row per changed material.

    A changed material gains `effective_policy` and `optimisation` (the pass, version, rule and matched facts); an
    unchanged one loses both, so running with fewer passes undoes an earlier run. `declared_policy` (the original's
    own policy) is never touched. Only materials with a Godot resource are considered. O(len(materials) x len(passes)).
    """
    rows: list[dict[str, Any]] = []
    for material in materials:
        material.pop("effective_policy", None)
        material.pop("optimisation", None)
        if not material.get("godot_resource"):
            continue
        facts = material_facts(material)
        applied: list[dict[str, Any]] = []
        for p in passes:
            change = p.decide(facts)
            if change is None or change.policy == facts.policy:
                continue
            applied.append({"pass": p.id, "version": p.version, "picture": p.picture, "rule": change.rule,
                            "matched": change.matched, "from": facts.policy, "to": change.policy})
            facts = MaterialFacts(change.policy, facts.animated, facts.alpha_channel_present, facts.alpha_min)
        if applied:
            material["effective_policy"] = facts.policy
            material["optimisation"] = applied
            rows.append({"material_slot": material["material_slot"], "source_name": material.get("source_name"),
                         "godot_resource": material["godot_resource"], "applied": applied,
                         "before": {"policy": material["declared_policy"]}, "after": {"policy": facts.policy}})
    return rows


def build_report(world: str, preset: str, passes: tuple[MaterialPass, ...], changes: list[dict[str, Any]]) -> dict[str, Any]:
    """The report document. `changes` rows carry `asset_sha256`; they are sorted by asset, slot so the bytes are stable."""
    ordered = sorted(changes, key=lambda row: (row["asset_sha256"], row["material_slot"]))
    by_pass: dict[str, int] = {}
    for row in ordered:
        for applied in row["applied"]:
            by_pass[applied["pass"]] = by_pass.get(applied["pass"], 0) + 1
    return {"schema": REPORT_SCHEMA, "world_id": world, "preset": preset, "passes": describe(passes),
            "changed_material_count": len(ordered), "changed_by_pass": dict(sorted(by_pass.items())), "changes": ordered}