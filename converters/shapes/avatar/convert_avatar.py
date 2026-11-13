#!/usr/bin/env python3
"""Convert the recovered male avatar DTS and DSQs to a deterministic Godot package.

The converter deliberately keeps source data and adaptation diagnostics beside the
generated runtime resources.  It does not synthesize motion: ``idle`` is an
explicit alias of the recovered ``root`` sequence and every other selected track
comes from the male constructor registration in avatarAnimation.cs.

The package also records the Torque action-animation behaviour recovered from
``onverse.bin`` (Player::pickActionAnimation / updateActionThread /
setActionThread) and the AvatarMale PlayerData datablock, so the Godot runtime
can reproduce source selection, transition and playback-rate rules.  Every
binary value is re-verified against the exact instruction bytes at conversion
time; values that are only inferred from the TGE 1.x reference are labelled.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import struct
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from converters.dtslib_loader import require_dtslib  # noqa: E402
require_dtslib()
from dtslib import PRIM_FAN, PRIM_STRIP, PRIM_TYPE_MASK, read_dsq, read_shape_file  # noqa: E402

# Male constructor registrations (avatarAnimation.cs BaseAnimations +
# MaleAnimations) for every movement entry of the binary action table.
DEFAULT_MOTION = {
    "root": "motion/root.dsq",
    "run": "motion/run.dsq",
    "back": "motion/back.dsq",
    "strafeleft": "motion/strafeleft.dsq",
    "straferight": "motion/straferight.dsq",
    "walk": "motion/male/walk.dsq",
    "walkback": "motion/male/walk_back.dsq",
    "walkleft": "motion/male/walk_strafe_left.dsq",
    "walkright": "motion/male/walk_strafe_right.dsq",
    "fall": "motion/fall.dsq",
    "jump": "motion/jump.dsq",
    "standjump": "motion/standjump.dsq",
    "land": "motion/land.dsq",
}
SEQUENCE_NAMES = tuple(DEFAULT_MOTION)
MAX_GODOT_INFLUENCES = 8

# Player::ActionAnimationList in onverse.bin .data (16-byte {char*, F32[3]} rows).
ACTION_TABLE_VA = 0x8525B00
ACTION_TABLE_ROWS = 18
# Exact instruction/constant bytes re-checked against onverse.bin. Each entry is
# (virtual address, expected bytes, recovered meaning, decoded value).
BINARY_FACTS: tuple[tuple[int, str, str, Any], ...] = (
    (0x81F9D24, "c782340a000004000000", "setActionThread: mActionAnimation.delayTicks = sNewAnimationTickTime", 4),
    (0x81F9D4C, "bb9a99193e", "setActionThread (ghost): transition time for jump/standjump (action-15 <= 1)", 0.15),
    (0x81F9E9E, "bb0000803e", "setActionThread (ghost): sAnimationTransitionTime for every other action", 0.25),
    (0x8203329, "d90548114408", "pickActionAnimation: initial curMax for velocity/direction dot product (0x8441148)", 0.1),
    (0x8203424, "83b9100900001d", "pickActionAnimation: mContactTimer > 29 ticks selects root", 30),
    (0x8203538, "83fb05", "pickActionAnimation: ground loop covers actions 1..4 (run, back, strafeleft, straferight)", 5),
    (0x8203565, "d8b56c020000", "pickActionAnimation: |velocity| / PlayerData.maxForwardSpeed (datablock +0x26c)", "maxForwardSpeed"),
    (0x820356B, "d81d44fe4708", "pickActionAnimation: ratio below 0x847fe44 replaces run/back/strafe with walk variant (+4)", 0.6),
    (0x820367A, "d81d48114408", "updateActionThread: |velocity| above 0x8441148 ends land/script actions early", 0.1),
    (0x8203685, "83be2c0a000010", "updateActionThread: early end applies to actions above standjump (16)", 16),
    (0x82036F6, "83f811", "updateActionThread: land (17) keeps its time scale; others scale by ground velocity", 17),
    (0x820B508, "d81d7cfe4708", "updateMove: mFalling = vertical velocity below 0x847fe7c", -5.0),
    (0x820C051, "d81d502d4408", "updateMove: jump selects standjump when horizontal |velocity| < 0x8442d50", 0.5),
    (0x820C05E, "83c010", "updateMove: jump action = 15 (jump) or 16 (standjump), wait-for-end set", 16),
    (0x81F5DA2, "c744240411000000", "setState(RecoverState): setActionThread(land=17, forward, hold=false, wait=true)", 17),
    (0x820A261, "d890e8020000", "updatePos: landing recover requires impact speed > PlayerData.minImpactSpeed (+0x2e8)", "minImpactSpeed"),
)
# Float constants referenced by the instructions above (address -> value).
BINARY_FLOATS = {0x8441148: 0.1, 0x847FE44: 0.6, 0x847FE7C: -5.0, 0x8442D50: 0.5, 0x84555D8: 4.0, 0x8478FC8: 0.032}
DATABLOCK_FIELDS = ("mass", "maxTimeScale", "maxStepHeight", "runForce", "maxForwardSpeed", "maxBackwardSpeed", "maxSideSpeed", "runSurfaceAngle", "minImpactSpeed", "recoverDelay", "jumpForce", "minJumpSpeed", "maxJumpSpeed", "jumpSurfaceAngle", "jumpDelay", "airControl", "boundingBox", "shadowEnable", "shadowCanMove", "shadowCanAnimate")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _godot_resource_path(path: Path, project_root: Path) -> str:
    """Return a project-root path for generated scene resources when possible."""
    try:
        relative = path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        relative = path.name
    return "res://" + relative


def _relative_source(path: Path, source_root: Path) -> str:
    try:
        return path.resolve().relative_to(source_root.resolve()).as_posix()
    except ValueError:
        return path.name


def _source_span(path: Path, needle: str) -> list[int] | None:
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if needle in line:
            return [number, number]
    return None


def _surfaces(mesh: Any) -> list[dict[str, Any]]:
    result = []
    for primitive in mesh.primitives:
        start, count = int(primitive.start), int(primitive.num_elements)
        source = mesh.indices[start : start + count]
        kind = int(primitive.mat_index) & PRIM_TYPE_MASK
        out: list[int] = []
        if kind == PRIM_STRIP:
            for i in range(len(source) - 2):
                tri = [source[i], source[i + 1], source[i + 2]]
                if i & 1:
                    tri[0], tri[1] = tri[1], tri[0]
                if len(set(tri)) == 3:
                    out.extend(tri)
        elif kind == PRIM_FAN:
            for i in range(1, len(source) - 1):
                out.extend((source[0], source[i], source[i + 1]))
        else:
            if len(source) % 3:
                raise ValueError("triangle primitive has non-multiple-of-three index count")
            out.extend(source)
        if any(int(v) < 0 or int(v) >= len(mesh.initial_verts) for v in out):
            raise ValueError("DTS primitive references a vertex outside the selected mesh")
        # Decoded DTS triangles are clockwise when viewed from outside once the
        # Z-up -> Y-up rotation is applied (negative signed volume, matching
        # Godot's own BoxMesh/SphereMesh/CapsuleMesh, whose front faces are
        # clockwise). They are emitted unchanged; an extra index swap turns the
        # avatar inside out (front faces culled, interior back faces visible).
        result.append({"material_index": int(primitive.mat_index) & 0x0FFFFFFF, "indices": [int(v) for v in out]})
    return result


def _signed_volume(vertices: list[list[float]], surfaces: list[dict[str, Any]]) -> float:
    total = 0.0
    for surface in surfaces:
        indices = surface["indices"]
        for t in range(0, len(indices), 3):
            a, b, c = (vertices[indices[t + k]] for k in range(3))
            total += (a[0] * (b[1] * c[2] - b[2] * c[1]) + a[1] * (b[2] * c[0] - b[0] * c[2]) + a[2] * (b[0] * c[1] - b[1] * c[0])) / 6.0
    return total


def _face_normal_agreement(vertices: list[list[float]], normals: list[list[float]], surfaces: list[dict[str, Any]]) -> tuple[int, int]:
    """Count triangles whose clockwise (Godot front) normal agrees with the source vertex normals."""
    agree = total = 0
    for surface in surfaces:
        indices = surface["indices"]
        for t in range(0, len(indices), 3):
            a, b, c = (vertices[indices[t + k]] for k in range(3))
            e1 = [b[i] - a[i] for i in range(3)]
            e2 = [c[i] - a[i] for i in range(3)]
            # Clockwise front face: outward normal is (c - a) x (b - a).
            face = [e2[1] * e1[2] - e2[2] * e1[1], e2[2] * e1[0] - e2[0] * e1[2], e2[0] * e1[1] - e2[1] * e1[0]]
            vn = [sum(normals[indices[t + k]][i] for k in range(3)) for i in range(3)]
            total += 1
            agree += sum(face[i] * vn[i] for i in range(3)) > 0.0
    return agree, total


class _Elf32:
    """Minimal ELF32 section reader used to re-verify recovered Player constants."""

    def __init__(self, data: bytes) -> None:
        if data[:4] != b"\x7fELF" or data[4] != 1:
            raise ValueError("not an ELF32 image")
        self.data = data
        shoff = struct.unpack_from("<I", data, 0x20)[0]
        shentsize, shnum = struct.unpack_from("<HH", data, 0x2E)
        self.sections = []
        for i in range(shnum):
            _, kind, _, addr, offset, size = struct.unpack_from("<IIIIII", data, shoff + i * shentsize)
            if addr and kind != 8:
                self.sections.append((addr, offset, size))

    def offset(self, va: int) -> int:
        for addr, offset, size in self.sections:
            if addr <= va < addr + size:
                return offset + va - addr
        raise ValueError(f"virtual address {va:#x} is outside mapped sections")

    def read(self, va: int, size: int) -> bytes:
        start = self.offset(va)
        return self.data[start : start + size]

    def cstring(self, va: int) -> str:
        start = self.offset(va)
        return self.data[start : self.data.index(b"\0", start)].decode("latin-1")


def _binary_evidence(binary: Path, source_root: Path) -> dict[str, Any]:
    record: dict[str, Any] = {"path": _relative_source(binary, source_root), "status": "unavailable", "facts": [], "action_table": []}
    if not binary.is_file():
        return record
    data = binary.read_bytes()
    record["sha256"] = hashlib.sha256(data).hexdigest()
    elf = _Elf32(data)
    rows = []
    for row in range(ACTION_TABLE_ROWS):
        va = ACTION_TABLE_VA + row * 16
        name_va, x, y, z = struct.unpack_from("<Ifff", elf.read(va, 16))
        rows.append({"index": row, "name": elf.cstring(name_va), "dir": [x, y, z], "va": f"{va:#x}"})
    facts = []
    mismatches = 0
    for va, expected, meaning, value in BINARY_FACTS:
        actual = elf.read(va, len(expected) // 2).hex()
        ok = actual == expected
        mismatches += not ok
        facts.append({"va": f"{va:#x}", "bytes": actual, "verified": ok, "meaning": meaning, "value": value})
    floats = {}
    for va, expected_value in BINARY_FLOATS.items():
        actual_value = struct.unpack("<f", elf.read(va, 4))[0]
        ok = math.isclose(actual_value, expected_value, rel_tol=1e-6)
        mismatches += not ok
        floats[f"{va:#x}"] = {"value": round(actual_value, 7), "verified": ok}
    expected_names = ["root", "run", "back", "strafeleft", "straferight", "walk", "walkback", "walkleft", "walkright", "swim_root", "swim_forward", "swim_backward", "swim_left", "swim_right", "fall", "jump", "standjump", "land"]
    if [row["name"] for row in rows] != expected_names:
        mismatches += 1
    record.update({"status": "verified" if mismatches == 0 else "mismatch", "mismatches": mismatches, "facts": facts, "float_constants": floats, "action_table": rows, "action_table_va": f"{ACTION_TABLE_VA:#x}"})
    return record


def _datablock(player_binding: Path, block: str = "AvatarMale") -> dict[str, Any]:
    text = player_binding.read_text(encoding="utf-8", errors="replace").splitlines()
    start = next((i for i, line in enumerate(text) if line.startswith(f"datablock PlayerData({block})")), None)
    if start is None:
        raise ValueError(f"PlayerData({block}) datablock missing from playerData.cs")
    values: dict[str, Any] = {}
    for number in range(start, len(text)):
        line = text[number]
        if number > start and line.startswith("};"):
            break
        match = re.match(r'\s*(\w+)\s*=\s*"([^"]*)";', line)
        if match and match.group(1) in DATABLOCK_FIELDS:
            raw = match.group(2)
            parsed: Any = [float(v) for v in raw.split()] if " " in raw else float(raw)
            values[match.group(1)] = {"value": parsed, "span": [number + 1, number + 1]}
    missing = sorted(set(DATABLOCK_FIELDS) - set(values))
    if missing:
        raise ValueError(f"PlayerData({block}) lacks fields: {missing}")
    return {"datablock": block, "start_line": start + 1, "fields": {k: values[k] for k in DATABLOCK_FIELDS}}


def _walk_mode(bind_path: Path, source_root: Path) -> dict[str, Any]:
    if not bind_path.is_file():
        return {"status": "unavailable", "path": _relative_source(bind_path, source_root)}
    return {
        "status": "source",
        "path": _relative_source(bind_path, source_root),
        "sha256": _sha(bind_path),
        "movement_speed_walk": 0.5,
        "hold_binding_span": _source_span(bind_path, "gameModeActionMap.bind(keyboard, lshift, walkMode);"),
        "toggle_binding_span": _source_span(bind_path, "gameModeActionMap.bind(keyboard, r, walkModeToggle);"),
        "speed_span": _source_span(bind_path, "$movementSpeed = 0.5;"),
        "rule": "Shift (hold) or R (toggle) halves $movementSpeed, so the move vector is 0.5 of maxForwardSpeed and the pick selects the walk variant.",
    }


def _ground_info(dsq: Any, sequence: Any) -> dict[str, Any]:
    first, count = int(sequence.first_ground_frame), int(sequence.num_ground_frames)
    frames = [[float(v) for v in t] for t in dsq.ground_translations[first : first + count]] if count > 0 else []
    duration = float(sequence.duration)
    final = frames[-1] if frames else [0.0, 0.0, 0.0]
    per_cycle = math.sqrt(sum(v * v for v in final))
    # TGE getGroundInfo samples the ground transform one second into the
    # sequence; with linear ground motion that is per-cycle distance / duration.
    measured = per_cycle / duration if duration > 0 else 0.0
    peak = max((math.sqrt(sum(v * v for v in f)) for f in frames), default=0.0)
    return {"ground_frames": count, "final_ground_translation": [round(v, 6) for v in final], "peak_ground_translation": round(peak, 6), "ground_speed": round(measured, 6)}


def _quat(q: Any) -> list[float]:
    # DTS stores the conjugate of Torque's standard quaternion convention.
    x, y, z, w = q.normalized_floats()
    tx, ty, tz, tw = -float(x), -float(y), -float(z), float(w)
    # Map Torque X/Y/Z (Z-up) to Godot X/Z/-Y (Y-up): conjugate by -90° X.
    c = 2 ** -0.5
    a = (-c, 0.0, 0.0, c)
    b = (tx, ty, tz, tw)
    def mul(l: tuple[float, ...], r: tuple[float, ...]) -> tuple[float, ...]:
        return (l[3]*r[0]+l[0]*r[3]+l[1]*r[2]-l[2]*r[1], l[3]*r[1]-l[0]*r[2]+l[1]*r[3]+l[2]*r[0], l[3]*r[2]+l[0]*r[1]-l[1]*r[0]+l[2]*r[3], l[3]*r[3]-l[0]*r[0]-l[1]*r[1]-l[2]*r[2])
    mapped = mul(mul(a, b), (c, 0.0, 0.0, c))
    return [float(v) for v in mapped]


def _vector(vector: Any) -> list[float]:
    x, y, z = (float(v) for v in vector)
    return [x, z, -y]


def _rest(shape: Any, index: int) -> dict[str, Any]:
    return {"translation": _vector(shape.default_translations[index]), "rotation": _quat(shape.default_rotations[index])}


def _tracks(dsq: Any, sequence: Any, shape: Any, mapping: dict[int, int]) -> list[list[dict[str, Any]]]:
    frames = int(sequence.num_keyframes)
    if frames <= 0:
        raise ValueError("DSQ sequence has no keyframes")
    tracks = [[_rest(shape, i) for _ in range(frames)] for i in range(len(shape.nodes))]
    rot_nodes = [i for i in sequence.rotation_matters.indices() if i < len(dsq.node_names)]
    trans_nodes = [i for i in sequence.translation_matters.indices() if i < len(dsq.node_names)]
    for ordinal, dsq_node in enumerate(rot_nodes):
        shape_node = mapping.get(dsq_node)
        if shape_node is None:
            continue
        start = int(sequence.base_rotation) + ordinal * frames
        values = dsq.node_rotations[start : start + frames]
        if len(values) != frames:
            raise ValueError(f"DSQ rotation track for {dsq.node_names[dsq_node]!r} is truncated")
        for frame, value in enumerate(values):
            tracks[shape_node][frame]["rotation"] = _quat(value)
    for ordinal, dsq_node in enumerate(trans_nodes):
        shape_node = mapping.get(dsq_node)
        if shape_node is None:
            continue
        start = int(sequence.base_translation) + ordinal * frames
        values = dsq.node_translations[start : start + frames]
        if len(values) != frames:
            raise ValueError(f"DSQ translation track for {dsq.node_names[dsq_node]!r} is truncated")
        for frame, value in enumerate(values):
            tracks[shape_node][frame]["translation"] = _vector(value)
    return tracks


def _animation(name: str, path: Path, source_root: Path, shape: Any, source_binding: Path, span: list[int] | None) -> dict[str, Any]:
    dsq = read_dsq(path.read_bytes())
    if len(dsq.sequences) != 1 or not dsq.sequence_names:
        raise ValueError(f"{path.name} must contain exactly one named sequence")
    sequence = dsq.sequences[0]
    shape_names = {shape.node_name(i): i for i in range(len(shape.nodes))}
    mapping: dict[int, int] = {}
    unresolved: list[str] = []
    duplicate: list[str] = []
    for i, node_name in enumerate(dsq.node_names):
        if node_name in shape_names:
            mapping[i] = shape_names[node_name]
        else:
            unresolved.append(node_name)
    dsq_index_for_shape = {shape_index: dsq_index for dsq_index, shape_index in mapping.items()}
    parent_order_issues = []
    for shape_index, dsq_index in dsq_index_for_shape.items():
        parent = int(shape.nodes[shape_index].parent_index)
        if parent in dsq_index_for_shape and dsq_index_for_shape[parent] > dsq_index:
            parent_order_issues.append({"node": shape.node_name(shape_index), "parent": shape.node_name(parent)})
    if len(shape_names) != len(shape.nodes):
        duplicate = [name for name in shape_names if list(shape_names).count(name) > 1]
    diagnostics: list[dict[str, Any]] = []
    if unresolved:
        diagnostics.append({"code": "dsq_nodes_unresolved", "severity": "warning", "nodes": unresolved})
    if duplicate:
        diagnostics.append({"code": "shape_node_names_duplicate", "severity": "error", "nodes": duplicate})
    if not mapping:
        diagnostics.append({"code": "rig_binding_empty", "severity": "error"})
    if len(mapping) < len(dsq.node_names):
        diagnostics.append({"code": "rig_binding_partial", "severity": "warning", "mapped": len(mapping), "dsq_nodes": len(dsq.node_names)})
    unanimated_shape_nodes = sorted(set(range(len(shape.nodes))) - set(mapping.values()))
    if unanimated_shape_nodes:
        diagnostics.append({"code": "shape_nodes_without_dsq_tracks", "severity": "warning", "count": len(unanimated_shape_nodes), "nodes": [shape.node_name(i) for i in unanimated_shape_nodes]})
    if parent_order_issues:
        diagnostics.append({"code": "rig_parent_order_incompatible", "severity": "error", "nodes": parent_order_issues})
    diagnostics.append({"code": "rig_parent_table_unavailable", "severity": "info", "message": "DSQ stores node names but no parent table; parent-before-child order was checked against the DTS rest hierarchy."})
    # Filter matters sets to mapped nodes before indexing channels. An unresolved
    # node has no track in the generated Godot skeleton and remains a diagnostic.
    tracks = _tracks(dsq, sequence, shape, mapping)
    changed = any(frame != tracks[node][0] for node in range(len(tracks)) for frame in tracks[node][1:]) if tracks else False
    rest_mismatch = []
    for shape_index in mapping.values():
        rest = _rest(shape, shape_index)
        pose = tracks[shape_index][0]
        tdiff = max(abs(pose["translation"][i] - rest["translation"][i]) for i in range(3))
        qdot = min(1.0, abs(sum(pose["rotation"][i] * rest["rotation"][i] for i in range(4))))
        angle = 2.0 * __import__("math").acos(qdot)
        if tdiff > 0.002 or angle > 0.05:
            rest_mismatch.append({"node": shape.node_name(shape_index), "translation_delta_max": round(tdiff, 6), "rotation_delta_radians": round(angle, 6)})
    diagnostics.append({"code": "sequence_start_pose_rest_comparison", "severity": "info", "mapped_nodes": len(mapping), "nodes_different_from_dts_rest": len(rest_mismatch), "examples": rest_mismatch[:8]})
    return {
        "name": name,
        "source": {"path": _relative_source(path, source_root), "sha256": _sha(path), "sequence_name": dsq.sequence_names[0], "span": span},
        "version": int(dsq.version),
        "duration": float(sequence.duration),
        "keyframes": int(sequence.num_keyframes),
        "cyclic": bool(sequence.is_cyclic()),
        "key_spacing_seconds": round(float(sequence.duration) / max(1, int(sequence.num_keyframes) - (0 if sequence.is_cyclic() else 1)), 6),
        "flags": int(sequence.flags),
        "priority": int(sequence.priority),
        "ground": _ground_info(dsq, sequence),
        "rig": {"dsq_nodes": len(dsq.node_names), "mapped_nodes": len(mapping), "parent_order_compatible": not parent_order_issues, "mapping": {str(k): int(v) for k, v in sorted(mapping.items())}, "parent_table": "DTS rest hierarchy used; DSQ format contains no parent records", "compatible": not any(d["severity"] == "error" for d in diagnostics)},
        "frames": tracks,
        "changes_pose": bool(changed),
        "diagnostics": diagnostics,
    }

FALLBACK_ACTION_TABLE = [("root", [0.0, 0.0, 0.0]), ("run", [0.0, 1.0, 0.0]), ("back", [0.0, -1.0, 0.0]), ("strafeleft", [-1.0, 0.0, 0.0]), ("straferight", [1.0, 0.0, 0.0]), ("walk", [0.0, 1.0, 0.0]), ("walkback", [0.0, -1.0, 0.0]), ("walkleft", [-1.0, 0.0, 0.0]), ("walkright", [1.0, 0.0, 0.0]), ("swim_root", [0.0, 0.0, 0.0]), ("swim_forward", [0.0, 1.0, 0.0]), ("swim_backward", [0.0, -1.0, 0.0]), ("swim_left", [-1.0, 0.0, 0.0]), ("swim_right", [1.0, 0.0, 0.0]), ("fall", [0.0, 0.0, 0.0]), ("jump", [0.0, 0.0, 0.0]), ("standjump", [0.0, 0.0, 0.0]), ("land", [0.0, 0.0, 0.0])]


def _animation_behavior(animations: dict[str, Any], source_root: Path, player_binding: Path) -> dict[str, Any]:
    """Describe Onverse Player action-animation rules for the Godot runtime."""
    binary = _binary_evidence(source_root / "onverse.bin", source_root)
    datablock = _datablock(player_binding)
    datablock.update({"path": _relative_source(player_binding, source_root), "sha256": _sha(player_binding)})
    fields = {name: entry["value"] for name, entry in datablock["fields"].items()}
    rows = binary["action_table"] or [{"index": i, "name": name, "dir": direction} for i, (name, direction) in enumerate(FALLBACK_ACTION_TABLE)]
    actions = []
    for row in rows:
        name = str(row["name"])
        record = animations.get(name)
        if record is None:
            actions.append({"index": int(row["index"]), "name": name, "converted": False})
            continue
        ground = record["ground"]
        direction = [float(v) for v in row["dir"]]
        if ground["ground_speed"] >= 0.01:
            final = ground["final_ground_translation"]
            length = math.sqrt(sum(v * v for v in final))
            direction, speed, rule = [v / length for v in final], ground["ground_speed"], "dsq_ground_displacement"
        elif any(direction):
            speed, rule = 1.0, "zero_ground_displacement_table_direction_speed_1"
        else:
            speed, rule = 0.0, "no_direction_no_velocity_scale"
        actions.append({"index": int(row["index"]), "name": name, "converted": True, "direction_torque": direction, "velocity_scale_speed": speed, "speed_rule": rule, "cyclic": record["cyclic"], "duration": record["duration"]})
    return {
        "schema": "sli011.torque_action_animation.v1",
        "tick_seconds": BINARY_FLOATS[0x8478FC8],
        "actions": actions,
        "move_actions": ["run", "back", "strafeleft", "straferight"],
        "walk_variant": {"run": "walk", "back": "walkback", "strafeleft": "walkleft", "straferight": "walkright"},
        "walk_speed_field": {"run": "maxForwardSpeed", "back": "maxBackwardSpeed", "strafeleft": "maxSideSpeed", "straferight": "maxSideSpeed"},
        "walk_ratio": BINARY_FLOATS[0x847FE44],
        "pick_min_dot": BINARY_FLOATS[0x8441148],
        "contact_root_ticks": 30,
        "new_animation_delay_ticks": 4,
        "falling_velocity": BINARY_FLOATS[0x847FE7C],
        "transition_seconds": 0.25,
        "jump_transition_seconds": 0.15,
        "standjump_horizontal_speed": BINARY_FLOATS[0x8442D50],
        "jump_wait_for_end": True,
        "land": {"wait_for_end": True, "time_scale": 1.0, "cancel_speed": BINARY_FLOATS[0x8441148], "min_impact_speed": fields["minImpactSpeed"]},
        "max_time_scale": fields["maxTimeScale"],
        "max_speeds": {"maxForwardSpeed": fields["maxForwardSpeed"], "maxBackwardSpeed": fields["maxBackwardSpeed"], "maxSideSpeed": fields["maxSideSpeed"]},
        "datablock": datablock,
        "walk_mode": _walk_mode(source_root / "onverse/client/gameMode/gameMode.bind.cs", source_root),
        "evidence": {
            "binary": binary,
            "script": ["playerData.cs AvatarMale datablock values", "avatarAnimation.cs BaseAnimations/MaleAnimations sequence registration", "gameMode.bind.cs walkMode binding"],
            "inferred": [
                "Zero DSQ ground displacement falls back to the action-table direction with velocity-scale speed 1.0 (TGE 1.x PlayerData::getGroundInfo; that function was not disassembled).",
                "Datablock offsets +0x26c/+0x270/+0x274 (max speeds), +0x254 (maxTimeScale) and +0x2e8 (minImpactSpeed) are named by TGE field order and the values come from playerData.cs.",
                "TSShapeInstance::transitionToSequence is reproduced with Godot AnimationPlayer cross-fade over the same duration.",
                "Torque evaluates selection once per 32 ms tick; the Godot driver uses equivalent second-based timers per physics step.",
            ],
        },
        "unsupported": ["swim rows 9..13", "RecoverState run-force penalty and land reverse playback", "mounted, sitting and script/emote actions", "pickActionAnimation root override from unidentified Player field +0x91c"],
    }


def _runtime_script() -> str:
    return '''extends Node3D
## Runtime materializer for the deterministic SLI-010 avatar package.
## It creates the Skeleton3D, skinned ArrayMesh, recovered material, and tracks.
@export_file("*.json") var package_path: String = "avatar.json"
## Torque Player action-animation rules recovered by the converter.
var animation_behavior: Dictionary = {}

func _ready() -> void:
    var path := package_path
    if not path.begins_with("res://"):
        path = get_script().resource_path.get_base_dir().path_join(path)
    var file := FileAccess.open(path, FileAccess.READ)
    if file == null:
        push_error("SLI010 avatar package missing: " + path)
        return
    var package: Dictionary = JSON.parse_string(file.get_as_text())
    if package.is_empty():
        push_error("SLI010 avatar package is malformed")
        return
    animation_behavior = package.get("animation_behavior", {})
    var skeleton: Skeleton3D = get_node_or_null("Skeleton3D")
    if skeleton == null:
        skeleton = Skeleton3D.new()
        skeleton.name = "Skeleton3D"
        add_child(skeleton)
    for bone in package["rig"]["bones"]:
        skeleton.add_bone(str(bone["name"]))
    for index in package["rig"]["bones"].size():
        var bone: Dictionary = package["rig"]["bones"][index]
        skeleton.set_bone_parent(index, int(bone["parent"]))
        var t: Array = bone["translation"]
        var q: Array = bone["rotation"]
        skeleton.set_bone_rest(index, Transform3D(Basis(Quaternion(float(q[0]), float(q[1]), float(q[2]), float(q[3]))), Vector3(float(t[0]), float(t[1]), float(t[2]))))
    skeleton.reset_bone_poses()
    var mesh_instance: MeshInstance3D = get_node_or_null("AvatarMesh")
    if mesh_instance == null:
        mesh_instance = MeshInstance3D.new()
        mesh_instance.name = "AvatarMesh"
        add_child(mesh_instance)
    mesh_instance.mesh = _build_mesh(package, skeleton)
    _build_animations(package)
    var hair: Dictionary = package.get("default_hair", {})
    if not hair.is_empty():
        var hair_node: MeshInstance3D = MeshInstance3D.new()
        hair_node.name = "DefaultHair"
        add_child(hair_node)
        hair_node.mesh = _build_mesh({"rig": package["rig"], "meshes": hair["meshes"], "materials": [hair["material"]]}, skeleton)
        hair_node.skin = mesh_instance.skin
        hair_node.skeleton = NodePath("../Skeleton3D")
        hair_asset_id = str(hair["asset_id"])

var hair_asset_id: String = ""

func apply_appearance(appearance: Dictionary) -> void:
    var hair: MeshInstance3D = get_node_or_null("DefaultHair") as MeshInstance3D
    if hair != null:
        hair.visible = str(appearance.get("hair_asset_id", "")) == hair_asset_id

func _build_mesh(package: Dictionary, skeleton: Skeleton3D) -> ArrayMesh:
    var mesh := ArrayMesh.new()
    var skin := Skin.new()
    for bone in package["rig"]["bones"]:
        skin.add_bind(int(bone["index"]), skeleton.get_bone_global_rest(int(bone["index"])).affine_inverse())
    var vertices := PackedVector3Array()
    var normals := PackedVector3Array()
    var uvs := PackedVector2Array()
    var indices := PackedInt32Array()
    var bones := PackedInt32Array()
    var weights := PackedFloat32Array()
    for item in package["meshes"]:
        var offset := vertices.size()
        for v in item["vertices"]:
            vertices.append(Vector3(float(v[0]), float(v[1]), float(v[2])))
        for n in item["normals"]:
            normals.append(Vector3(float(n[0]), float(n[1]), float(n[2])).normalized())
        for uv in item["uvs"]:
            uvs.append(Vector2(float(uv[0]), float(uv[1])))
        for surface in item["surfaces"]:
            for value in surface["indices"]:
                indices.append(int(value) + offset)
        for influence in item["influences"]:
            for slot in 8:
                bones.append(int(influence["bones"][slot]))
                weights.append(float(influence["weights"][slot]))
    var arrays := []
    arrays.resize(Mesh.ARRAY_MAX)
    arrays[Mesh.ARRAY_VERTEX] = vertices
    arrays[Mesh.ARRAY_NORMAL] = normals
    arrays[Mesh.ARRAY_TEX_UV] = uvs
    arrays[Mesh.ARRAY_INDEX] = indices
    arrays[Mesh.ARRAY_BONES] = bones
    arrays[Mesh.ARRAY_WEIGHTS] = weights
    mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays, [], {}, Mesh.ARRAY_FLAG_USE_8_BONE_WEIGHTS)
    mesh.surface_set_material(0, _material(package["materials"][0]))
    mesh_instance_skin(skin)
    return mesh

func mesh_instance_skin(skin: Skin) -> void:
    var mesh_instance: MeshInstance3D = get_node_or_null("AvatarMesh")
    if mesh_instance != null:
        mesh_instance.skin = skin
        mesh_instance.skeleton = NodePath("../Skeleton3D")

@export var skin_texture: Texture2D

func _material(record: Dictionary) -> StandardMaterial3D:
    var material := StandardMaterial3D.new()
    material.resource_name = str(record["source_name"])
    if skin_texture != null and str(record.get("source_name", "")) == "skin.base.m":
        material.albedo_texture = skin_texture
    else:
        var texture_path := str(record.get("godot_texture", ""))
        if not texture_path.is_empty():
            var tex_res_path: String = (get_script() as Script).resource_path.get_base_dir().path_join(texture_path)
            if ResourceLoader.exists(tex_res_path):
                material.albedo_texture = ResourceLoader.load(tex_res_path) as Texture2D
            if material.albedo_texture == null:
                var image := Image.load_from_file(ProjectSettings.globalize_path(tex_res_path))
                if image != null and not image.is_empty():
                    material.albedo_texture = ImageTexture.create_from_image(image)
    # The texture carries the colour (the original swaps whole skin textures per tone);
    # a tint on top would multiply it. The tint is only the fallback when no texture loaded.
    material.albedo_color = Color.WHITE if material.albedo_texture != null or str(record.get("source_name", "")) == "hair.base" else Color(0.78, 0.58, 0.43, 1.0)
    return material

func _build_animations(package: Dictionary) -> void:
    var player: AnimationPlayer = get_node_or_null("AnimationPlayer")
    if player == null:
        player = AnimationPlayer.new()
        player.name = "AnimationPlayer"
        add_child(player)
    var library := AnimationLibrary.new()
    for animation_name in package["animations"]:
        var record: Dictionary = package["animations"][animation_name]
        var animation := Animation.new()
        animation.length = float(record["duration"])
        var cyclic := bool(record["cyclic"])
        animation.loop_mode = Animation.LOOP_LINEAR if cyclic else Animation.LOOP_NONE
        # DSQ keyframes are 1/30 s apart: cyclic sequences span N frames and
        # wrap from the last key back to key 0; one-shots span N - 1 frames.
        var key_count: int = int(record["keyframes"])
        var key_spacing: float = animation.length / float(max(1, key_count if cyclic else key_count - 1))
        for bone_index in package["rig"]["bones"].size():
            var bone: Dictionary = package["rig"]["bones"][bone_index]
            var bone_path := NodePath("Skeleton3D:" + str(bone["name"]))
            var rotation_track := animation.add_track(Animation.TYPE_ROTATION_3D)
            animation.track_set_path(rotation_track, bone_path)
            var position_track := animation.add_track(Animation.TYPE_POSITION_3D)
            animation.track_set_path(position_track, bone_path)
            var frames: Array = record["frames"][bone_index]
            for frame_index in frames.size():
                var frame: Dictionary = frames[frame_index]
                var at: float = float(frame_index) * key_spacing
                var q: Array = frame["rotation"]
                var t: Array = frame["translation"]
                animation.track_insert_key(rotation_track, at, Quaternion(float(q[0]), float(q[1]), float(q[2]), float(q[3])))
                animation.track_insert_key(position_track, at, Vector3(float(t[0]), float(t[1]), float(t[2])))
        library.add_animation(str(animation_name), animation)
    player.add_animation_library("", library)
    if player.has_animation("idle"):
        player.play("idle")
'''


def convert_avatar(source: str | Path, output_dir: str | Path, source_root: str | Path | None = None, motion_dir: str | Path | None = None) -> dict[str, Any]:
    source_path = Path(source).resolve()
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    if source_root:
        source_root_path = Path(source_root).resolve()
    else:
        source_root_path = next((parent for parent in source_path.parents if (parent / "onverse").is_dir()), source_path.parent)
    motion_root = Path(motion_dir).resolve() if motion_dir else source_root_path / "onverse/data/live_assets/shapes/avatar/motion"
    source_binding = source_root_path / "onverse/common/avatarAnimation.cs"
    player_binding = source_root_path / "onverse/server/scripts/playerData.cs"
    shape = read_shape_file(source_path)
    if not shape.nodes or not shape.objects:
        raise ValueError("DTS shape has no supported nodes or objects")
    bones = [{"index": i, "name": shape.node_name(i), "parent": int(shape.nodes[i].parent_index), **_rest(shape, i)} for i in range(len(shape.nodes))]
    player_span = _source_span(player_binding, 'shapeFile = "~/data/live_assets/shapes/avatar/body/male/male.dts"')
    shape_rel = _relative_source(source_path, source_root_path)
    default_skin = source_root_path / "onverse/data/live_assets/shapes/avatar/skin.base.m.jpg"
    materials = [{"slot": 0, "source_name": "skin.base.m", "source_path": _relative_source(default_skin, source_root_path), "source_sha256": _sha(default_skin), "godot_texture": "skin.base.m.jpg", "disposition": "recovered_default_skin"}]
    meshes = []
    highest = max(range(len(shape.details)), key=lambda i: shape.details[i].size) if shape.details else 0
    for object_index, obj in enumerate(shape.objects):
        mesh_index = int(obj.start_mesh_index)
        mesh = shape.meshes[mesh_index] if 0 <= mesh_index < len(shape.meshes) else None
        if mesh is None:
            continue
        if int(mesh.mesh_type) != 1:
            raise ValueError(f"unsupported avatar mesh type {mesh.mesh_type}")
        influences = [{"bones": [0] * MAX_GODOT_INFLUENCES, "weights": [0.0] * MAX_GODOT_INFLUENCES} for _ in mesh.initial_verts]
        influence_counts = [0] * len(influences)
        for vi, local_bone, weight in zip(mesh.vertex_index, mesh.bone_index, mesh.weight):
            vi, local_bone = int(vi), int(local_bone)
            if not 0 <= vi < len(influences) or not 0 <= local_bone < len(mesh.node_index):
                raise ValueError("DTS skin weight references an invalid local vertex or bone")
            weight = float(weight)
            if not math.isfinite(weight) or weight < 0.0:
                raise ValueError("DTS skin contains a non-finite or negative influence")
            if weight == 0.0:
                continue
            influence_counts[vi] += 1
            if influence_counts[vi] > MAX_GODOT_INFLUENCES:
                raise ValueError(f"DTS vertex {vi} has more than {MAX_GODOT_INFLUENCES} skin influences; refusing to truncate")
            global_bone = int(mesh.node_index[local_bone])
            slots = influences[vi]
            slot = influence_counts[vi] - 1
            slots["bones"][slot] = global_bone
            slots["weights"][slot] = weight
        for influence in influences:
            nonzero = sorted(zip(influence["bones"], influence["weights"]), key=lambda item: item[1], reverse=True)
            influence["bones"] = [bone for bone, _ in nonzero]
            influence["weights"] = [weight for _, weight in nonzero]
        for vertex_index, influence in enumerate(influences):
            total = sum(influence["weights"])
            if total <= 1e-8:
                raise ValueError(f"DTS skinned vertex {vertex_index} has no positive skin influence")
            influence["weights"] = [weight / total for weight in influence["weights"]]
        for normal in mesh.initial_norms:
            components = [float(value) for value in normal]
            if not all(math.isfinite(value) for value in components) or sum(value * value for value in components) <= 1e-16:
                raise ValueError(f"DTS mesh {mesh_index} contains an invalid source normal")
        meshes.append({"source_object_index": object_index, "source_mesh_index": mesh_index, "source_object_name": shape.name(obj.name_index), "vertices": [_vector(x) for x in mesh.initial_verts], "normals": [_vector(x) for x in mesh.initial_norms], "uvs": [[float(v) for v in x] for x in mesh.tverts], "surfaces": _surfaces(mesh), "influences": influences, "node_palette": [int(v) for v in mesh.node_index], "bind_transforms": [[float(v) for v in x] for x in mesh.initial_transforms]})
    animations: dict[str, Any] = {}
    diagnostics: list[dict[str, Any]] = []
    for name in SEQUENCE_NAMES:
        rel = DEFAULT_MOTION[name]
        path = motion_root / Path(rel).relative_to("motion")
        if not path.exists():
            diagnostics.append({"code": "sequence_source_missing", "severity": "error", "name": name, "path": _relative_source(path, source_root_path)})
            continue
        rel = _relative_source(path, source_root_path)
        needle = "~/" + rel.split("onverse/", 1)[-1] + " " + name
        span = _source_span(source_binding, needle)
        record = _animation(name, path, source_root_path, shape, source_binding, span)
        animations[name] = record
        if name == "root":
            alias = json.loads(json.dumps(record))
            alias["name"] = "idle"
            alias["source"]["alias_of"] = "root"
            alias["diagnostics"].append({"code": "idle_alias_of_root", "severity": "info", "message": "No idle.dsq is registered; idle is the recovered root sequence alias."})
            animations["idle"] = alias
    if source_binding.exists():
        constructor_span = _source_span(source_binding, "datablock TSShapeConstructor(MaleAnimations : BaseAnimations)")
    else:
        constructor_span = None
        diagnostics.append({"code": "animation_binding_missing", "severity": "error", "path": "onverse/common/avatarAnimation.cs"})
    behavior = _animation_behavior(animations, source_root_path, player_binding)
    if behavior["evidence"]["binary"]["status"] == "mismatch":
        diagnostics.append({"code": "binary_animation_facts_mismatch", "severity": "error", "mismatches": behavior["evidence"]["binary"]["mismatches"]})
    volume = sum(_signed_volume(m["vertices"], m["surfaces"]) for m in meshes)
    agreement = [_face_normal_agreement(m["vertices"], m["normals"], m["surfaces"]) for m in meshes]
    agree, total = sum(a for a, _ in agreement), sum(t for _, t in agreement)
    orientation = {"godot_front_face": "clockwise", "signed_volume_m3": round(volume, 6), "triangles": total, "clockwise_faces_agreeing_with_source_normals": agree, "rule": "Negative signed volume means clockwise-from-outside triangles, the same orientation as Godot primitive meshes; source normals are kept unmodified."}
    if volume >= 0.0 or agree != total:
        diagnostics.append({"code": "mesh_orientation_inconsistent", "severity": "error", **orientation})
    from converters.shapes.avatar.convert_hair import convert_default_hair
    default_hair = convert_default_hair(source_root_path, output, shape, read_shape_file, _vector, _surfaces, bones)
    package = {"schema": "sli010.avatar.v1", "source": {"dts": {"path": shape_rel, "sha256": _sha(source_path), "version": shape.source_version, "span": player_span}, "player_binding": {"path": "onverse/server/scripts/playerData.cs", "sha256": _sha(player_binding), "span": player_span}, "animation_binding": {"path": "onverse/common/avatarAnimation.cs", "sha256": _sha(source_binding), "constructor_span": constructor_span}}, "rig": {"bones": bones, "source_node_count": len(shape.nodes)}, "materials": materials, "meshes": meshes, "default_hair": default_hair, "mesh_orientation": orientation, "animations": {k: animations[k] for k in sorted(animations)}, "animation_behavior": behavior, "diagnostics": diagnostics, "unsupported": ["clothing customization", "non-male avatar constructors", "DTS decal and sorted mesh variants", "DSQ triggers and blend layering", "swim action rows (no swimming in the pilot)"], "deferred": ["collision", "network replication", "server authority"]}
    data = (json.dumps(package, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()
    (output / "avatar.json").write_bytes(data)
    (output / "skin.base.m.jpg").write_bytes(default_skin.read_bytes())
    (output / "avatar_runtime.gd").write_text(_runtime_script(), encoding="utf-8")
    output_resolved = output.resolve()
    client_root = next((parent for parent in output_resolved.parents if (parent / "project.godot").is_file()), output_resolved)
    script_resource_path = _godot_resource_path(output / "avatar_runtime.gd", client_root)
    texture_resource_path = _godot_resource_path(output / "skin.base.m.jpg", client_root)
    if client_root == output_resolved:
        (output / "project.godot").write_text('''config_version=5\n\n[application]\nconfig/name="SLI-010 Avatar Conversion"\nrun/main_scene="res://avatar.tscn"\n\n[rendering]\nrenderer/rendering_method="gl_compatibility"\nrenderer/rendering_method.mobile="gl_compatibility"\n''', encoding="utf-8")
        (output / "avatar.tscn").write_text(f'''[gd_scene load_steps=2 format=3]\n\n[ext_resource type="Script" path="{script_resource_path}" id="1_avatar"]\n\n[node name="Avatar" type="Node3D"]\nscript = ExtResource("1_avatar")\npackage_path = "avatar.json"\n\n[node name="Skeleton3D" type="Skeleton3D" parent="."]\n\n[node name="AvatarMesh" type="MeshInstance3D" parent="."]\n\n[node name="AnimationPlayer" type="AnimationPlayer" parent="."]\n''', encoding="utf-8")
    else:
        if (output / "project.godot").exists():
            (output / "project.godot").unlink()
        if (output / ".godot").is_dir():
            shutil.rmtree(output / ".godot")
        import_md5 = hashlib.md5(texture_resource_path.encode("utf-8")).hexdigest()
        ctex_path = f"res://.godot/imported/skin.base.m.jpg-{import_md5}.ctex"
        (output / "skin.base.m.jpg.import").write_text(f'''[remap]\n\nimporter="texture"\ntype="CompressedTexture2D"\nuid="uid://cfvxss24hipd2"\npath="{ctex_path}"\nmetadata={{\n"vram_texture": false\n}}\n\n[deps]\n\nsource_file="{texture_resource_path}"\ndest_files=["{ctex_path}"]\n\n[params]\n\ncompress/mode=0\ncompress/high_quality=false\ncompress/lossy_quality=0.7\ncompress/uastc_level=0\ncompress/rdo_quality_loss=0.0\ncompress/hdr_compression=1\ncompress/normal_map=0\ncompress/channel_pack=0\nmipmaps/generate=false\nmipmaps/limit=-1\nroughness/mode=0\nroughness/src_normal=""\nprocess/channel_remap/red=0\nprocess/channel_remap/green=1\nprocess/channel_remap/blue=2\nprocess/channel_remap/alpha=3\nprocess/fix_alpha_border=true\nprocess/premult_alpha=false\nprocess/normal_map_invert_y=false\nprocess/hdr_as_srgb=false\nprocess/hdr_clamp_exposure=false\nprocess/size_limit=0\ndetect_3d/compress_to=1\n''', encoding="utf-8")
        (output / "avatar.tscn").write_text(f'''[gd_scene load_steps=3 format=3]\n\n[ext_resource type="Script" path="{script_resource_path}" id="1_avatar"]\n[ext_resource type="Texture2D" path="{texture_resource_path}" id="2_skin"]\n\n[node name="Avatar" type="Node3D"]\nscript = ExtResource("1_avatar")\npackage_path = "avatar.json"\nskin_texture = ExtResource("2_skin")\n\n[node name="Skeleton3D" type="Skeleton3D" parent="."]\n\n[node name="AvatarMesh" type="MeshInstance3D" parent="."]\n\n[node name="AnimationPlayer" type="AnimationPlayer" parent="."]\n''', encoding="utf-8")
    return {"output_dir": str(output), "package": str(output / "avatar.json"), "package_sha256": hashlib.sha256(data).hexdigest(), "source_sha256": _sha(source_path), "bones": len(bones), "meshes": len(meshes), "animations": sorted(animations), "diagnostics": diagnostics}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--motion-dir", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(convert_avatar(args.source, args.output_dir, args.source_root, args.motion_dir), sort_keys=True, indent=2))
    except (OSError, ValueError, IndexError) as error:
        print(json.dumps({"error": str(error)}, sort_keys=True), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
