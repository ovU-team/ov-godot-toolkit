"""Names the converters write into converted content, with the retired SLI names they still read (UNB-209 contract v2).

This module is the only place in the Python converters that spells a retired name. Writers use the current names
(the constants and ``layer_path``); readers go through ``resolve_layer``, ``format_matches``, ``group_names`` or
``strip_magic`` so content written before the rename keeps loading until the maintainer removes the tables.

There is one such table per language: this module, ``runtime/godot/content/content_names.hpp`` and
``tools/content_names.gd``. ``tests/converters/test_content_names.py`` fails when they disagree.

Pairs are ``(retired, current)``. Costs are per call and constant unless stated: every lookup is a dict access, and
``resolve_layer`` is two ``Path.is_dir`` checks.
"""
from __future__ import annotations

from pathlib import Path

# Layer folders under <consumer>/generated, as paths relative to it.
LAYER_FOLDERS: tuple[tuple[str, str], ...] = (
    ("sli005", "packages"),
    ("sli007", "terrain"),
    ("sli008", "world"),
    ("sli009", "streaming"),
    ("sli010/world_catalog", "catalog"),
)

PACKAGES, TERRAIN, WORLD, STREAMING, CATALOG = (new for _, new in LAYER_FOLDERS)

# The avatar conversion folder under generated/. The approved map names no current folder for it, so it keeps its
# retired name here until the maintainer decides one (reported under DECISIONS of UNB-209 step 4a).
AVATAR_FOLDER = "sli010/avatar"

# Format IDs: the slice number is dropped and the version goes up by one. The three world indexes keep their
# component names (maintainer answer, 2026-11-14) because dropping the slice number alone would collide.
FORMAT_IDS: tuple[tuple[str, str], ...] = (
    ("sli005.chunk-index.v2", "ovu.chunk-index.v3"),
    ("sli005.chunk-payload.v1", "ovu.chunk-payload.v2"),
    ("sli005.static-avatar.v1", "ovu.static-avatar.v2"),
    ("sli005.static-dts.v1", "ovu.static-dts.v2"),
    ("sli005.world-index.v2", "ovu.world-index.v3"),
    ("sli005.world-ir.v1", "ovu.world-ir.v2"),
    ("sli005.world-manifest.v1", "ovu.world-manifest.v2"),
    ("sli005.world-overlay.v1", "ovu.world-overlay.v2"),
    ("sli005.world-package.v2", "ovu.world-package.v3"),
    ("sli007.artifact-set.v1", "ovu.artifact-set.v2"),
    ("sli007.terrain3d-resource.v1", "ovu.terrain3d-resource.v2"),
    ("sli007.world-index.v1", "ovu.terrain-index.v2"),
    ("sli007.world-records.v1", "ovu.world-records.v2"),
    ("sli008.collision.v1", "ovu.collision.v2"),
    ("sli008.interior-renderable.v1", "ovu.interior-renderable.v2"),
    ("sli008.interior.v3", "ovu.interior.v4"),
    ("sli008.renderable.v1", "ovu.renderable.v2"),
    ("sli008.renderable.v9", "ovu.renderable.v10"),
    ("sli008.source-liquid.v1", "ovu.source-liquid.v2"),
    ("sli008.static-placement.v1", "ovu.static-placement.v2"),
    ("sli008.world-object-records.v1", "ovu.world-object-records.v2"),
    ("sli009.catalog-manifest.v1", "ovu.catalog-manifest.v2"),
    ("sli009.world-index.v1", "ovu.streaming-index.v2"),
    ("sli010.avatar.v1", "ovu.avatar.v2"),
    ("sli010.world-catalog-index.v1", "ovu.world-catalog-index.v2"),
    ("sli010.world-catalog.v1", "ovu.world-catalog.v2"),
    ("sli011.torque_action_animation.v1", "ovu.torque_action_animation.v2"),
)

# Scene node groups written into world and terrain scenes.
GROUPS: tuple[tuple[str, str], ...] = (
    ("sli008_placed_interior", "placed_interior"),
    ("sli008_placed_interactive", "placed_interactive"),
    ("sli008_placed_static", "placed_static"),
    ("sli008_placed_static_collision", "placed_static_collision"),
    ("sli008_placed_liquid", "placed_liquid"),
    ("sli007_terrain_camera", "terrain_camera"),
)

# Package transport magic, without its terminating NUL byte.
PACKAGE_MAGICS: tuple[tuple[str, str], ...] = (("SLI005ZSTD", "OVUPKZST"),)

# The client's terrain runtime script that terrain scenes reference by path.
TERRAIN_RUNTIME_SCRIPTS: tuple[tuple[str, str], ...] = (
    ("res://scripts/sli007_terrain_runtime.gd", "res://world/rendering/terrain_runtime.gd"),
)

# Field names inside converted documents. sli007_chunk_key keeps the value chunk_key held before reconciliation, so
# the current chunk_key cannot take its name; source_chunk_key is the name the reconciliation diagnostic already uses.
FIELDS: tuple[tuple[str, str], ...] = (
    ("sli007_chunk_key", "source_chunk_key"),
    ("sli007_artifacts", "artifacts"),
    ("sli008_records_sha256", "records_sha256"),
)

# Text a tool prints and the converter parses back.
TEXTS: tuple[tuple[str, str], ...] = (("SLI009_UID_REGISTRY_RECEIPT", "UID_REGISTRY_RECEIPT"),)

_FORMAT_BY_CURRENT = {new: old for old, new in FORMAT_IDS}
_GROUP_BY_CURRENT = {new: old for old, new in GROUPS}
_GROUP_BY_RETIRED = {old: new for old, new in GROUPS}
_LAYER_BY_CURRENT = {new: old for old, new in LAYER_FOLDERS}


def format_matches(value: object, current: str) -> bool:
    """True when ``value`` is the format ID ``current`` or the retired ID it replaced."""
    return value == current or value == _FORMAT_BY_CURRENT.get(current)


def group_names(current: str) -> tuple[str, ...]:
    """The node group ``current`` followed by the retired group it replaced, when there is one."""
    old = _GROUP_BY_CURRENT.get(current)
    return (current, old) if old else (current,)


def resolve_layer(generated_root: str | Path, layer: str) -> Path:
    """Folder of ``layer`` (one of the current layer names) under ``generated_root``.

    The current folder wins; the retired folder is returned only when it exists and the current one does not, so a
    consumer that has not been converted again keeps being read. When neither exists the current folder is returned
    so the caller's error names the current layout.
    """
    root = Path(generated_root)
    current = root / layer
    if current.is_dir():
        return current
    retired = root / _LAYER_BY_CURRENT[layer]
    return retired if retired.is_dir() else current


def layer_of_name(text: str) -> str | None:
    """The current layer name when ``text`` names a layer folder in either spelling, else None.

    A retired folder matches as ``<retired>/`` anywhere (the old callers used ``gen/sli007`` as well as
    ``generated/sli007``); a current folder only as ``generated/<current>/``, because the current names are
    ordinary words. Cost: O(L * n) for L layers and a text of n characters.
    """
    for old, new in LAYER_FOLDERS:
        if f"{old}/" in text or f"generated/{new}/" in text:
            return new
    return None


def current_path(relative: str | Path) -> Path:
    """``relative`` with a retired ``generated/<layer>`` prefix replaced by the current one.

    Converters take their output folder from the caller; the ``res://`` paths they write follow the current layout
    whatever the folder is called. Paths that do not start with a retired layer folder are returned unchanged.
    """
    parts = Path(relative).as_posix()
    for old, new in LAYER_FOLDERS:
        prefix = f"generated/{old}"
        if parts == prefix or parts.startswith(prefix + "/"):
            return Path(f"generated/{new}" + parts[len(prefix):])
    return Path(relative)


def with_magic(payload: bytes) -> bytes:
    """``payload`` preceded by the current package magic and its NUL byte."""
    return PACKAGE_MAGICS[0][1].encode("ascii") + b"\0" + payload


def strip_magic(payload: bytes) -> bytes | None:
    """``payload`` without its package magic (current or retired), or None when it starts with neither."""
    for old, new in PACKAGE_MAGICS:
        for name in (new, old):
            header = name.encode("ascii") + b"\0"
            if payload.startswith(header):
                return payload[len(header):]
    return None


def receipt_prefixes() -> tuple[str, ...]:
    """The text a tool prints before the UID registry receipt: current first, retired second."""
    old, new = TEXTS[0]
    return (new + " ", old + " ")
