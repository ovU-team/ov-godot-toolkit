#!/usr/bin/env python3
"""Build deterministic, source-traceable static world placements.

The terrain converter owns source identity and object parsing. This adapter
only enriches its frozen WorldObjectRecord values and exports bounded static
DTS geometry; it never evaluates Torque commands or scripts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import struct
import zlib
from pathlib import Path, PurePosixPath
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from converters.content_names import WORLD, current_path  # noqa: E402
from converters.terrain.terrain_materials import decode_ter_v5, parse_world_records  # noqa: E402
from converters.terrain.liquids import convert_water_block  # noqa: E402
from converters.interiors.dif.reader import read_dif_bytes  # noqa: E402
from converters.images.texture_import_sidecar import write_mipmapped_texture_import_sidecar  # noqa: E402

from converters.packages.semantic_records import build_semantics
from converters.packages.source_blockers import emit_blockers, CLASSES as BLOCKER_CLASSES
from converters.packages import optimisation_passes

from converters.dtslib_loader import require_dtslib  # noqa: E402
require_dtslib()
from dtslib import PRIM_FAN, PRIM_NO_MATERIAL, PRIM_STRIP, PRIM_TYPE_MASK, read_shape_file  # noqa: E402

SCHEMA = "ovu.static-placement.v2"
RENDERABLE_REPRESENTATION = "ovu.renderable.v11"
SUPPORTED_METADATA = {"ClientEditSky", "ClientEditSun", "ClientEditPOI", "ClientEditPoiPoint", "ClientEditHomeArea", "ClientEditHomePoint"}
INTERIOR_CLASSES = {"InteriorInstance", "ClientEditInteriorInstance"}
INTERACTIVE_CLASS = "ClientEditInteractiveObject"
# Icefall holds stock Torque `TSStatic` objects beside the ClientEdit ones.
STATIC_CLASSES = {"ClientEditTSStatic", "TSStatic"}
# TSMesh types: 0 standard, 1 skin, 2 decal, 3 sorted. A sorted mesh keeps its
# vertices and primitives like a standard one (its extra data only orders
# translucent clusters); skin meshes keep the rest pose in initial_verts.
PLAIN_VERTEX_MESH_TYPES = (0, 3)
SUPPORTED_MESH_TYPES = (0, 1, 3)
SUPPORTED_IMAGES = {".png", ".jpg", ".jpeg", ".tga", ".bmp"}
# TSMaterialList flag bits as consumed by TSMesh::setMaterial (onverse.bin
# 0x8390f00) and TSMaterialList::read (0x838dd4a..0x838ddcc).
MAT_S_WRAP = 0x1
MAT_T_WRAP = 0x2
MAT_TRANSLUCENT = 0x4
MAT_ADDITIVE = 0x8
MAT_SUBTRACTIVE = 0x10
MAT_SELF_ILLUMINATING = 0x20
MAT_NEVER_ENV_MAP = 0x40
MAT_IFL_MATERIAL = 0x08000000
# TextureManager::loadBitmapInstance (0x80d1b50) default extension table at
# 0x8453afc. The ".alpha.jpg" companion is merged when a ".jpg" loads as RGB
# (0x80d1cdb). Texture/resource names are interned case-insensitively by
# StringTable::insert (0x80bd1d0, caseSens=0; hash table folds A-Z).
TORQUE_BITMAP_EXTENSIONS = ("", ".jpg", ".png", ".gif", ".bmp", "")
TORQUE_BITMAP_RESOURCES = {".jpg", ".png", ".gif", ".bmp", ".bm8"}
GODOT_IMPORTABLE_IMAGES = {".jpg", ".png", ".bmp"}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def canonical(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()


ASSET_ROOTS = ("~/data/live_assets/", "~/data/KrakroX/")


def safe_asset(reference: Any, archive_root: Path | None) -> Path | None:
    """Resolve a `~/data/...` reference to a file under one of ASSET_ROOTS.

    `~` is the mod root, so the original also loads `~/data/KrakroX/*`
    (Icefall's stock-class statics and interiors) from the same data folder.
    """
    prefix = next((p for p in ASSET_ROOTS if isinstance(reference, str) and reference.startswith(p)), None)
    if prefix is None or archive_root is None:
        return None
    rel = reference.removeprefix(prefix).replace("\\", "/")
    pure = PurePosixPath(rel)
    if pure.is_absolute() or not rel or any(part in ("", ".", "..") for part in pure.parts):
        return None
    root = (archive_root / prefix.removeprefix("~/").rstrip("/")).resolve()
    candidate = root.joinpath(*pure.parts)
    try:
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        return resolved
    except (OSError, RuntimeError):
        return None


def _v(value: Any, n: int, label: str) -> list[float]:
    if not isinstance(value, (list, tuple)) or len(value) != n:
        raise ValueError(f"{label} must contain {n} numbers")
    out = [float(x) for x in value]
    if not all(math.isfinite(x) for x in out):
        raise ValueError(f"{label} contains a non-finite number")
    return out


def adapt_transform(record: dict[str, Any]) -> dict[str, Any]:
    src = record.get("transform") or {}
    props = record.get("properties") or {}
    # Canonical terrain identity, spans, and chunk keys stay authoritative.
    # Require the authored values too: its current normalization may substitute
    # defaults for absent/malformed Torque fields.
    for key, size in (("position", 3), ("rotation", 4), ("scale", 3)):
        if key not in props:
            raise ValueError(f"missing authored {key}")
        _v(props[key], size, key)
    # The refreshed terrain record already applies the approved source-to-Godot
    # mapping. Preserve it exactly and retain terrain's separate raw source
    # transform; never apply axis conversion twice.
    if isinstance(record.get("source_transform"), dict):
        if record.get("transform_valid") is False or record["source_transform"].get("valid") is False:
            raise ValueError("terrain marks the source transform invalid")
        canonical = {
            "position": _v(src.get("position"), 3, "canonical position"),
            "rotation": _v(src.get("rotation"), 4, "canonical rotation"),
            "scale": _v(src.get("scale"), 3, "canonical scale"),
        }
        return {"source_transform": record["source_transform"], "transform": canonical}
    pos = _v(src.get("position"), 3, "position")
    rot = _v(src.get("rotation"), 4, "rotation")
    scale = _v(src.get("scale"), 3, "scale")
    axis = [rot[0], rot[2], -rot[1]]
    norm = math.sqrt(sum(x*x for x in axis))
    # Torque's AngAxisF->MatrixF path (0x8313df0 -> 0x8310820) yields the
    # right-handed rotation by -angle; see terrain _canonical_transform.
    angle = 0.0 - math.radians(rot[3])
    if abs(angle) > 1e-12:
        if norm < 1e-12:
            raise ValueError("non-zero rotation has a zero axis")
        axis = [x / norm for x in axis]
    else:
        axis, norm = [0.0, 1.0, 0.0], 0.0
    return {
        "source_transform": {"position": pos, "rotation_axis_angle_degrees": rot, "scale": scale},
        "transform": {"position": [pos[0], pos[2], -pos[1]], "rotation": [axis[0], axis[1], axis[2], angle], "scale": [scale[0], scale[2], scale[1]]},
    }


def reconcile_chunk_key(record: dict[str, Any]) -> str:
    """Validate terrain source XY buckets against adapted Godot X/-Z buckets."""
    source=record.get("source_transform") or {}
    raw=source.get("position")
    godot=(record.get("transform") or {}).get("position")
    if not isinstance(raw,(list,tuple)) or len(raw)!=3 or not isinstance(godot,(list,tuple)) or len(godot)!=3:
        raise ValueError("chunk key frame requires finite source and canonical positions")
    raw_xy=(math.floor(float(raw[0])/256),math.floor(float(raw[1])/256))
    godot_xz=(math.floor(float(godot[0])/256),math.floor(-float(godot[2])/256))
    if raw_xy!=godot_xz:
        raise ValueError("source XY and Godot X/-Z chunk frames disagree")
    calculated=f"{raw_xy[0]}:{raw_xy[1]}"; original=record.get("chunk_key")
    if original!=calculated:
        record["source_chunk_key"]=original
        record["chunk_key"]=calculated
        record.setdefault("diagnostics",[]).append({"level":"warning","code":"chunk_key_reconciled","source_chunk_key":original,"chunk_key":calculated,"basis":"floor(source_x/256):floor(source_y/256)=floor(godot_x/256):floor(-godot_z/256)"})
    record["chunk_key_frame"]="source_xy_256_equal_godot_x_neg_z_256"
    return calculated


def _rotate(q: tuple[float, float, float, float], v: list[float]) -> list[float]:
    x, y, z, w = q
    # q*v*q^-1
    t = [2.0*(y*v[2]-z*v[1]), 2.0*(z*v[0]-x*v[2]), 2.0*(x*v[1]-y*v[0])]
    return [v[0]+w*t[0]+(y*t[2]-z*t[1]), v[1]+w*t[1]+(z*t[0]-x*t[2]), v[2]+w*t[2]+(x*t[1]-y*t[0])]


MESH_BILLBOARD = 0x80000000
MESH_BILLBOARD_Z = 0x20000000


def _billboard_kind(mesh: Any) -> str | None:
    """How the 2015 client turns a mesh towards the camera: None, "full" or "z".

    Mesh flags sit at mesh+4: bit 31 is the billboard flag and, with bit 29 also set, the turn is about the object's up axis only
    (renderers 0x61d920 full, 0x61d9a0 z-axis; tested at 0x61e870 and 0x621460). Bit 29 alone does nothing.
    """
    flags = int(mesh.flags)
    if not flags & MESH_BILLBOARD: return None
    return "z" if flags & MESH_BILLBOARD_Z else "full"


def _node_pose(shape: Any, index: int) -> tuple[list[float], tuple[float, float, float, float]]:
    if index == -1:
        # An object attached to no node (skinned meshes are driven by bones) sits in model space.
        return [0.0, 0.0, 0.0], (0.0, 0.0, 0.0, 1.0)
    if index < 0 or index >= len(shape.nodes):
        raise ValueError("DTS object has invalid node index")
    # node_uniform_scales / node_aligned_scales / node_arbitrary_scale_factors are the
    # keyframe pools that sequences index (dtslib mapping/sequences.py appends to them
    # per sequence); a node has no default scale, so they never affect the rest pose.
    chain: list[int] = []
    n = index
    while n >= 0:
        if n in chain:
            raise ValueError("cyclic DTS node hierarchy")
        chain.append(n)
        n = int(shape.nodes[n].parent_index)
    pos = [0.0, 0.0, 0.0]
    quat = (0.0, 0.0, 0.0, 1.0)
    for ni in reversed(chain):
        qraw = shape.default_rotations[ni].normalized_floats() if ni < len(shape.default_rotations) else (0, 0, 0, 1)
        q = (-qraw[0], -qraw[1], -qraw[2], qraw[3])
        local = [float(v) for v in shape.default_translations[ni]] if ni < len(shape.default_translations) else [0.0, 0.0, 0.0]
        pos = [a+b for a,b in zip(_rotate(quat, local), pos)]
        # parent * local quaternion
        x1,y1,z1,w1=quat; x2,y2,z2,w2=q
        quat=(w1*x2+x1*w2+y1*z2-z1*y2, w1*y2-x1*z2+y1*w2+z1*x2, w1*z2+x1*y2-y1*x2+z1*w2, w1*w2-x1*x2-y1*y2-z1*z2)
        qn=math.sqrt(sum(x*x for x in quat)); quat=tuple(x/qn for x in quat)
    return pos, quat


def _triangles(mesh: Any, vertex_count: int) -> list[tuple[int, list[int]]]:
    surfaces=[]
    for prim in mesh.primitives:
        start=int(prim.start); inds=[int(i) for i in mesh.indices[start:start+int(prim.num_elements)]]
        mode=int(prim.mat_index)&PRIM_TYPE_MASK; tris=[]
        if mode == PRIM_STRIP:
            for i in range(len(inds)-2):
                a,b,c=inds[i:i+3]
                if i&1: a,b=b,a
                if len({a,b,c})==3: tris.append((a,b,c))
        elif mode == PRIM_FAN:
            for i in range(1,len(inds)-1): tris.append((inds[0],inds[i],inds[i+1]))
        else:
            if len(inds)%3: raise ValueError("incomplete triangle index triplet")
            tris += [tuple(inds[i:i+3]) for i in range(0,len(inds),3)]
        if any(i<0 or i>=vertex_count for tri in tris for i in tri): raise ValueError("invalid DTS vertex index")
        surfaces.append((int(prim.mat_index)&0x0fffffff,tris))
    return surfaces


def _detail_table(shape: Any) -> list[dict[str, Any]]:
    return [{"detail_index": i, "name": shape.name(d.name_index),
             "sub_shape_num": int(d.sub_shape_num),
             "object_detail_num": int(d.object_detail_num), "size": float(d.size),
             "average_error": float(d.average_error), "max_error": float(d.max_error),
             "poly_count": int(d.poly_count)} for i, d in enumerate(shape.details)]


def _detail_mesh_indices(shape: Any, detail: dict[str, Any]) -> list[dict[str, Any]]:
    rows=[]
    subshape=int(detail["sub_shape_num"]); detail_num=int(detail["object_detail_num"])
    if subshape < 0 or subshape >= len(shape.sub_shape_first_object):
        return rows
    first=int(shape.sub_shape_first_object[subshape]); count=int(shape.sub_shape_num_objects[subshape])
    for oi in range(first, min(first+count,len(shape.objects))):
        obj=shape.objects[oi]
        slot=int(obj.start_mesh_index)+detail_num
        if detail_num >= int(obj.num_meshes):
            continue
        mesh=shape.meshes[slot] if 0 <= slot < len(shape.meshes) else None
        rows.append({"object_index":oi,"object_name":shape.name(obj.name_index),
                     "mesh_index":slot,"mesh_present":mesh is not None,"mesh_slot_valid":0 <= slot < len(shape.meshes)})
    return rows


def _collision_details(shape: Any) -> list[dict[str, Any]]:
    return [{**detail,"object_meshes":_detail_mesh_indices(shape,detail)}
            for detail in _detail_table(shape)
            if detail["name"].casefold().startswith("collision-")]


def _material_policy(flags: int, alpha: dict[str, Any] | None = None, ifl_resolved: bool = False) -> tuple[str,str,str,list[dict[str,Any]]]:
    """Render policy decided by DTS material flags exactly as TSMesh::setMaterial.

    onverse.bin 0x8390f00: Translucent (0x4) enables GL_BLEND and disables depth
    writes; then Additive (0x8) -> glBlendFunc(SRC_ALPHA, ONE) at 0x8391977,
    else Subtractive (0x10) -> (ZERO, ONE_MINUS_SRC_COLOR) at 0x83910ab, else
    (SRC_ALPHA, ONE_MINUS_SRC_ALPHA) at 0x8391926. Without Translucent the
    blend is disabled (0x83913f8) and Additive/Subtractive are ignored. When
    NeverEnvMap (0x40) is set on a non-translucent material, 0x8391620 enables
    GL_ALPHA_TEST with glAlphaFunc(GL_GREATER, 0.5); otherwise alpha testing is
    disabled (0x839102c). Texture alpha statistics do not change this choice,
    so they are retained as metadata only.
    """
    if flags & MAT_IFL_MATERIAL and not ifl_resolved:
        return "unresolved","ifl_material","low",[{"code":"material_ifl_animation_unsupported","message":"The IFL frame list could not be resolved to a texture; the material stays blocked."}]
    if flags & MAT_TRANSLUCENT:
        if flags & MAT_ADDITIVE:
            return "additive","dts_translucent_additive_flags_glBlendFunc_src_alpha_one","high",[]
        if flags & MAT_SUBTRACTIVE:
            return "unresolved","dts_translucent_subtractive_flags","low",[{"code":"material_subtractive_unsupported","message":"Torque subtractive blending (ZERO, ONE_MINUS_SRC_COLOR) has no exact StandardMaterial3D equivalent."}]
        return "blend","dts_translucent_flag_glBlendFunc_src_alpha_one_minus_src_alpha","high",[]
    if flags & MAT_NEVER_ENV_MAP:
        return "cutout","dts_never_env_map_opaque_alpha_test_greater_0_5","high",[]
    return "opaque","dts_opaque_flags_blend_and_alpha_test_disabled","high",[]


# TSShape::readIflMaterials (2015 client 0x6277e0): one row per non-empty line of the .ifl,
# "<bitmap>[.ext] [dwell]"; dwell defaults to 1 when absent or zero. Row end times are the
# cumulative dwell count times the float 0x78ea70 (0.03333333507180214, about 1/30 s).
IFL_SECONDS_PER_DWELL = struct.unpack("<d", bytes.fromhex("000000201111a13f"))[0]


def _f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def parse_ifl(text: str) -> list[dict[str, Any]]:
    """Parse an IFL file the way TSShape::readIflMaterials does (0x6277e0)."""
    rows: list[dict[str, Any]] = []
    cumulative = 0
    for line in text.splitlines():
        line = line.replace("\t", " ").lstrip(" ")
        if not line:
            continue
        name, _, rest = line.partition(" ")
        rest = rest.lstrip(" ")
        digits = re.match(r"[+-]?\d+", rest)
        dwell = int(digits.group()) if digits else 0
        if dwell == 0:
            dwell = 1
        name = name.split(".", 1)[0]
        if not name:
            continue
        cumulative += dwell
        rows.append({"name": name, "dwell": dwell, "end_seconds": _f32(_f32(float(cumulative)) * _f32(IFL_SECONDS_PER_DWELL))})
    return rows


def ifl_frame_at(rows: list[dict[str, Any]], seconds: float) -> int:
    """Frame TSShapeInstance::animateIfls (0x615330) shows at sequence time `seconds`.

    The first row whose cumulative end time is not before the time; a time past the
    last end time wraps by whole multiples of the total.
    """
    total = rows[-1]["end_seconds"]
    if seconds > total > 0:
        seconds = seconds - total * math.floor(seconds / total)
    for index, row in enumerate(rows):
        if seconds <= row["end_seconds"]:
            return index
    return len(rows) - 1


def _find_ifl(shape_path: Path, name: str) -> Path | None:
    """The .ifl is opened as "<shape directory>/<name>" (0x6277e0); match case-insensitively."""
    wanted = name.replace("\\", "/").casefold()
    folder = shape_path.parent
    try:
        for entry in folder.iterdir():
            if entry.name.casefold() == wanted and entry.is_file():
                return entry
    except OSError:
        return None
    return None


def _ifl_animation(shape: Any, shape_path: Path, slot: int) -> tuple[int, str, list[dict[str, Any]]] | None:
    """(ifl index, ifl file name, parsed rows) for the IFL material that drives `slot`."""
    for index, entry in enumerate(shape.ifl_materials):
        raw = entry.raw if hasattr(entry, "raw") else entry
        if int(raw[1]) != slot:
            continue
        name = str(shape.names[int(raw[0])])
        path = _find_ifl(shape_path, name)
        if path is None:
            return None
        rows = parse_ifl(path.read_text(encoding="latin-1"))
        return (index, name, rows) if rows else None
    return None


def _ifl_record(ifl: tuple[int, str, list[dict[str, Any]]], lookups: list[dict[str, Any]], asset_dir: Path, shape_path: Path) -> dict[str, Any]:
    """Copy each resolved frame texture beside the mesh and describe the frame timeline.

    The timeline is source data for a runtime to play (frame = ifl_frame_at at the time of the
    driving sequence); the static material uses frame 0.
    """
    tex_dir = asset_dir / "textures"; tex_dir.mkdir(exist_ok=True)
    frames: list[dict[str, Any]] = []; unresolved: list[str] = []
    for row, lookup in zip(ifl[2], lookups):
        frame = {"name": row["name"], "dwell": row["dwell"], "end_seconds": row["end_seconds"], "export_path": None}
        tex = lookup.get("path") if lookup["status"] == "resolved" else None
        if tex is not None and tex.suffix.lower() in GODOT_IMPORTABLE_IMAGES and not lookup.get("alpha_companion"):
            out = tex_dir / (sha(tex) + tex.suffix.lower())
            if not out.exists(): shutil.copyfile(tex, out)
            write_mipmapped_texture_import_sidecar(out)
            frame["export_path"] = f"textures/{out.name}"
        else:
            unresolved.append(row["name"])
        frames.append(frame)
    return {"ifl_file": ifl[1], "ifl_index": ifl[0], "frames": frames, "total_seconds": frames[-1]["end_seconds"],
            "unresolved_frames": unresolved,
            "timing": {"seconds_per_dwell": IFL_SECONDS_PER_DWELL, "dwell_source": "TSShape::readIflMaterials 0x6277e0 (constant 0x78ea70)",
                       "frame_selection": "TSShapeInstance::animateIfls 0x615330: first row with sequence time <= end_seconds, wrapping by the total"}}


def _material_render_options(flags: int) -> dict[str, Any]:
    """Secondary state from TSMesh::setMaterial that maps onto StandardMaterial3D."""
    options: dict[str, Any] = {"unshaded": bool(flags & MAT_SELF_ILLUMINATING),
                               "texture_repeat": bool(flags & (MAT_S_WRAP | MAT_T_WRAP))}
    # 0x83910f5/0x839111d: GL_TEXTURE_WRAP_S/T = GL_REPEAT when the bit is set,
    # else GL_CLAMP. Godot has one repeat flag for both axes.
    if bool(flags & MAT_S_WRAP) != bool(flags & MAT_T_WRAP):
        options["diagnostic"]={"code":"texture_wrap_axes_differ","message":"Torque wraps S and T independently; Godot repeat is enabled for both axes."}
    return options


class TorqueTextureIndex(dict):
    """Case-insensitive view of one Torque mod tree (for example onverse/).

    Keys are lower-cased Torque resource paths such as
    "onverse/data/live_assets/black.jpg"; values are the matching files.
    """

    def __init__(self, root: Path | None = None) -> None:
        super().__init__()
        self.root=root.resolve() if root is not None else None
        self.mod=self.root.name if self.root is not None else ""

    def resource_path(self, path: Path) -> str | None:
        if self.root is None: return None
        try: rel=path.resolve().relative_to(self.root)
        except (ValueError, OSError): return None
        return f"{self.mod}/{rel.as_posix()}"


def _discover_textures(root: Path | None) -> TorqueTextureIndex:
    found=TorqueTextureIndex(root)
    if root is None or not (root/"data/live_assets").is_dir(): return found
    base=found.root
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            path=Path(dirpath)/name
            if path.suffix.lower() not in TORQUE_BITMAP_RESOURCES or not path.is_file(): continue
            key=f"{found.mod}/{path.relative_to(base).as_posix()}".lower()
            found.setdefault(key,[]).append(path.resolve())
    return found


def resolve_torque_texture(index: dict[str, list[Path]], shape_path: Path, material_name: str) -> dict[str, Any]:
    """Resolve a DTS material basename the way the client loads it.

    MaterialList::loadMaterial (0x80d7cc0) builds "%s/%s" from the shape's
    resource directory and the material name, then TextureManager::loadTexture
    (0x80d4610) tries loadBitmapInstance(name, false) (extension table
    0x8453afc) and, on failure, retries with the file moved one directory up
    (0x80d4731..0x80d4794). The walk stops once the directory part has no '/'
    left, so the mod root ("onverse/<name>") is the last directory searched.
    """
    attempts: list[str]=[]
    if not material_name:
        return {"status":"material_name_empty","attempts":attempts}
    shape_resource=index.resource_path(shape_path) if isinstance(index,TorqueTextureIndex) else None
    if shape_resource is None:
        return {"status":"texture_missing","attempts":attempts,"reason":"shape is outside the indexed Torque mod tree"}
    return _walk_torque_texture(index,shape_resource.rsplit("/",1)[0]+"/"+material_name.replace("\\","/"),attempts)


def resolve_torque_resource(index: dict[str, list[Path]], reference: str) -> dict[str, Any]:
    """Resolve a full texture reference such as a datablock or TSStatic `textureFile` the way the client loads it.

    TextureManager::loadTexture (0x66adb0 -> 0x66aad0): the name as given, then each of the bitmap extensions
    appended, then the immediate parent directory dropped (a/b/c/f.png -> a/b/f.png) and the same tries again,
    until the name has no second '/'. A leading "~/" is the mod root. Case-insensitive. A missing file returns
    status "texture_missing"; the original then assigns nothing (0x62c2a0) and logs "Could not locate texture".
    """
    attempts: list[str]=[]
    mod=getattr(index,"mod","")
    name=str(reference).replace("\\","/")
    if name.startswith("~/"): name=mod+"/"+name[2:]
    if not name or not mod: return {"status":"texture_missing","attempts":attempts,"reason":"no indexed Torque mod tree"}
    return _walk_torque_texture(index,name,attempts)


def resolve_torque_texture_file(index: dict[str, list[Path]], reference: str) -> dict[str, Any]:
    """resolve_torque_resource plus the export limits: a hit that Godot cannot import, or that needs an
    alpha companion, is reported as unusable (status "texture_unusable") so the shape keeps its own textures."""
    lookup=resolve_torque_resource(index,reference)
    if lookup["status"]!="resolved": return lookup
    if lookup.get("alpha_companion"): return {**lookup,"status":"texture_unusable","reason":"texture_alpha_companion_unsupported"}
    if lookup["path"].suffix.lower() not in GODOT_IMPORTABLE_IMAGES: return {**lookup,"status":"texture_unusable","reason":"texture_format_not_godot_importable"}
    return lookup


def _walk_torque_texture(index: dict[str, list[Path]], current: str, attempts: list[str]) -> dict[str, Any]:
    while True:
        for ext in TORQUE_BITMAP_EXTENSIONS:
            candidate=current+ext
            if candidate in attempts: continue
            attempts.append(candidate)
            if Path(candidate).suffix.lower() not in TORQUE_BITMAP_RESOURCES: continue
            hits=index.get(candidate.lower(),[])
            if len(hits)>1:
                return {"status":"texture_ambiguous","attempts":attempts,"resource_path":candidate,"candidate_count":len(hits)}
            if hits:
                result={"status":"resolved","attempts":attempts,"resource_path":candidate,"path":hits[0]}
                if candidate.lower().endswith(".jpg") and index.get(current.lower()+".alpha.jpg"):
                    result["alpha_companion"]=current+".alpha.jpg"
                return result
        slash=current.rfind("/")
        if slash<0: break
        head,name=current[:slash],current[slash+1:]
        parent=head.rfind("/")
        if parent<0: break
        current=head[:parent+1]+name
    return {"status":"texture_missing","attempts":attempts}


def _png_alpha_facts(path: Path) -> dict[str, Any]:
    """Read PNG dimensions and exact alpha statistics without image libraries."""
    raw = path.read_bytes()
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("invalid PNG signature")
    pos=8; width=height=color_type=bit_depth=interlace=None; compressed=[]; has_trns=False
    while pos+12 <= len(raw):
        length=struct.unpack_from(">I",raw,pos)[0]; kind=raw[pos+4:pos+8]
        data=raw[pos+8:pos+8+length]
        if len(data)!=length: raise ValueError("truncated PNG chunk")
        if kind==b"IHDR":
            width,height,bit_depth,color_type,_,_,interlace=struct.unpack(">IIBBBBB",data)
        elif kind==b"IDAT": compressed.append(data)
        elif kind==b"tRNS": has_trns=True
        elif kind==b"IEND": break
        pos += 12+length
    if not width or not height:
        raise ValueError("PNG dimensions are missing")
    if interlace != 0:
        return {"width":width,"height":height,"alpha_channel_present": color_type in (4,6) or has_trns,"alpha_stats":None,"diagnostic":"png_interlaced_alpha_statistics_unsupported"}
    if has_trns:
        return {"width":width,"height":height,"alpha_channel_present":True,"alpha_stats":None,"diagnostic":"png_trns_alpha_statistics_unsupported"}
    if bit_depth!=8 or color_type not in (0,2,4,6):
        return {"width":width,"height":height,"alpha_channel_present": color_type in (4,6),"alpha_stats":None,"diagnostic":"png_alpha_statistics_unsupported_encoding"}
    channels={0:1,2:3,4:2,6:4}[color_type]; bpp=channels; stride=width*channels
    decoded=zlib.decompress(b"".join(compressed)); expected=height*(stride+1)
    if len(decoded)!=expected: raise ValueError("PNG decompressed size mismatch")
    prev=bytearray(stride); alpha=[]; offset=0
    for _ in range(height):
        filt=decoded[offset]; offset+=1; scan=bytearray(decoded[offset:offset+stride]); offset+=stride
        for i in range(stride):
            left=scan[i-bpp] if i>=bpp else 0; up=prev[i]; ul=prev[i-bpp] if i>=bpp else 0
            if filt==1: scan[i]=(scan[i]+left)&255
            elif filt==2: scan[i]=(scan[i]+up)&255
            elif filt==3: scan[i]=(scan[i]+((left+up)//2))&255
            elif filt==4:
                p=left+up-ul; pa=abs(p-left); pb=abs(p-up); pc=abs(p-ul)
                predictor=left if pa<=pb and pa<=pc else up if pb<=pc else ul
                scan[i]=(scan[i]+predictor)&255
            elif filt!=0: raise ValueError("unsupported PNG filter")
        if color_type in (4,6): alpha.extend(scan[channels-1::channels])
        prev=scan
    stats=None if not alpha else {"min":min(alpha),"max":max(alpha),"zero_count":sum(v==0 for v in alpha),"partial_count":sum(0<v<255 for v in alpha),"opaque_count":sum(v==255 for v in alpha)}
    return {"width":width,"height":height,"alpha_channel_present":bool(alpha),"alpha_stats":stats}


def _texture_facts(path: Path) -> dict[str, Any]:
    suffix=path.suffix.lower()
    if suffix==".png": return _png_alpha_facts(path)
    if suffix in (".jpg", ".jpeg"):
        # JPEG has no alpha channel by definition. Dimensions are read from SOF.
        raw=path.read_bytes(); pos=2; dims=None
        while pos+4<=len(raw):
            if raw[pos]!=0xff: pos+=1; continue
            marker=raw[pos+1]; pos+=2
            if marker in (0xd8,0xd9) or 0xd0<=marker<=0xd7: continue
            if pos+2>len(raw): break
            size=int.from_bytes(raw[pos:pos+2],"big")
            if marker in (0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf) and size>=7:
                dims=(int.from_bytes(raw[pos+3:pos+5],"big"),int.from_bytes(raw[pos+5:pos+7],"big")); break
            pos+=size
        return {"width":dims[1] if dims else None,"height":dims[0] if dims else None,"alpha_channel_present":False,"alpha_stats":None}
    if suffix==".tga":
        raw=path.read_bytes()
        if len(raw)>=18:
            w=int.from_bytes(raw[12:14],"little"); h=int.from_bytes(raw[14:16],"little"); bits=raw[16]; typ=raw[2]
            if bits==32 and typ in (2,10):
                # Decode alpha bytes from uncompressed or RLE true-color pixels.
                offset=18+raw[0]; pixels=[]
                if typ==2:
                    pixels=list(raw[offset+3:offset+w*h*4:4])
                else:
                    end=offset+w*h*4
                    while offset<min(len(raw),end) and len(pixels)<w*h:
                        header=raw[offset]; offset+=1; count=(header&127)+1
                        if header&128:
                            px=raw[offset:offset+4]; offset+=4; pixels.extend([px[3]]*count)
                        else:
                            block=raw[offset:offset+count*4]; offset+=count*4; pixels.extend(block[3::4])
                return {"width":w,"height":h,"alpha_channel_present":True,"alpha_stats":{"min":min(pixels),"max":max(pixels),"zero_count":sum(v==0 for v in pixels),"partial_count":sum(0<v<255 for v in pixels),"opaque_count":sum(v==255 for v in pixels)}}
            return {"width":w,"height":h,"alpha_channel_present":False,"alpha_stats":None}
    if suffix==".bmp":
        raw=path.read_bytes()
        if len(raw)>=26 and raw[:2]==b"BM":
            w=int.from_bytes(raw[18:22],"little",signed=True); h=abs(int.from_bytes(raw[22:26],"little",signed=True))
            return {"width":abs(w),"height":h,"alpha_channel_present":None,"alpha_stats":None,"diagnostic":"bmp_alpha_channel_not_resolved"}
    return {"width":None,"height":None,"alpha_channel_present":None,"alpha_stats":None,"diagnostic":"texture_alpha_format_unsupported"}


def _godot_material(path: Path, policy: str, texture_ref: str | None, *, unshaded: bool = False, texture_repeat: bool = True) -> None:
    lines=['[gd_resource type="StandardMaterial3D" format=3]','']
    if texture_ref: lines += [f'[ext_resource type="Texture2D" path="{texture_ref}" id="1"]','']
    lines += ['[resource]']
    # Godot BaseMaterial3D: TRANSPARENCY_ALPHA=1, TRANSPARENCY_ALPHA_SCISSOR=2,
    # BLEND_MODE_ADD=1 (src_alpha, one), SHADING_MODE_UNSHADED=0.
    if policy in ("blend","additive"): lines.append("transparency = 1")
    if policy=="cutout": lines += ["transparency = 2","alpha_scissor_threshold = 0.5"]
    if policy=="additive": lines.append("blend_mode = 1")
    if unshaded: lines.append("shading_mode = 0")
    # Torque culls back faces with glFrontFace(GL_CW) for TS meshes; Godot's
    # default back-face culling with clockwise front faces matches it.
    if texture_ref: lines.append('albedo_texture = ExtResource("1")')
    if not texture_repeat: lines.append("texture_repeat = false")
    path.write_text("\n".join(lines)+"\n",encoding="utf-8")


def _obj_triangles_by_slot(obj_path: Path) -> dict[int, int]:
    """Triangles per material slot of an exported mesh.obj (faces after each `usemtl material_<slot>`). O(lines)."""
    counts: dict[int, int] = {}; slot = None
    if not obj_path.is_file(): return counts
    for line in obj_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("usemtl material_"): slot = int(line[len("usemtl material_"):])
        elif line.startswith("f ") and slot is not None: counts[slot] = counts.get(slot, 0) + 1
    return counts


def apply_material_passes(asset: dict[str, Any], out_world: Path, passes: tuple) -> list[dict[str, Any]]:
    """Run the optimisation passes (UNB-222) over one exported DTS asset and return its change rows for the report.

    The asset's material resources are rewritten from the policy in force after the passes, and its metadata file is
    rewritten when the records changed. With no passes this restores an asset optimised by an earlier run in the same
    output folder and otherwise writes nothing, so a conversion without passes stays byte-identical to one made before
    passes existed. Each row carries the asset hash, the source reference and, before and after, the policy and the
    surface, triangle and texel counts the change covers. O(materials); the mesh is read once only when a row exists.
    """
    materials = asset.get("materials") or []
    if "error" in asset or not materials: return []
    had = any("effective_policy" in m for m in materials)
    if not passes and not had: return []
    rows = optimisation_passes.optimise_materials(materials, passes)
    changed_slots = {row["material_slot"] for row in rows}
    override = asset.get("texture_override")
    asset_key_ = override["asset_key"] if override else asset["source"]["sha256"]
    meta_file = out_world / ("variants" if override else "assets") / (asset_key_ + ".json")
    asset_dir = out_world / "renderables" / asset_key_
    for material in materials:
        if not material.get("godot_resource") or not (had or material["material_slot"] in changed_slots): continue
        texture = material["texture"]; options = material.get("render_options") or {}
        _godot_material(out_world / material["godot_resource"], material.get("effective_policy", material["declared_policy"]),
                        (Path("../") / texture["export_path"]).as_posix(), unshaded=bool(options.get("unshaded")), texture_repeat=bool(options.get("texture_repeat", True)))
    meta_file.write_bytes(canonical(asset))
    triangles = _obj_triangles_by_slot(asset_dir / "mesh.obj") if rows else {}
    for row in rows:
        texture = next(m for m in materials if m["material_slot"] == row["material_slot"])["texture"]
        counts = {"surfaces": 1, "triangles": triangles.get(row["material_slot"], 0),
                  "texels": (texture.get("width") or 0) * (texture.get("height") or 0)}
        row["before"].update(counts); row["after"].update(counts)
        row["asset_sha256"] = asset["source"]["sha256"]; row["source_reference"] = asset["source"]["reference"]
        if override: row["texture_file"] = override["reference"]
    return rows


def _collision_asset_status(details: list[dict[str, Any]]) -> str:
    """Asset collision status from its Collision-* detail statuses.

    A TSStatic collides with the union of its Collision-* details; a detail
    with no polygons ("empty") adds nothing and is skipped. Any detail whose
    geometry cannot be read blocks the asset, so no partial shape is emitted.
    """
    statuses={d.get("status") for d in details}
    if not details: return "unsupported"
    if "blocked" in statuses: return "blocked"
    return "source" if "source" in statuses else "empty"


def _godot_concave_shape(path: Path, triangles: list[tuple[int,int,int]], vertices: list[list[float]]) -> None:
    points=[]
    for tri in triangles:
        points.extend(vertices[i-1] for i in tri)
    packed=", ".join("%.9g"%c for v in points for c in v)
    path.write_text('[gd_resource type="ConcavePolygonShape3D" format=3]\n\n[resource]\nbackface_collision = true\ndata = PackedVector3Array('+packed+')\n',encoding="utf-8")


def _write_obj_import_sidecar(path: Path) -> Path:
    """Disable lossy OBJ defaults for source-sensitive converted geometry."""
    sidecar=path.with_name(path.name+".import")
    parameter_lines=[
        "generate_tangents=true",
        "generate_lods=false",
        "generate_shadow_mesh=true",
        "generate_lightmap_uv2=false",
        "generate_lightmap_uv2_texel_size=0.2",
        "scale_mesh=Vector3(1, 1, 1)",
        "offset_mesh=Vector3(0, 0, 0)",
        "force_disable_mesh_compression=true",
    ]
    existing=sidecar.read_text(encoding="utf-8").splitlines() if sidecar.is_file() else []
    section_start=next((i for i,line in enumerate(existing) if line.strip()=="[params]"),None)
    if section_start is None:
        existing=['[remap]','importer="wavefront_obj"','type="Mesh"','','[params]']
        section_start=len(existing)-1
    section_end=next((i for i in range(section_start+1,len(existing)) if existing[i].startswith("[")),len(existing))
    managed_keys={line.partition("=")[0] for line in parameter_lines}
    unrelated=[line for line in existing[section_start+1:section_end]
               if not any(line.startswith(key+"=") for key in managed_keys)]
    normalized=existing[:section_start+1]+parameter_lines+unrelated+existing[section_end:]
    sidecar.write_text("\n".join(normalized).rstrip()+"\n",encoding="utf-8")
    return sidecar


def asset_key(shape_sha256: str, texture_sha256: str | None = None) -> str:
    """Identity of one exported renderable: the shape alone, or a (shape, retexture) pair.

    A shape without an override keeps its own SHA-256 (existing output paths do not move); a retextured
    shape is a different mesh export, so the pair is hashed into a new 64-hex key.
    """
    if texture_sha256 is None: return shape_sha256
    return hashlib.sha256(f"{shape_sha256}:{texture_sha256}".encode()).hexdigest()


def export_dts(path: Path, source_ref: str, out_world: Path, texture_index: dict[str,list[Path]], texture_override: dict[str,Any] | None=None) -> dict[str,Any]:
    """Export one DTS; texture_index comes from _discover_textures (Torque lookup).

    texture_override is a resolved lookup (resolve_torque_resource, status "resolved") for a textureFile. It
    replaces the texture of every material slot, keeping each slot's flags, as the 2015 client does when an
    InteractiveObjectData datablock (onNewDataBlock 0x51cbe0 reads +0x274) or a TSStatic (onAdd 0x4c18d0 reads
    +0x280) names one and calls 0x62c2a0 for the shape instance. Only the drawn variant is keyed by
    asset_key(shape, texture): it lands in renderables/<key>/ and variants/<key>.json, never in assets/, so
    the shape's own metadata, source.sha256 and collision are untouched. One extra O(V) export per distinct
    pair (V = vertices of the shape), nothing at run time. 0x62c2a0 replaces every material-list entry that has a
    name, which includes any IFL frame entries; whether the IFL updater then rewrites the slot is unconfirmed
    (the updater was not found in the executable). Here the slot's flags are kept and it shows the override
    as one static texture, which is also what an updater copying those replaced frame entries would show.
    """
    digest=sha(path)
    override_file=texture_override["path"] if texture_override is not None else None
    key=asset_key(digest,sha(override_file) if override_file is not None else None)
    asset_dir=out_world/"renderables"/key
    obj_path=asset_dir/"mesh.obj"; mtl_path=asset_dir/"mesh.mtl"; meta_path=out_world/("variants" if texture_override is not None else "assets")/(key+".json")
    if meta_path.exists():
        cached=json.loads(meta_path.read_text())
        # Material sidecars are part of the repaired representation; discard
        # pre-repair cache entries instead of silently returning stale assets.
        if cached.get("representation")==RENDERABLE_REPRESENTATION and "materials" in cached and "conversion_blockers" in cached and "skipped_empty_details" in cached.get("collision",{}):
            if not cached.get("collision_only") and cached["mesh"]["obj"]: _write_obj_import_sidecar(obj_path)
            for part_doc in cached["mesh"].get("billboard_parts", []):
                _write_obj_import_sidecar(out_world / part_doc["obj"])
            for frame in (cached["mesh"].get("uv_animation") or {}).get("frame_meshes", []):
                _write_obj_import_sidecar(out_world / frame["path"])
            return cached
    shape=read_shape_file(path)
    if any(m is not None and int(m.mesh_type) not in SUPPORTED_MESH_TYPES for m in shape.meshes):
        raise ValueError("unsupported DTS mesh type (decal/sorted/other)")
    detail_rows=_detail_table(shape); collision_rows=_collision_details(shape)
    render_detail=next((d for d in sorted(detail_rows,key=lambda x:(-x["size"],x["detail_index"]))
                        if not d["name"].casefold().startswith("collision-") and d["size"]>=0),None)
    render_mesh_refs=_detail_mesh_indices(shape,render_detail) if render_detail else []
    render_mesh_indices={m["mesh_index"] for m in render_mesh_refs if m["mesh_present"]}
    collision_mesh_indices={m["mesh_index"] for row in collision_rows for m in row["object_meshes"] if m["mesh_present"]}
    collision_vertices=[]; collision_faces=[]; collision_meshes=[]; collision_diagnostics=[]
    for detail in collision_rows:
        detail_triangles=0; detail_meshes=[]; detail_geometry_blocked=False
        for ref in detail["object_meshes"]:
            if not ref["mesh_present"]:
                collision_diagnostics.append({"code":"collision_mesh_empty","detail_index":detail["detail_index"],"mesh_index":ref["mesh_index"],"object_index":ref["object_index"]})
                # Torque skips authored null slots; invalid indices remain blocked.
                detail_geometry_blocked=detail_geometry_blocked or not ref["mesh_slot_valid"]
                continue
            mesh=shape.meshes[ref["mesh_index"]]
            if mesh is None or int(mesh.mesh_type) not in SUPPORTED_MESH_TYPES:
                collision_diagnostics.append({"code":"collision_mesh_unsupported","detail_index":detail["detail_index"],"mesh_index":ref["mesh_index"],"object_index":ref["object_index"]})
                detail_geometry_blocked=True
                continue
            vs=mesh.verts if int(mesh.mesh_type) in PLAIN_VERTEX_MESH_TYPES else mesh.initial_verts
            if not vs:
                collision_diagnostics.append({"code":"collision_mesh_empty","detail_index":detail["detail_index"],"mesh_index":ref["mesh_index"],"object_index":ref["object_index"]})
                detail_geometry_blocked=True
                continue
            obj=shape.objects[ref["object_index"]]; node_pos,node_q=_node_pose(shape,int(obj.node_index)); base=len(collision_vertices)
            for v in vs:
                p=[float(c) for c in v]; p=[a+b for a,b in zip(_rotate(node_q,p),node_pos)]
                collision_vertices.append([p[0],p[2],-p[1]])
            for _,tris in _triangles(mesh,len(vs)):
                for tri in tris: collision_faces.append((base+tri[0]+1,base+tri[1]+1,base+tri[2]+1))
            triangles=sum(len(x[1]) for x in _triangles(mesh,len(vs)))
            detail_triangles+=triangles
            detail_meshes.append({"detail_index":detail["detail_index"],"detail_name":detail["name"],"object_index":ref["object_index"],"object_name":ref["object_name"],"mesh_index":ref["mesh_index"],"vertex_count":len(vs),"triangle_count":triangles})
        detail["actual_triangle_count"]=detail_triangles
        if int(detail["poly_count"]) != detail_triangles:
            # Torque recomputes this cached field while reading DTS
            # (binary 0x83a35c7..0x83a3682), so source meshes are authoritative.
            detail["serialized_poly_count_diagnostic"]={"code":"collision_poly_count_mismatch","serialized_poly_count":int(detail["poly_count"]),"mesh_triangle_count":detail_triangles}
            collision_diagnostics.append({"detail_index":detail["detail_index"],**detail["serialized_poly_count_diagnostic"]})
        if detail_geometry_blocked:
            detail["status"]="blocked"
        elif detail_triangles:
            detail["status"]="source"
            collision_meshes.extend(detail_meshes)
        else:
            # Only authored null slots (or no meshes): Torque's collision
            # detail adds no polygons, so the part is skipped, not blocking.
            detail["status"]="empty"
    verts: list[list[float]]=[]; norms: list[list[float]]=[]; zero_normal_flags: list[bool]=[]; uvs: list[list[float]]=[]; faces=[]; material_slots=[]
    mesh_uv_frames: list[dict[str, Any]]=[]
    zero_normals=0
    parts: list[dict[str, Any]]=[]; bound_extra: list[list[float]]=[]; billboard_diag: list[dict[str, Any]]=[]
    for ref in render_mesh_refs:
        oi=ref["object_index"]; obj=shape.objects[oi]; mi=ref["mesh_index"]
        if not ref["mesh_present"]: continue
        node_pos,node_q=_node_pose(shape,int(obj.node_index))
        mesh=shape.meshes[mi]
        if mesh is None or int(mesh.mesh_type) not in SUPPORTED_MESH_TYPES: raise ValueError("unsupported selected DTS detail mesh type")
        if any(int(prim.mat_index)&PRIM_NO_MATERIAL for prim in mesh.primitives):
            # TSMesh::setMaterial (0x8390f19) renders NoMaterial primitives untextured.
            raise ValueError("render detail primitive uses the DTS NoMaterial flag")
        vs=mesh.verts if int(mesh.mesh_type) in PLAIN_VERTEX_MESH_TYPES else mesh.initial_verts
        ns=mesh.norms if int(mesh.mesh_type) in PLAIN_VERTEX_MESH_TYPES else mesh.initial_norms
        ts=mesh.tverts
        if not vs or len(ns)!=len(vs): raise ValueError("DTS mesh lacks complete vertex/normal arrays")
        frame_count=int(mesh.num_mat_frames)
        if frame_count < 1 or not ts or len(ts)!=len(vs)*frame_count:
            raise ValueError("DTS mesh UV array does not match vertex count multiplied by num_mat_frames")
        # A billboard mesh is its own part: the 2015 client replaces the model-view rotation of its node (0x61d920/0x61d9a0), so its
        # vertices stay in mesh space and the node's pose becomes the part's transform (pivot and up axis).
        kind=_billboard_kind(mesh)
        part=None
        if kind:
            part={"object_index":oi,"mesh_index":mi,"kind":kind,"position":[node_pos[0],node_pos[2],-node_pos[1]],"quaternion":[node_q[0],node_q[2],-node_q[1],node_q[3]],"verts":[],"norms":[],"zero":[],"uvs":[],"faces":[],"surface_order":[]}
        tv,tn,tz,tuv,tf=(part["verts"],part["norms"],part["zero"],part["uvs"],part["faces"]) if part else (verts,norms,zero_normal_flags,uvs,faces)
        base=len(tv)
        for v in vs:
            p=[float(c) for c in v]
            baked=[a+b for a,b in zip(_rotate(node_q,p),node_pos)]
            if part: bound_extra.append([baked[0],baked[2],-baked[1]])
            else: p=baked
            tv.append([p[0],p[2],-p[1]])
        surfaces=_triangles(mesh,len(vs))
        # Torque draws TS meshes with glFrontFace(GL_CW) and GL_CULL_FACE
        # (0x838fd8d..0x838fda1; slot 0x8529fb8 is bound to "glFrontFace" at
        # 0x83e6d9c), so the stored strip order is clockwise seen from the
        # outside and the outward face normal is (c-a)x(b-a).
        for n in ns:
            p=[float(c) for c in n] if part else _rotate(node_q,[float(c) for c in n]); p=[p[0],p[2],-p[1]]
            length=math.sqrt(sum(x*x for x in p))
            if not math.isfinite(length) or length<1e-6:
                # Kept as a zero normal. The 2015 client submits the stored float
                # normals (glNormalPointer from 0x61f7b0; the encoded table is used
                # only under mesh flag 0x10000000, which no corpus shape reaches)
                # and nothing replaces a zero one (loader 0x622a00, skin update
                # 0x620580 renormalises only when length^2 > 0.01). Card planes such
                # as tree leaves store all-zero normals; the client lights them with
                # no directional term (OriginalShapeLighting).
                zero_normals+=1; tn.append([0.0,0.0,0.0]); tz.append(True); continue
            tn.append([x/length for x in p]); tz.append(False)
        per_frame=[]
        for frame_index in range(frame_count):
            begin=frame_index*len(vs)
            per_frame.append([[float(uv[0]),1.0-float(uv[1])] for uv in ts[begin:begin+len(vs)]])
        if frame_count > 1 and part:
            billboard_diag.append({"code":"billboard_uv_animation_unsupported","object_index":oi,"mesh_index":mi,"message":"A billboard part draws its first UV frame only."})
        if frame_count > 1 and not part:
            mesh_uv_frames.append({"object_index":oi,"base_vertex":base,"vertex_count":len(vs),"frame_count":frame_count,"uv_frames":per_frame})
        tuv.extend(per_frame[0])
        for slot,tris in surfaces:
            if slot>=len(shape.materials): raise ValueError("DTS surface references missing material slot")
            for tri in tris: tf.append((slot,(base+tri[0]+1, base+tri[1]+1, base+tri[2]+1)))
            if part:
                if slot not in part["surface_order"]: part["surface_order"].append(slot)
            else: material_slots.append(slot)
        if part: parts.append(part)
    # A shape with only Collision-* geometry (platform_collision.dts) draws nothing in the
    # original and still collides, so it converts as an invisible static; the check that
    # collision really exists comes with the collision document below.
    main_empty=not verts or not faces
    collision_only=main_empty and not parts
    if collision_only and not collision_faces: raise ValueError("DTS contains no supported static renderable geometry")
    agreement=0
    for _,(a,b,c) in faces:
        pa,pb,pc=verts[a-1],verts[b-1],verts[c-1]
        u=[pc[k]-pa[k] for k in range(3)]; w=[pb[k]-pa[k] for k in range(3)]
        cr=[u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]]
        if sum(cr[k]*(norms[a-1][k]+norms[b-1][k]+norms[c-1][k]) for k in range(3))>0: agreement+=1
    surface_order=[]
    for slot,_ in faces:
        if slot not in surface_order: surface_order.append(slot)
    surface_slots=sorted(surface_order)
    drawn_slots=sorted(set(surface_order)|{s for p in parts for s,_ in p["faces"]})
    # Preserve the complete DTS material table, including currently unused
    # slots: source policy can exist independently of emitted surface usage.
    used_slots=list(range(len(shape.materials)))
    asset_dir.mkdir(parents=True,exist_ok=True); meta_path.parent.mkdir(parents=True,exist_ok=True)
    mtl=[]; material_diag=[]; textures=[]; materials=[]; conversion_blockers=[]
    for slot in used_slots:
        mat=shape.materials[slot]; name=f"material_{slot}"
        mtl.extend([f"newmtl {name}","Ka 0.200000 0.200000 0.200000","Kd 0.800000 0.800000 0.800000","Ks 0.000000 0.000000 0.000000","d 1.0","illum 2"])
        flags=int(mat.flags); policy,basis,confidence,policy_diags=_material_policy(flags)
        options=_material_render_options(flags)
        ifl=_ifl_animation(shape,path,slot) if flags&MAT_IFL_MATERIAL and texture_override is None else None
        if texture_override is not None:
            lookup=texture_override
        elif ifl:
            # Each row names a bitmap loaded like any material texture; the first row is the static frame.
            frame_lookups=[resolve_torque_texture(texture_index,path,row["name"]) for row in ifl[2]]
            lookup=frame_lookups[0]
        else:
            lookup=resolve_torque_texture(texture_index,path,"" if flags&MAT_IFL_MATERIAL else str(mat.basename))
        lookup_record={"status":lookup["status"],"resource_path":lookup.get("resource_path"),"attempt_count":len(lookup["attempts"]),"rule":"MaterialList::loadMaterial %s/%s + TextureManager::loadTexture parent walk, extensions ['',.jpg,.png,.gif,.bmp], case-insensitive"}
        if texture_override is not None: lookup_record["rule"]="datablock textureFile replaces every material slot (InteractiveObjectData onNewDataBlock 0x51cbe0 -> 0x62c2a0); slot flags kept"
        texture=None
        tex=lookup.get("path") if lookup["status"]=="resolved" else None
        unsupported_reason=None
        if tex is not None and lookup.get("alpha_companion"):
            unsupported_reason="texture_alpha_companion_unsupported"
        elif tex is not None and tex.suffix.lower() not in GODOT_IMPORTABLE_IMAGES:
            unsupported_reason="texture_format_not_godot_importable"
        if tex is not None and unsupported_reason is None:
            th=sha(tex); tex_dir=asset_dir/"textures"; tex_dir.mkdir(exist_ok=True)
            tex_out=tex_dir/(th+tex.suffix.lower())
            if not tex_out.exists(): shutil.copyfile(tex,tex_out)
            write_mipmapped_texture_import_sidecar(tex_out)
            rel=f"textures/{tex_out.name}"; mtl.append(f"map_Kd {rel}")
            live_root=next((p for p in tex.parents if p.name=="live_assets"),None)
            trace_path=("data/live_assets/"+tex.relative_to(live_root).as_posix()) if live_root else tex.name
            try: alpha_facts=_texture_facts(tex)
            except (OSError,ValueError,zlib.error) as exc:
                alpha_facts={"width":None,"height":None,"alpha_channel_present":None,"alpha_stats":None}
                alpha_facts["diagnostic"]="texture_alpha_inspection_failed"
                alpha_facts["diagnostic_message"]=str(exc)
            texture={"source_file":trace_path,"sha256":th,"export_path":rel,"torque_lookup":lookup_record,**alpha_facts}
            textures.append({"material_slot":slot,"source_name":mat.name,**texture})
        else:
            reason=unsupported_reason or ("material_ifl_animation_unsupported" if flags&MAT_IFL_MATERIAL else lookup["status"])
            material_diag.append({"code":reason,"material_slot":slot,"source_name":mat.name,"torque_lookup":lookup_record,"candidate_count":lookup.get("candidate_count",0)})
            policy_diags=[*policy_diags,{"code":reason,"message":"Texture resolution is unresolved; no texture is assigned to the explicit Godot material."}]
        ifl_record=None
        if ifl and texture is not None:
            ifl_record=_ifl_record(ifl,frame_lookups,asset_dir,path)
            if ifl_record["unresolved_frames"]:
                material_diag.append({"code":"ifl_frame_unresolved","material_slot":slot,"source_name":mat.name,"frames":ifl_record["unresolved_frames"]})
            sequences=[{"name":str(shape.names[int(q.name_index)]),"duration_seconds":float(q.duration),"cyclic":bool(int(q.flags)&16)} for q in shape.sequences if q.ifl_matters.test(ifl[0])]
            ifl_record["sequences"]=sequences
        policy,basis,confidence,alpha_diags=_material_policy(flags, texture, ifl_resolved=ifl_record is not None)
        policy_diags=[*policy_diags,*alpha_diags]
        if options.get("diagnostic"): policy_diags=[*policy_diags,options["diagnostic"]]
        if texture and texture.get("diagnostic"):
            policy_diags=[*policy_diags,{"code":texture["diagnostic"],"message":texture.get("diagnostic_message", "Texture alpha statistics are unavailable for this PNG encoding.")}]
        for diagnostic in policy_diags:
            material_diag.append({"material_slot":slot,**diagnostic})
        used=slot in drawn_slots
        if used and policy=="unresolved":
            conversion_blockers.append({"code":"material_policy_unknown","material_slot":slot,"source_name":mat.name})
        if used and texture is None:
            conversion_blockers.append({"code":"material_texture_unresolved","material_slot":slot,"source_name":mat.name})
        resource_rel=f"materials/material_{slot}.tres"; material_path=asset_dir/resource_rel
        material_path.parent.mkdir(parents=True,exist_ok=True)
        texture_ext=(Path("../") / texture["export_path"]).as_posix() if texture else None
        resource_ref=None
        if policy!="unresolved" and texture is not None:
            _godot_material(material_path,policy,texture_ext,unshaded=options["unshaded"],texture_repeat=options["texture_repeat"])
            resource_ref=str(material_path.relative_to(out_world))
        decoded={"translucent":bool(flags&MAT_TRANSLUCENT),"additive":bool(flags&MAT_ADDITIVE),"subtractive":bool(flags&MAT_SUBTRACTIVE),"self_illuminating":bool(flags&MAT_SELF_ILLUMINATING),"never_env_map":bool(flags&MAT_NEVER_ENV_MAP),"s_wrap":bool(flags&MAT_S_WRAP),"t_wrap":bool(flags&MAT_T_WRAP),"ifl":bool(flags&MAT_IFL_MATERIAL)}
        materials.append({"material_slot":slot,"used_by_surface":used,"source_name":mat.name,"raw_flags":flags,"decoded_intent":decoded,"declared_policy":policy,"policy_basis":basis,"confidence":confidence,"render_options":{k:v for k,v in options.items() if k!="diagnostic"},"texture":texture,"texture_lookup":lookup_record,"godot_resource":resource_ref,"ifl_animation":ifl_record,"diagnostics":policy_diags})
        mtl.append("")
    def write_obj(destination: Path, uv_values: list[list[float]], verts=verts, norms=norms, zero_normal_flags=zero_normal_flags, faces=faces, surface_order=surface_order) -> None:
        obj=["# deterministic conversion","mtllib mesh.mtl"]
        # Godot stores vertex normals in octahedral form, which cannot hold a zero vector (a zero normal reads back as (0, 0, -1)), so the
        # fact "this vertex's stored normal is zero" travels in the vertex colour the OBJ importer reads: 0 0 0 for a zero stored normal
        # (the 2015 client submits it unchanged: glNormalPointer from 0x61f7b0, no loader step replaces it: 0x622a00, 0x620580), 1 1 1
        # otherwise. The shape shader treats COLOR.r < 0.5 as "no directional term" (OriginalShapeLighting).
        for (x,y,z),flag in zip(verts,zero_normal_flags): obj.append(f"v {x:.9g} {y:.9g} {z:.9g} "+("0 0 0" if flag else "1 1 1"))
        for u,v in uv_values: obj.append(f"vt {u:.9g} {v:.9g}")
        for x,y,z in norms: obj.append(f"vn {x:.9g} {y:.9g} {z:.9g}")
        last=None
        for slot,tri in sorted(faces,key=lambda f:surface_order.index(f[0])):
            if slot!=last: obj.append(f"usemtl material_{slot}"); last=slot
            indices=[]
            # Godot 4.7's OBJ importer swaps the first two corners of each face
            # (probe: "f 1 2 3" imports as v2,v1,v3). Write (a,c,b) so Godot
            # receives (c,a,b), the Torque clockwise order Godot treats as front.
            for i in (tri[0],tri[2],tri[1]):
                indices.append(f"{i}/{i}/{i}" if uv_values else f"{i}//{i}")
            obj.append("f "+" ".join(indices))
        destination.write_text("\n".join(obj)+"\n",encoding="utf-8")

    # A collision-only shape has no visible mesh: an empty OBJ would be packaged and fail Godot's
    # import (a remap without importer/type/path), so none is written.
    if not collision_only:
        if not main_empty: write_obj(obj_path,uvs)
        mtl_path.write_text("\n".join(mtl)+"\n",encoding="utf-8")
    part_docs=[]
    for k,part in enumerate(parts):
        part_path=asset_dir/f"mesh_part_{k:03d}.obj"
        write_obj(part_path,part["uvs"],part["verts"],part["norms"],part["zero"],part["faces"],part["surface_order"])
        part_docs.append({"obj":str(part_path.relative_to(out_world)),"sha256":sha(part_path),"kind":part["kind"],"object_index":part["object_index"],"mesh_index":part["mesh_index"],"position":part["position"],"quaternion":part["quaternion"],"surface_order":part["surface_order"],"material_slots":sorted(part["surface_order"]),"vertex_count":len(part["verts"]),"triangle_count":len(part["faces"]),"zero_normals":sum(part["zero"])})
    uv_animation=None
    animated_sequences=[sequence for sequence in shape.sequences if sequence.num_keyframes>0 and any(sequence.mat_frame_matters.test(item["object_index"]) for item in mesh_uv_frames)]
    if animated_sequences:
        if len(animated_sequences)!=1:
            raise ValueError("multiple DTS material-frame sequences are not supported for one renderable")
        sequence=animated_sequences[0]
        if not math.isfinite(sequence.duration) or sequence.duration <= 0:
            raise ValueError("DTS material-frame sequence duration must be positive")
        state_objects=[i for i in range(len(shape.objects)) if sequence.frame_matters.test(i) or sequence.mat_frame_matters.test(i) or sequence.vis_matters.test(i)]
        state_ordinals={obj:i for i,obj in enumerate(state_objects)}
        frame_meshes=[]
        for keyframe in range(int(sequence.num_keyframes)):
            frame_uvs=[uv[:] for uv in uvs]
            state_indices={}
            for item in mesh_uv_frames:
                object_index=item["object_index"]
                if not sequence.mat_frame_matters.test(object_index):
                    continue
                state_index=int(sequence.base_object_state)+state_ordinals[object_index]*int(sequence.num_keyframes)+keyframe
                if state_index<0 or state_index>=len(shape.object_states):
                    raise ValueError("DTS material-frame sequence references missing object state")
                state=shape.object_states[state_index]
                uv_index=int(state.mat_frame_index)
                if not 0<=uv_index<item["frame_count"]:
                    raise ValueError("DTS object state references missing material UV frame")
                begin=item["base_vertex"]
                frame_uvs[begin:begin+item["vertex_count"]]=item["uv_frames"][uv_index]
                state_indices[str(object_index)]=uv_index
            frame_path=asset_dir/f"mesh_frame_{keyframe:03d}.obj"
            write_obj(frame_path,frame_uvs)
            frame_meshes.append({"path":str(frame_path.relative_to(out_world)),"keyframe":keyframe,"object_material_frames":state_indices,"sha256":sha(frame_path)})
        uv_animation={"sequence_name":shape.name(sequence.name_index),"sequence_flags":int(sequence.flags),"duration_seconds":float(sequence.duration),"keyframe_count":int(sequence.num_keyframes),"frame_duration_seconds":float(sequence.duration)/int(sequence.num_keyframes),"material_frame_objects":sorted(item["object_index"] for item in mesh_uv_frames if sequence.mat_frame_matters.test(item["object_index"])),"uv_frame_counts":{str(item["object_index"]):item["frame_count"] for item in mesh_uv_frames},"frame_meshes":frame_meshes,"mapping_basis":"DTS Sequence.base_object_state + object_union_ordinal*keyframe_count + keyframe -> ObjectState.mat_frame_index; each mesh UV frame is a vertex_count-sized slice of its tverts array"}
    bound_points=collision_vertices if collision_only else verts+bound_extra
    bounds={"min":[min(v[i] for v in bound_points) for i in range(3)],"max":[max(v[i] for v in bound_points) for i in range(3)],"coordinate_space":"godot_asset_local"}
    skipped_empty=[d["name"] for d in collision_rows if d.get("status")=="empty"]
    collision_doc={"schema":"ovu.collision.v2","source":{"reference":source_ref,"sha256":digest,"bytes":path.stat().st_size},"coordinate_basis":"source_dts_to_godot_once","detail_ranges":detail_rows,"details":collision_rows,"diagnostics":collision_diagnostics,"skipped_empty_details":skipped_empty}
    collision_status=_collision_asset_status(collision_rows)
    if collision_status=="source":
        collision_dir=out_world/"collisions"/digest; collision_dir.mkdir(parents=True,exist_ok=True)
        collision_obj=collision_dir/"collision.obj"
        collision_obj.write_text("# source-authored DTS collision geometry\n"+"\n".join(f"v {x:.9g} {y:.9g} {z:.9g}" for x,y,z in collision_vertices)+"\n"+"\n".join("f %d %d %d"%f for f in collision_faces)+"\n",encoding="utf-8")
        shape_path=collision_dir/"collision.tres"; _godot_concave_shape(shape_path,collision_faces,collision_vertices)
        collision_doc.update({"status":"source","obj":str(collision_obj.relative_to(out_world)),"sha256":sha(collision_obj),"shape_resource":str(shape_path.relative_to(out_world)),"shape_sha256":sha(shape_path),"vertex_count":len(collision_vertices),"triangle_count":len(collision_faces),"meshes":collision_meshes,"bounds":{"min":[min(v[i] for v in collision_vertices) for i in range(3)],"max":[max(v[i] for v in collision_vertices) for i in range(3)],"coordinate_space":"godot_asset_local"}})
    elif collision_status in ("blocked","empty"):
        collision_doc["status"]=collision_status
        collision_doc["diagnostics"].append({"code":"collision_geometry_empty","message":"Explicit Collision-* details contain no supported non-empty mesh geometry."})
    else:
        collision_doc["status"]="unsupported"
        collision_doc["diagnostics"].append({"code":"collision_detail_absent","message":"No explicit Collision-* detail exists in source DTS."})
    if collision_only and collision_status!="source": raise ValueError("DTS contains no supported static renderable geometry")
    document={"collision_only":collision_only,"schema":"ovu.renderable.v2","source":{"reference":source_ref,"sha256":digest,"bytes":path.stat().st_size},"mesh":{"obj":"" if collision_only or main_empty else str(obj_path.relative_to(out_world)),"mtl":"" if collision_only else str(mtl_path.relative_to(out_world)),"sha256":None if collision_only or main_empty else sha(obj_path),"billboard_parts":part_docs,"material_slots":surface_slots,"surface_order":surface_order,"vertex_count":len(verts),"triangle_count":len(faces),"has_normals":True,"has_uvs":bool(uvs),"uv_animation":uv_animation,"orientation":{"torque_front_face":"GL_CW","godot_front_face":"clockwise","obj_face_order":"a,c,b (Godot OBJ importer swaps corners 0 and 1)","normal_agreement_triangles":agreement,"triangle_count":len(faces),"zero_normals":zero_normals}},"representation":RENDERABLE_REPRESENTATION,"bounds":bounds,"textures":textures,"materials":materials,"conversion_blockers":conversion_blockers,"collision":collision_doc,"diagnostics":[*material_diag,*billboard_diag]}
    if not collision_only and not main_empty: _write_obj_import_sidecar(obj_path)
    for part_doc in part_docs: _write_obj_import_sidecar(out_world / part_doc["obj"])
    for frame in (uv_animation or {}).get("frame_meshes", []):
        _write_obj_import_sidecar(out_world / frame["path"])
    if texture_override is not None: document["texture_override"]={"reference":texture_override["resource_path"],"sha256":sha(override_file),"asset_key":key}
    meta_path.write_bytes(canonical(document))
    return document


# ---------------------------------------------------------------------------
# DIF interiors (ClientEditInteriorInstance)
# ---------------------------------------------------------------------------
INTERIOR_REPRESENTATION = "ovu.interior.v4"


def _interior_material(slot: int, name: str, dif_path: Path, asset_dir: Path, out_world: Path, texture_index: dict[str,list[Path]], used: bool) -> tuple[dict[str,Any], list[dict[str,Any]]]:
    """Resolve one interior material through the binary-proven Torque lookup.

    Interior::read builds its MaterialList with ctor 0x80d7570 (call at
    0x82f542c), which installs vtable 0x8453b58 whose loadMaterial slot is
    MaterialList::loadMaterial 0x80d7cc0, the same "%s/%s" + loadTexture
    parent walk resolve_torque_texture models for DTS.
    """
    blockers: list[dict[str,Any]] = []
    lookup=resolve_torque_texture(texture_index,dif_path,name)
    lookup_record={"status":lookup["status"],"resource_path":lookup.get("resource_path"),"attempt_count":len(lookup["attempts"]),"rule":"MaterialList::loadMaterial (vtable 0x8453b58 -> 0x80d7cc0) %s/%s + TextureManager::loadTexture parent walk, extensions ['',.jpg,.png,.gif,.bmp], case-insensitive"}
    diagnostics: list[dict[str,Any]]=[]
    texture=None; tex=lookup.get("path") if lookup["status"]=="resolved" else None
    reason=None
    if tex is not None and lookup.get("alpha_companion"): reason="texture_alpha_companion_unsupported"
    elif tex is not None and tex.suffix.lower() not in GODOT_IMPORTABLE_IMAGES: reason="texture_format_not_godot_importable"
    if tex is not None and reason is None:
        th=sha(tex); tex_dir=asset_dir/"textures"; tex_dir.mkdir(parents=True,exist_ok=True)
        tex_out=tex_dir/(th+tex.suffix.lower())
        if not tex_out.exists(): shutil.copyfile(tex,tex_out)
        write_mipmapped_texture_import_sidecar(tex_out)
        live_root=next((p for p in tex.parents if p.name=="live_assets"),None)
        trace=("data/live_assets/"+tex.relative_to(live_root).as_posix()) if live_root else tex.name
        try: facts=_texture_facts(tex)
        except (OSError,ValueError,zlib.error) as exc:
            facts={"width":None,"height":None,"alpha_channel_present":None,"alpha_stats":None,"diagnostic":"texture_alpha_inspection_failed","diagnostic_message":str(exc)}
        texture={"source_file":trace,"sha256":th,"export_path":f"textures/{tex_out.name}","torque_lookup":lookup_record,**facts}
        stats=facts.get("alpha_stats") or {}
        if stats.get("zero_count") or stats.get("partial_count"):
            diagnostics.append({"code":"interior_texture_alpha_ignored","message":"Texture has transparent texels; the interior renderer range (0x82d0000-0x8310000) never enables GL_ALPHA_TEST and per-material blending is not traced, so the surface is drawn opaque."})
    else:
        code=reason or lookup["status"]
        diagnostics.append({"code":code,"message":"Interior texture is unresolved; no texture is assigned."})
        if used: blockers.append({"code":"material_texture_unresolved","material_slot":slot,"source_name":name})
    resource=None
    if texture is not None:
        mat_path=asset_dir/"materials"/f"material_{slot}.tres"; mat_path.parent.mkdir(parents=True,exist_ok=True)
        _godot_material(mat_path,"opaque",(Path("..")/texture["export_path"]).as_posix())
        resource=str(mat_path.relative_to(out_world))
    return ({"material_slot":slot,"used_by_surface":used,"source_name":name,"declared_policy":"opaque","policy_basis":"interior_no_alpha_test_in_render_range_blend_passes_untraced","confidence":"medium","texture":texture,"texture_lookup":lookup_record,"godot_resource":resource,"diagnostics":diagnostics}, blockers)


def _interior_scene(path: Path, mesh_rel: str, materials: list[tuple[int,str]], hulls: list[list[tuple[float,float,float]]], lightmapped: bool=False) -> None:
    """One PackedScene per DIF: mesh plus InteriorConvex hull collision.

    With `lightmapped` the mesh is the GLB carrying UV2 (UNB-057); it is
    instanced and its single mesh node gets the per-surface overrides.
    """
    ext=[f'[ext_resource type="{"PackedScene" if lightmapped else "Mesh"}" path="{mesh_rel}" id="1"]']
    for i,(_,mat) in enumerate(materials):
        ext.append(f'[ext_resource type="Material" path="{mat}" id="{i+2}"]')
    subs=[]
    for i,pts in enumerate(hulls):
        packed=", ".join("%.9g"%c for p in pts for c in p)
        subs.append(f'[sub_resource type="ConvexPolygonShape3D" id="hull_{i}"]\npoints = PackedVector3Array({packed})\n')
    lines=[f"[gd_scene load_steps={len(ext)+len(subs)+1} format=3]",""]+ext+[""]+subs
    if lightmapped:
        from converters.lighting.interior_visual import MESH_NAME
        lines+=['[node name="Interior" type="Node3D"]','','[node name="Mesh" parent="." instance=ExtResource("1")]','',f'[node name="{MESH_NAME}" parent="Mesh" index="0"]']
    else:
        lines+=['[node name="Interior" type="Node3D"]','','[node name="Mesh" type="MeshInstance3D" parent="."]','mesh = ExtResource("1")']
    for i,(surface,_) in enumerate(materials):
        lines.append(f'surface_material_override/{surface} = ExtResource("{i+2}")')
    lines.append("")
    if hulls:
        lines+=['[node name="Collision" type="StaticBody3D" parent="."]','metadata/collision_source = "InteriorConvex hulls (hullIndices -> points)"','']
        for i in range(len(hulls)):
            lines+=[f'[node name="Hull{i}" type="CollisionShape3D" parent="Collision"]',f'shape = SubResource("hull_{i}")','']
    path.write_text("\n".join(lines),encoding="utf-8")


def export_dif(path: Path, source_ref: str, out_world: Path, texture_index: dict[str,list[Path]]) -> dict[str,Any]:
    from converters.interiors.dif.reader import read_dif, DifError
    from converters.interiors.dif.geometry import build_mesh, hull_shapes
    digest=sha(path); asset_dir=out_world/"interior_renderables"/digest
    meta_path=out_world/"interior_assets"/(digest+".json")
    if meta_path.exists():
        cached=json.loads(meta_path.read_text())
        if cached.get("representation")==INTERIOR_REPRESENTATION:
            _write_obj_import_sidecar(asset_dir/"mesh.obj")
            return cached
    res=read_dif(path)
    it=res.detail_levels[0]
    if it.detail_level!=0 or any(d.min_pixels>it.min_pixels for d in res.detail_levels):
        raise DifError("detail level 0 is not the highest-detail interior")
    mesh=build_mesh(it)
    if not mesh.triangles: raise DifError("interior detail level 0 has no renderable triangles")
    if mesh.invalid_surfaces: raise DifError(f"{len(mesh.invalid_surfaces)} surfaces reference out-of-range data")
    asset_dir.mkdir(parents=True,exist_ok=True); meta_path.parent.mkdir(parents=True,exist_ok=True)
    order: list[int]=[]
    for slot,_ in mesh.triangles:
        if slot not in order: order.append(slot)
    materials=[]; blockers=[]; mtl=[]
    for slot,name in enumerate(it.material_names):
        mtl+= [f"newmtl material_{slot}","Kd 0.800000 0.800000 0.800000","d 1.0","illum 2"]
        record,b=_interior_material(slot,name,path,asset_dir,out_world,texture_index,slot in order)
        materials.append(record); blockers+=b
        if record["texture"]: mtl.append(f"map_Kd {record['texture']['export_path']}")
        mtl.append("")
    obj=["# deterministic DIF conversion","mtllib mesh.mtl"]
    obj+= [f"v {x:.9g} {y:.9g} {z:.9g}" for x,y,z in mesh.positions]
    # Godot's OBJ importer stores v as 1 - vt; write 1 - t so Godot keeps t.
    obj+= [f"vt {u:.9g} {1.0-v:.9g}" for u,v in mesh.uvs]
    obj+= [f"vn {x:.9g} {y:.9g} {z:.9g}" for x,y,z in mesh.normals]
    for slot in order:
        obj.append(f"usemtl material_{slot}")
        for s,(a,b,c) in mesh.triangles:
            if s!=slot: continue
            # Same importer convention as export_dts: write (a,c,b); Godot
            # receives (c,a,b), the Torque clockwise order.
            obj.append("f "+" ".join(f"{i+1}/{i+1}/{i+1}" for i in (a,c,b)))
    obj_path=asset_dir/"mesh.obj"; obj_path.write_text("\n".join(obj)+"\n",encoding="utf-8")
    _write_obj_import_sidecar(obj_path)
    (asset_dir/"mesh.mtl").write_text("\n".join(mtl)+"\n",encoding="utf-8")
    hulls,hull_diags=hull_shapes(it)
    overrides=[(order.index(m["material_slot"]),"materials/"+Path(m["godot_resource"]).name) for m in materials if m["used_by_surface"] and m["godot_resource"]]
    scene_path=asset_dir/"interior.tscn"; _interior_scene(scene_path,"mesh.obj",sorted(overrides),hulls)
    # UNB-057: a second, lightmapped scene (GLB with UV2). It is used by a
    # placement only when an authenticated lighting cache supplies that
    # placement's pages; the DIF's own base pages are an unrelit placeholder.
    lightmaps: dict[str,Any]
    try:
        from converters.lighting.interior_visual import LightmapUnsupported, write_visual, write_glb_import_sidecar, lightmap_material_text, SHADER_RESOURCE
        visual=write_visual(it,asset_dir)
        write_glb_import_sidecar(asset_dir/visual["glb"])
        lm_overrides=[]
        for surface,group in enumerate(visual["groups"]):
            record=materials[group["material_slot"]]
            if not record["texture"]: continue
            rel=f"materials/lightmap_{group['material_slot']}_page_{group['page']}.tres"
            (asset_dir/rel).write_text(lightmap_material_text(SHADER_RESOURCE,"../"+record["texture"]["export_path"],"../"+visual["pages"][group["page"]]["file"]),encoding="utf-8")
            lm_overrides.append((surface,rel))
        lm_scene=asset_dir/"interior_lightmapped.tscn"
        _interior_scene(lm_scene,visual["glb"],sorted(lm_overrides),hulls,lightmapped=True)
        lightmaps={"status":"available","scene":str(lm_scene.relative_to(out_world)),"combine":"clamp(2 * lightmap * material) in gamma space (0x5a1a50, 0x645830, 0x753778)",
                   "mesh_node":"Mesh/InteriorMesh","shader":SHADER_RESOURCE,**visual}
    except LightmapUnsupported as exc:
        lightmaps={"status":"unsupported","reason":str(exc)}
    pos=mesh.positions
    bounds={"min":[min(v[i] for v in pos) for i in range(3)],"max":[max(v[i] for v in pos) for i in range(3)],"coordinate_space":"godot_asset_local"}
    bb=it.bounding_box  # Torque minX,minY,minZ,maxX,maxY,maxZ
    source_bounds={"min":[bb[0],bb[2],-bb[4]],"max":[bb[3],bb[5],-bb[1]],"coordinate_space":"godot_asset_local","origin":"Interior boundingBox"}
    used_names=[it.material_names[s] for s in order]
    document={"schema":"ovu.interior-renderable.v2","representation":INTERIOR_REPRESENTATION,
              "source":{"reference":source_ref,"sha256":digest,"bytes":path.stat().st_size,"resource_version":res.version,"interior_version":it.version,"detail_levels":len(res.detail_levels)},
              "reader":{"module":"converters/interiors/dif/reader.py","reference":"HiGuyMB/dif (BSD-3-Clause), verified against onverse.bin Interior::read 0x82f4c50","trailing_bytes":res.trailing_bytes,"skipped_features":res.skipped_features},
              "mesh":{"obj":str(obj_path.relative_to(out_world)),"mtl":str((asset_dir/"mesh.mtl").relative_to(out_world)),"sha256":sha(obj_path),"surface_order":order,"vertex_count":len(pos),"triangle_count":len(mesh.triangles),"surface_count":len(it.surfaces),"orientation":mesh.orientation,"uv":"texgen planeX/planeY in Torque object space; Godot v = t"},
              "lightmaps":lightmaps,
              "scene":{"path":str(scene_path.relative_to(out_world)),"sha256":sha(scene_path)},
              "bounds":bounds,"source_bounds":source_bounds,
              "materials":materials,"used_material_names":used_names,"conversion_blockers":blockers,
              "collision":{"schema":"ovu.collision.v2","status":"source" if hulls else "empty","source":"InteriorConvex hulls","coordinate_basis":"source_dif_to_godot_once","hull_count":len(it.convex_hulls),"shape_count":len(hulls),"diagnostics":hull_diags}}
    meta_path.write_bytes(canonical(document))
    return document


def _uv_animation_node_class(consumer_root: Path | None) -> str:
    """Match the prepared consumer binding; absent bindings retain legacy output.

    Native consumers replace the UV script with an OVUVAnimation subclass.
    Attaching that script to a MeshInstance3D node fails when Godot loads it.
    Reject other declared bases instead of emitting an incompatible scene.
    """
    script = consumer_root / "scripts/source_liquids/dts_uv_animation.gd" if consumer_root else None
    if script is None or not script.is_file():
        return "MeshInstance3D"
    declaration = next((line.strip() for line in script.read_text(encoding="utf-8").splitlines()
                        if line.strip() and not line.lstrip().startswith("#")), "")
    match = re.fullmatch(r"extends\s+(MeshInstance3D|OVUVAnimation)\s*(?:#.*)?", declaration)
    if match is None:
        raise ValueError("UV animation binding must extend MeshInstance3D or OVUVAnimation")
    return match.group(1)


def _project_relative(world_dir: Path, consumer_root: Path | None, world: str) -> Path:
    """World folder relative to the Godot project root, for res:// paths in the world scene.

    Taken from the project that holds the output, never from the process's working directory: a run started from
    the repository root once wrote res://client/generated/... and the liquid materials were missing from the package.
    A folder that still has a retired layer name is written under the current one (converters/content_names.py).
    """
    try: return current_path(world_dir.resolve().relative_to(consumer_root.resolve())) if consumer_root else Path("generated")/WORLD/world
    except ValueError: return Path("generated")/WORLD/world


def _drawn(renderable: dict[str, Any]) -> dict[str, Any]:
    """The mesh and materials a placement draws: its textureFile variant when it has one, else the shape's."""
    return renderable.get("texture_override") or renderable


def _scene_for(world: str, records: list[dict[str,Any]], target: Path, resource_prefix: Path,
               uv_animation_node_class: str = "MeshInstance3D") -> int:
    assets=sorted({path for r in records if r.get("renderable") and not r["renderable"].get("collision_only") for path in [_drawn(r["renderable"])["mesh"]["obj"], *[frame["path"] for frame in (_drawn(r["renderable"])["mesh"].get("uv_animation") or {}).get("frame_meshes",[])], *[part["obj"] for part in _drawn(r["renderable"])["mesh"].get("billboard_parts",[])] ] if path})
    ids={p:i+1 for i,p in enumerate(assets)}
    material_paths={}
    for r in records:
        if not r.get("renderable"): continue
        for item in _drawn(r["renderable"]).get("materials",[]):
            if item.get("used_by_surface") and item.get("godot_resource"):
                mesh_doc=_drawn(r["renderable"])["mesh"]
                if mesh_doc["obj"] and item["material_slot"] in mesh_doc.get("material_slots",[]): material_paths[(mesh_doc["obj"],item["material_slot"])]=item["godot_resource"]
                for part in mesh_doc.get("billboard_parts",[]):
                    if item["material_slot"] in part["material_slots"]: material_paths[(part["obj"],item["material_slot"])]=item["godot_resource"]
    mat_ids={key:len(ids)+i+1 for i,key in enumerate(sorted(material_paths))}
    collision_paths=sorted({r["renderable"]["collision"]["shape_resource"] for r in records if r.get("renderable") and r["renderable"].get("collision",{}).get("status")=="source" and r["renderable"]["collision"].get("shape_resource")})
    collision_ids={p:len(ids)+len(mat_ids)+i+1 for i,p in enumerate(collision_paths)}
    interior_scenes=sorted({r["interior_renderable"]["scene"] for r in records if r.get("interior_renderable")})
    interior_ids={p:len(ids)+len(mat_ids)+len(collision_ids)+i+1 for i,p in enumerate(interior_scenes)}
    liquid_materials=sorted({r["liquid_renderable"]["material_resource"] for r in records if r.get("liquid_renderable")})
    liquid_ids={p:len(ids)+len(mat_ids)+len(collision_ids)+len(interior_ids)+i+1 for i,p in enumerate(liquid_materials)}
    has_uv_animation=any(r.get("renderable",{}).get("mesh",{}).get("uv_animation") for r in records)
    animation_script_id=len(ids)+len(mat_ids)+len(collision_ids)+len(interior_ids)+len(liquid_ids)+1 if has_uv_animation else 0
    lines=["[gd_scene load_steps=%d format=3]"%(len(assets)+len(mat_ids)+len(collision_ids)+len(interior_ids)+len(liquid_ids)+(1 if has_uv_animation else 0)+(1 if liquid_materials else 0)+1)]
    for p,i in ids.items(): lines.append(f'[ext_resource type="Mesh" path="res://{resource_prefix.as_posix()}/{p}" id="{i}"]')
    for key,i in mat_ids.items():
        mat_path=material_paths[key]
        lines.append(f'[ext_resource type="Material" path="res://{resource_prefix.as_posix()}/{mat_path}" id="{i}"]')
    for p,i in collision_ids.items():
        lines.append(f'[ext_resource type="Shape3D" path="res://{resource_prefix.as_posix()}/{p}" id="{i}"]')
    for p,i in interior_ids.items():
        lines.append(f'[ext_resource type="PackedScene" path="res://{resource_prefix.as_posix()}/{p}" id="{i}"]')
    for p,i in liquid_ids.items(): lines.append(f'[ext_resource type="Material" path="res://{resource_prefix.as_posix()}/{p}" id="{i}"]')
    lm_material_ids={}
    for r in records:
        for item in (r.get("interior_lightmaps") or {}).get("overrides",[]):
            if item["material"] not in lm_material_ids:
                lm_material_ids[item["material"]]=f"lm_{len(lm_material_ids)+1}"
                lines.append(f'[ext_resource type="Material" path="res://{resource_prefix.as_posix()}/{item["material"]}" id="{lm_material_ids[item["material"]]}"]')
    if has_uv_animation: lines.append(f'[ext_resource type="Script" path="res://scripts/source_liquids/dts_uv_animation.gd" id="{animation_script_id}"]')
    if liquid_materials: lines.extend(['','[sub_resource type="PlaneMesh" id="SourceLiquidPlane"]','size = Vector2(1, 1)'])
    lines.extend(['','[node name="'+world+'" type="Node3D"]',''])
    for r in records:
        if not r.get("interior_renderable"): continue
        tr=r["transform"]; p=tr["position"]; axis=tr["rotation"][:3]; angle=tr["rotation"][3]; s=tr["scale"]
        half=angle*0.5
        qx,qy,qz,qw=(axis[0]*math.sin(half),axis[1]*math.sin(half),axis[2]*math.sin(half),math.cos(half))
        node="Interior_"+re.sub(r"[^A-Za-z0-9_]","_",r["object_id"])
        lines += [f'[node name="{node}" parent="." groups=["placed_interior"] instance=ExtResource("{interior_ids[r["interior_renderable"]["scene"]]}")]',f'position = Vector3({p[0]:.9g}, {p[1]:.9g}, {p[2]:.9g})',f'quaternion = Quaternion({qx:.9g}, {qy:.9g}, {qz:.9g}, {qw:.9g})',f'scale = Vector3({s[0]:.9g}, {s[1]:.9g}, {s[2]:.9g})',f'metadata/object_id = "{r["object_id"]}"',f'metadata/source_hash = "{r["source_hash"]}"',f'metadata/span_hash = "{r["source_span"].get("sha256", "")}"',f'metadata/interior_hash = "{r["interior_renderable"]["asset_hash"]}"','']
        lm=r.get("interior_lightmaps")
        if lm and lm["overrides"]:
            # The placed scene instances interior_lightmapped.tscn, which instances the GLB;
            # the mesh node is overridden through both levels with this placement's pages.
            parent,_,mesh_node=lm["mesh_node"].rpartition("/")
            lines.append(f'[node name="{mesh_node}" parent="{node}/{parent}" index="0"]')
            lines += [f'surface_material_override/{o["surface"]} = ExtResource("{lm_material_ids[o["material"]]}")' for o in lm["overrides"]]
            lines.append("")
    for r in records:
        if not r.get("renderable"): continue
        tr=r["transform"]; p=tr["position"]; axis=tr["rotation"][:3]; angle=tr["rotation"][3]; s=tr["scale"]
        half=angle*0.5
        qx,qy,qz,qw=(axis[0]*math.sin(half),axis[1]*math.sin(half),axis[2]*math.sin(half),math.cos(half))
        drawn=_drawn(r["renderable"])
        animation=drawn["mesh"].get("uv_animation")
        node_class=uv_animation_node_class if animation else "MeshInstance3D"
        node="Static_"+re.sub(r"[^A-Za-z0-9_]","_",r["object_id"])
        collision_only=bool(r["renderable"].get("collision_only"))
        if not collision_only:
            rid=ids.get(drawn["mesh"]["obj"])
            interactive=r.get("class")==INTERACTIVE_CLASS
            group="placed_interactive" if interactive else "placed_static"
            lines += [f'[node name="{node}" type="{node_class}" parent="." groups=["{group}"]]',*([f'mesh = ExtResource("{rid}")'] if rid else []),f'position = Vector3({p[0]:.9g}, {p[1]:.9g}, {p[2]:.9g})',f'quaternion = Quaternion({qx:.9g}, {qy:.9g}, {qz:.9g}, {qw:.9g})',f'scale = Vector3({s[0]:.9g}, {s[1]:.9g}, {s[2]:.9g})',f'metadata/object_id = "{r["object_id"]}"',f'metadata/source_hash = "{r["source_hash"]}"',f'metadata/span_hash = "{r["source_span"].get("sha256", "")}"',f'metadata/bounds = {json.dumps(r["bounds"],separators=(",",":")) if r["bounds"] else "null"}',*([f'metadata/object_light = {json.dumps({k:r["object_light"][k] for k in ("ambient","diffuse","along_sun")},separators=(",",":"))}'] if r.get("object_light") else []),*([f'metadata/datablock = {json.dumps(str(r["properties"].get("dataBlock","")))}'] if interactive else []),'']
            order={slot:i for i,slot in enumerate(drawn["mesh"].get("surface_order",[]))}
            for material in sorted((x for x in drawn.get("materials",[]) if x.get("used_by_surface") and x.get("godot_resource") and x["material_slot"] in order),key=lambda x:order.get(x["material_slot"],x["material_slot"])):
                surface_index=order[material["material_slot"]]
                lines.insert(len(lines)-1,f'surface_material_override/{surface_index} = ExtResource("{mat_ids[(drawn["mesh"]["obj"],material["material_slot"])]}")')
            if animation:
                frame_resources=", ".join(f'ExtResource("{ids[frame["path"]]}")' for frame in animation["frame_meshes"])
                lines.insert(len(lines)-1,f'script = ExtResource("{animation_script_id}")')
                lines.insert(len(lines)-1,f'animation_frames = Array[Mesh]([{frame_resources}])')
                lines.insert(len(lines)-1,f'animation_duration = {float(animation["duration_seconds"]):.9g}')
                lines.insert(len(lines)-1,f'animation_cyclic = {str(bool(animation["sequence_flags"] & 16)).lower()}')
        for part_index,part in enumerate([] if collision_only else drawn["mesh"].get("billboard_parts",[])):
            # One child per billboard mesh: its node's pose is the pivot and the up axis the client turns about (OriginalShapeLighting).
            part_order={slot:i for i,slot in enumerate(part["surface_order"])}
            px,py,pz=part["position"]; qx,qy,qz,qw=part["quaternion"]
            lines += [f'[node name="{node}_Billboard{part_index}" type="MeshInstance3D" parent="{node}"]',f'mesh = ExtResource("{ids[part["obj"]]}")',f'position = Vector3({px:.9g}, {py:.9g}, {pz:.9g})',f'quaternion = Quaternion({qx:.9g}, {qy:.9g}, {qz:.9g}, {qw:.9g})',f'metadata/billboard = "{part["kind"]}"',*([f'metadata/object_light = {json.dumps({k:r["object_light"][k] for k in ("ambient","diffuse","along_sun")},separators=(",",":"))}'] if r.get("object_light") else []),'']
            for material in sorted((x for x in drawn.get("materials",[]) if x.get("used_by_surface") and x.get("godot_resource") and x["material_slot"] in part_order),key=lambda x:part_order[x["material_slot"]]):
                lines.insert(len(lines)-1,f'surface_material_override/{part_order[material["material_slot"]]} = ExtResource("{mat_ids[(part["obj"],material["material_slot"])]}")')
        collision=r["renderable"].get("collision",{})
        if collision.get("status")=="source" and collision.get("shape_resource"):
            cid=collision_ids[collision["shape_resource"]]
            lines += [f'[node name="Collision_{node[7:]}" type="StaticBody3D" parent="." groups=["placed_static_collision"]]',f'position = Vector3({p[0]:.9g}, {p[1]:.9g}, {p[2]:.9g})',f'quaternion = Quaternion({qx:.9g}, {qy:.9g}, {qz:.9g}, {qw:.9g})',f'scale = Vector3({s[0]:.9g}, {s[1]:.9g}, {s[2]:.9g})',f'metadata/object_id = "{r["object_id"]}"',f'metadata/collision_sha256 = "{collision["shape_sha256"]}"','',f'[node name="CollisionShape3D" type="CollisionShape3D" parent="Collision_{node[7:]}"]',f'shape = ExtResource("{cid}")','']
    for r in records:
        liquid=r.get("liquid_renderable")
        if not liquid: continue
        tr=liquid["transform"]; p=tr["position"]; axis=tr["rotation"][:3]; angle=tr["rotation"][3]; s=tr["scale"]
        half=angle*0.5
        qx,qy,qz,qw=(axis[0]*math.sin(half),axis[1]*math.sin(half),axis[2]*math.sin(half),math.cos(half))
        node="Liquid_"+re.sub(r"[^A-Za-z0-9_]","_",r["object_id"])
        lines += [f'[node name="{node}" type="MeshInstance3D" parent="." groups=["placed_liquid"]]','mesh = SubResource("SourceLiquidPlane")',f'material_override = ExtResource("{liquid_ids[liquid["material_resource"]]}")',f'position = Vector3({p[0]:.9g}, {p[1]:.9g}, {p[2]:.9g})',f'quaternion = Quaternion({qx:.9g}, {qy:.9g}, {qz:.9g}, {qw:.9g})',f'scale = Vector3({s[0]:.9g}, {s[1]:.9g}, {s[2]:.9g})',f'metadata/object_id = "{r["object_id"]}"',f'metadata/source_hash = "{r["source_hash"]}"',f'metadata/span_hash = "{r["source_span"].get("sha256", "")}"',f'metadata/source_liquid_schema = "{liquid["schema"]}"','']
    target.parent.mkdir(parents=True,exist_ok=True); target.write_text("\n".join(lines),encoding="utf-8")
    return sum(1 for r in records if r.get("renderable") or r.get("liquid_renderable"))


def _discover_lightmap_cache(source: Path, archive: Path|None) -> tuple[Path,str]|None:
    """Find the original lighting cache made for this mission, by identity.

    A cache is bound to a mission by chunk 0's identity word, which the original compares with
    `~crc32(mission bytes) ^ 19` (19 is the cache version) to decide whether the saved lighting is current
    (0x654550, 0x65b550, 0x657c80); the terrain id in the file name plays no part, so a mission's cache may carry
    another terrain number (Apartments_Free's is 10034) and missions that share a terrain id (HubDay, HubNight,
    Hub2012 all name 10017) never bind each other's. Every `*.lm` of the terrain folder is read for its 16-byte
    header only (never the `-raw` dumps); only the file whose identity matches is decoded, later, by the binder.
    Its SHA-256 is recorded; binding still checks the interior count and every resource CRC.
    Two files with the same identity are ambiguous and bind nothing.

    Cost: O(F) header reads for F cache files in the folder (16 bytes each), plus one hash of the matching file.
    """
    if archive is None: return None
    folder=archive/"data/live_assets/engine/terrain"
    if not folder.is_dir(): return None
    expected=((zlib.crc32(source.read_bytes())^0xffffffff)^19)&0xffffffff
    def chunk0_matches(path: Path) -> bool:
        with path.open("rb") as handle: head=handle.read(16)
        if len(head)<16: return False
        version,_count,kind,identity=struct.unpack("<4I",head)
        return version==19 and kind==0 and identity==expected
    candidates=sorted(p for p in folder.glob("*.lm") if not p.name.endswith("-raw.lm") and chunk0_matches(p))
    return (candidates[0],sha(candidates[0])) if len(candidates)==1 else None


def _instance_lightmaps(r: dict[str,Any], asset: dict[str,Any], chunk: dict[str,Any], decoded: Any, dif_path: Path, world_dir: Path) -> dict[str,Any]:
    """Write one placement's restored pages and materials (UNB-057).

    Pages are per placement: two placements of one DIF carry different cache
    pages, so nothing here is keyed by the DIF hash alone.
    """
    from converters.interiors.dif.reader import read_dif
    from converters.lighting.interior_visual import LightmapUnsupported, restore_instance_pages, lightmap_material_text, _png_rgb
    info=asset["lightmaps"]
    if info["status"]!="available": return {"status":"unsupported","reason":info.get("reason")}
    try: pages=restore_instance_pages(read_dif(dif_path).detail_levels,chunk,decoded.artifacts)
    except LightmapUnsupported as exc: return {"status":"unsupported","reason":str(exc)}
    folder=Path("interior_lightmaps")/r["object_id"]; (world_dir/folder).mkdir(parents=True,exist_ok=True)
    files=[]
    for index,(width,height,rgb) in enumerate(pages):
        name=folder/f"page_{index:03d}.png"; (world_dir/name).write_bytes(_png_rgb(width,height,rgb)); files.append(name.as_posix())
    overrides=[]
    for surface,group in enumerate(info["groups"]):
        record=asset["materials"][group["material_slot"]]
        if not record["texture"]: continue
        material=folder/f"material_{group['material_slot']}_page_{group['page']}.tres"
        texture=Path("..")/".."/"interior_renderables"/asset["source"]["sha256"]/record["texture"]["export_path"]
        (world_dir/material).write_text(lightmap_material_text(info["shader"],texture.as_posix(),Path(files[group["page"]]).name),encoding="utf-8")
        overrides.append({"surface":surface,"material":material.as_posix()})
    return {"status":"applied","cache_chunk":chunk["ordinal"],"cache_span":chunk["span"],"pages":files,"mesh_node":info["mesh_node"],"overrides":overrides}


def _interactive_shape_index(semantics: dict[str, Any]) -> dict[str, str]:
    """Map each resolved datablock name (case-folded) to its `shapeFile`.

    ClientEditInteractiveObject carries no shape of its own: the client reads
    the model from the InteractiveObjectData datablock named by `dataBlock`.
    Only datablocks the closure resolved and that declare a shape are listed.
    """
    index: dict[str, str] = {}
    for block in semantics.get("datablock_closure", {}).get("datablocks", []):
        shape = (block.get("effective_fields") or {}).get("shapefile")
        if shape:
            index[str(block["name"]).casefold()] = shape
    return index


def _interactive_texture_index(semantics: dict[str, Any]) -> dict[str, str]:
    """Map each resolved datablock name (case-folded) to its effective `textureFile`.

    InteractiveObjectData::initPersistFields (0x51c590) reads textureFile into +0x274; an empty value means
    the shape keeps its own textures, so it is not listed. Inheritance comes from the closure's effective fields.
    """
    index: dict[str, str] = {}
    for block in semantics.get("datablock_closure", {}).get("datablocks", []):
        texture = ((block.get("effective_fields") or {}).get("texturefile") or "").strip()
        if texture:
            index[str(block["name"]).casefold()] = texture
    return index


def _attach_object_lights(records: list[dict[str,Any]], source: Path, archive: Path|None, terrain: dict[str,Any]|None, page_raw: bytes|None,
                         lm_bound: dict[str,Any], lm_decoded: Any, interior_placements: list[tuple[dict[str,Any],Path]], shape_paths: dict[str,Path],
                         diagnostics: list[dict[str,Any]]) -> dict[str,Any]:
    """Give every drawn placement its per-object light (the original's rule, converters/lighting/object_light.py) as r["object_light"].

    Needs the terrain page, the terrain file, the mission's Sun and the shapes' bounds; when one is missing the world carries no
    object lights and the manifest says why. Cost: O(R) placements plus the interior shells; see object_light_world.compute.
    """
    from converters.lighting import object_light as ol, object_light_world as olw, terrain_relight
    try:
        if terrain is None or archive is None or page_raw is None: raise terrain_relight.RelightUnavailable("no terrain page, terrain block or source tree")
        inputs=terrain_relight.read_mission_inputs(source.read_text(errors="replace"))
        ter=archive/inputs["terrain_file"].removeprefix("~/")
        samples=decode_ter_v5(ter)["samples"]
    except (terrain_relight.RelightUnavailable,OSError,ValueError) as error:
        diagnostics.append({"code":"object_light_unavailable","message":str(error)})
        return {"status":"unavailable","reason":str(error)}
    field=ol.TerrainField(samples,inputs["empty"],float(inputs["square_size"]),page_raw)
    shells=[]
    for r,path in interior_placements:
        try:
            it=read_dif_bytes(path.read_bytes()).detail_levels[0]
            chunk=lm_bound.get(r["object_id"]); colours=None
            if chunk is not None and lm_decoded is not None and len(chunk.get("groups",[]))==1 and chunk["group_counts"][0]==len(it.indices):
                colours=lm_decoded.artifacts[chunk["groups"][0]["normal_file"]]
            t=r["source_transform"]
            shell=ol.interior_shell(it.points,it.surfaces,it.indices,colours,(t["position"],t["rotation"][:3],t["rotation"][3],t["scale"]))
            shell.colours_known=colours is not None
            shells.append(shell)
        except (ValueError,OSError,KeyError,IndexError) as error:
            diagnostics.append({"level":"warning","code":"object_light_interior_skipped","object_id":r["object_id"],"message":str(error)})
    bounds_cache: dict[str,Any]={}
    def shape_bounds(record: dict[str,Any]):
        digest=record["renderable"]["asset_hash"]
        if digest not in bounds_cache:
            try: bounds_cache[digest]=tuple(float(v) for v in read_shape_file(shape_paths[digest]).bounds)
            except Exception: bounds_cache[digest]=None
        return bounds_cache[digest]
    lights,stats=olw.compute(records,field=field,shells=shells,sun_ambient=tuple(inputs["ambient"]),sun_colour=tuple(inputs["color"]),shape_bounds=shape_bounds)
    for r in records:
        light=lights.get(r.get("object_id"))
        if light is not None: r["object_light"]=light
    stats["status"]="available"; stats["interiors_without_colours"]=sum(1 for s in shells if not s.colours_known)
    if stats["no_ray_hit"] or stats["interior_colours_unavailable"]:
        diagnostics.append({"level":"warning","code":"object_light_undefined","count":stats["no_ray_hit"]+stats["interior_colours_unavailable"],
            "message":"the original's sample is uninitialised for these placements (no ray hit) or its interior colours are not reproduced; they carry no object light"})
    return stats


def compile_world(source: str|Path, output: str|Path, records_document: dict[str,Any]|None=None, lightmap_cache: tuple[str|Path,str]|bool|None=None, optimise: str="none") -> dict[str,Any]:
    """Lighting cache: None finds the cache made for the mission (chunk 0 identity) in the source root and falls back
    to the legacy interior scene when it does not bind; a (path, expected SHA-256) pair must bind or raises;
    False turns lightmaps off.
    UNB-222 optimise: the optimisation preset ("none", "classic" or "faithful", see optimisation_passes). "none" adds
    nothing to any output file; the others also write optimisation_report.json and name it in the manifest."""
    passes=optimisation_passes.select(optimise); optimisation_rows: list[dict[str,Any]]=[]
    source=Path(source); out=Path(output); archive=None
    resolved_output = out.resolve()
    consumer_root = next((parent for parent in (resolved_output, *resolved_output.parents)
                          if (parent / "project.godot").is_file()), None)
    for parent in (source.resolve(),*source.resolve().parents):
        if (parent/"data/live_assets").is_dir(): archive=parent; break
    doc=records_document if records_document is not None else parse_world_records(source)
    world=str(doc["world_id"]); world_dir=out/world; world_dir.mkdir(parents=True,exist_ok=True)
    full_hash=sha(source)
    if doc.get("source",{}).get("source_hash") != full_hash: raise ValueError("canonical terrain source hash does not match mission file")
    if any(r.get("source_hash") != full_hash for r in doc["records"]): raise ValueError("terrain record source hash mismatch")
    semantics=build_semantics(doc,archive)
    semantics_path=world_dir/"world_semantics.json"
    semantics_path.write_bytes(canonical(semantics))
    shape_by_datablock=_interactive_shape_index(semantics)
    texture_by_datablock=_interactive_texture_index(semantics)
    blocker_doc=emit_blockers(doc["records"],world_dir,world)
    blocker_rows={r["object_id"]:r for r in blocker_doc["records"]}
    texture_index=_discover_textures(archive)
    lm_bound: dict[str,Any]={}; lm_decoded=None; lm_source=None; lm_terrain=None; lm_page_raw=None; lm_diagnostics: list[dict[str,Any]]=[]
    interior_placements: list[tuple[dict[str,Any],Path]]=[]; shape_paths: dict[str,Path]={}
    ordered=[]
    for r in doc["records"]:
        if r["class"] in INTERIOR_CLASSES and "interiorFile" in r.get("properties",{}):
            path=safe_asset(r["properties"]["interiorFile"],archive)
            ordered.append((r["object_id"],path.read_bytes() if path is not None else None))
    explicit=lightmap_cache is not None and lightmap_cache is not False
    cache=lightmap_cache if explicit else (None if lightmap_cache is False else _discover_lightmap_cache(source,archive))
    terrain=next((r for r in doc["records"] if r["class"]=="ClientEditTerrainBlock"),None)
    if cache is not None:
        from converters.lighting.interior_visual import bind_cache
        try:
            if any(data is None for _,data in ordered): raise ValueError("an interior DIF named by the mission is missing from the source root")
            lm_bound,lm_decoded=bind_cache(Path(cache[0]).read_bytes(),cache[1],ordered)
            lm_source={"file":Path(cache[0]).name,"sha256":cache[1],"interior_chunks":len(lm_bound),"discovered":not explicit}
            if terrain is not None and terrain.get("properties",{}).get("squareSize") is not None:
                from converters.lighting.terrain_lightmap import describe, terrain_chunk
                try:
                    lm_terrain=describe(lm_decoded,Path(cache[0]).name,cache[1],float(terrain["properties"]["squareSize"]),str(terrain["properties"].get("terrainFile")))
                    lm_page_raw=lm_decoded.artifacts[terrain_chunk(lm_decoded)["pages"][0]["rgb_file"]]
                except ValueError as error:
                    lm_diagnostics.append({"code":"terrain_lightmap_not_emitted","message":str(error)})
        except (ValueError,OSError) as error:
            # An explicit cache must bind; a discovered one falls back to the legacy scene.
            if explicit: raise
            lm_diagnostics.append({"code":"lighting_cache_not_bound","cache":Path(cache[0]).name,"message":str(error)})
    if lm_terrain is None and lightmap_cache is not False and terrain is not None and archive is not None and terrain.get("properties",{}).get("squareSize") is not None:
        # No cache made for this mission binds: the original relights the world and saves the result (0x654550, 0x65b550, 0x657c80).
        from converters.lighting import terrain_relight
        from converters.lighting.terrain_lightmap import describe_relight
        try:
            relit=terrain_relight.relight_page(source,archive)
            lm_terrain=describe_relight(relit,float(terrain["properties"]["squareSize"]),str(terrain["properties"].get("terrainFile")))
            lm_page_raw=relit.page
            if relit.inputs["unresolved_casters"]:
                # The relight ran without these objects' shadows; the page differs from the original's by what they would shade.
                lm_diagnostics.append({"level":"warning","code":"terrain_relight_unresolved_casters","count":relit.inputs["unresolved_casters"],
                                       "casters":relit.inputs["unresolved"],"message":f"{relit.inputs['unresolved_casters']} shadow casters could not be resolved and are missing from the relight"})
        except (terrain_relight.RelightUnavailable,ValueError) as error:
            lm_diagnostics.append({"code":"terrain_relight_unavailable","message":str(error)})
    folder=world_dir/"terrain_lightmap"; folder.mkdir(parents=True,exist_ok=True)
    from converters.lighting.terrain_lightmap import write_page
    if lm_terrain is not None:
        write_page(folder,lm_terrain[1]); (folder/"terrain_lightmap.json").write_bytes(canonical(lm_terrain[0]))
    else:
        # One lighting record per world: a world without a page says why, and the client renders its ground neutral.
        from converters.lighting.terrain_lightmap import unavailable
        why="; ".join(d.get("message","") for d in lm_diagnostics if d.get("code") in ("lighting_cache_not_bound","terrain_lightmap_not_emitted","terrain_relight_unavailable")) or ("no lighting cache found for this mission" if cache is None else "the lighting cache was not used (the mission has no interiors to bind it to, or it has no terrain block)")
        (folder/"terrain_lightmap.json").write_bytes(canonical(unavailable(why,Path(cache[0]).name if cache else None)))
        (folder/"page.png").unlink(missing_ok=True); (folder/"page.png.import").unlink(missing_ok=True)
    records=[]; diagnostics=list(lm_diagnostics); asset_cache={}; variant_cache={}; interior_cache={}; dif_cache={}; placed=0; placed_liquids=0; placed_interiors=0
    for original in doc["records"]:
        r=dict(original); r["properties"]=dict(original.get("properties") or {}); r["diagnostics"]=list(original.get("diagnostics") or [])
        if r.get("source_hash")!=full_hash: raise ValueError("terrain record source hash mismatch")
        if r["class"]=="ClientEditWaterBlock":
            r["disposition"]="blocked"
            try:
                r.update(adapt_transform(r))
                reconcile_chunk_key(r)
                if consumer_root is None:
                    raise ValueError("world asset liquid conversion requires output inside a prepared Godot consumer project")
                terrain_block=next((x for x in doc["records"] if x["class"]=="ClientEditTerrainBlock"),None)
                square_size=float(terrain_block["properties"]["squareSize"]) if terrain_block and terrain_block.get("properties",{}).get("squareSize") is not None else None
                liquid=convert_water_block(r,archive,world_dir,consumer_root,square_size)
                r["liquid_renderable"]={key:liquid[key] for key in ("schema","material_resource","plane","material_mapping","animation","source_texture")}
                r["liquid_renderable"]["transform"]=liquid["plane"]["transform"]
                r["liquid_renderable"]["raw_source_transform"]=r["transform"]
                r["diagnostics"].extend(liquid["diagnostics"])
                r["disposition"]="converted_candidate"
                placed_liquids+=1
            except (ValueError,FileNotFoundError,OSError) as error:
                code=str(error) if str(error).isidentifier() else "liquid_conversion_blocked"
                r["diagnostics"].append({"level":"error","code":code,"source_span":r.get("source_span"),"message":str(error)})
                diagnostics.append({"code":code,"object_id":r["object_id"],"source_span":r.get("source_span"),"message":str(error)})
            records.append(r)
            continue
        if r["class"] in SUPPORTED_METADATA:
            r["disposition"]="converted_source_metadata"
            if r["class"]=="ClientEditSky" and archive is not None:
                from converters.terrain.sky import export_sky
                sky=export_sky(r,archive,world_dir)
                r["sky_record"]="sky/sky.json"
                r["diagnostics"].extend(sky["diagnostics"])
        elif r["class"] in INTERIOR_CLASSES:
            r["disposition"]="blocked"
            ref=r["properties"].get("interiorFile") or r.get("asset_id")
            interior_path=safe_asset(ref,archive)
            if interior_path is not None:
                digest=sha(interior_path)
                if digest not in interior_cache:
                    destination=world_dir/"interiors"/(digest+interior_path.suffix.lower())
                    destination.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(interior_path,destination)
                    interior_cache[digest]={"source_ref":ref,"source_hash":digest,"source_bytes":interior_path.stat().st_size,"retained_path":str(destination.relative_to(world_dir))}
                r["interior_source"]=interior_cache[digest]
                try:
                    r.update(adapt_transform(r))
                    reconcile_chunk_key(r)
                    if digest not in dif_cache:
                        try: dif_cache[digest]=export_dif(interior_path,str(ref),world_dir,texture_index)
                        except Exception as e: dif_cache[digest]={"error":f"{type(e).__name__}: {e}","sha256":digest}
                    asset=dif_cache[digest]
                    if "error" in asset: raise ValueError(asset["error"])
                    if asset.get("conversion_blockers"):
                        for blocker in asset["conversion_blockers"]:
                            diagnostic={"level":"error","source_span":r.get("source_span"),**blocker}
                            r["diagnostics"].append(diagnostic); diagnostics.append({"object_id":r["object_id"],**diagnostic})
                    else:
                        collision=asset["collision"]
                        r["interior_renderable"]={"asset_hash":digest,"scene":asset["scene"]["path"],"mesh":{k:asset["mesh"][k] for k in ("obj","sha256","vertex_count","triangle_count","surface_order")},"bounds":asset["bounds"],"collision":{k:collision[k] for k in ("status","source","hull_count","shape_count")}}
                        r["bounds"]=asset["bounds"]
                        r["collision_profile"]="source" if collision["status"]=="source" else "none"
                        for feature in asset["reader"]["skipped_features"]:
                            r["diagnostics"].append({"level":"info","code":"dif_feature_not_converted","feature":feature,"source_span":r.get("source_span")})
                        if any(abs(float(v)-float(r["transform"]["scale"][0]))>1e-9 for v in r["transform"]["scale"]):
                            r["diagnostics"].append({"level":"warning","code":"interior_non_uniform_scale","source_span":r.get("source_span"),"message":"Godot convex collision under non-uniform scale is approximate."})
                        r["disposition"]="converted_candidate"; placed_interiors+=1; interior_placements.append((r,interior_path))
                        if r["object_id"] in lm_bound:
                            r["interior_lightmaps"]=_instance_lightmaps(r,asset,lm_bound[r["object_id"]],lm_decoded,interior_path,world_dir)
                            if r["interior_lightmaps"]["status"]=="applied": r["interior_renderable"]["scene"]=asset["lightmaps"]["scene"]
                            else:
                                r["diagnostics"].append({"level":"info","code":"interior_lightmap_not_applied","reason":r.pop("interior_lightmaps").get("reason"),"source_span":r.get("source_span")})
                except (ValueError,OSError) as e:
                    code="dif_conversion_blocked"
                    r["diagnostics"].append({"level":"error","code":code,"source_span":r.get("source_span"),"message":str(e)})
                    diagnostics.append({"code":code,"object_id":r["object_id"],"source_span":r.get("source_span"),"message":str(e)})
            else:
                message="DIF reference is missing, unsafe, or outside data/live_assets; source-located blocker retained."
                r["diagnostics"].append({"level":"error","code":"interior_source_missing","source_span":r.get("source_span"),"message":message})
                diagnostics.append({"code":"interior_source_missing","object_id":r["object_id"],"source_span":r.get("source_span"),"asset_reference":ref})
        interactive_shape=None; texture_ref=None
        if r["class"]==INTERACTIVE_CLASS:
            interactive_shape=shape_by_datablock.get(str(r["properties"].get("dataBlock","")).casefold())
            texture_ref=texture_by_datablock.get(str(r["properties"].get("dataBlock","")).casefold()) if interactive_shape is not None else None
            if interactive_shape is None:
                r["diagnostics"].append({"level":"warning","code":"interactive_shape_unresolved","source_span":r.get("source_span"),"message":"The datablock named by dataBlock has no shapeFile in the resolved datablock closure; source metadata retained."})
        if r["class"] in STATIC_CLASSES:
            # TSStatic::onAdd (0x4c18d0) reads textureFile (+0x280) and retextures like the datablock field does.
            texture_ref=next((str(v).strip() for k,v in r["properties"].items() if k.casefold()=="texturefile" and str(v).strip()),None)
        texture_file=None
        if texture_ref is not None and (r["class"] in STATIC_CLASSES or interactive_shape is not None):
            texture_file=resolve_torque_texture_file(texture_index,texture_ref)
            if texture_file["status"]!="resolved":
                # 0x62c2a0 assigns nothing when the loader returns null: the shape keeps its own textures; the client logs "Could not locate texture".
                r["diagnostics"].append({"level":"warning","code":"could_not_locate_texture","texture_file":texture_ref,"reason":texture_file.get("reason") or texture_file["status"],"source_span":r.get("source_span"),"message":"Could not locate texture for textureFile; the shape keeps its own textures."})
                texture_file=None
        if r["class"] in STATIC_CLASSES or interactive_shape is not None:
            try:
                r.update(adapt_transform(r))
                reconcile_chunk_key(r)
                ref=interactive_shape or r["properties"].get("shapeName") or r.get("asset_id")
                if interactive_shape is not None:
                    # The mission names no shape for the object; the placed asset is the datablock's, and
                    # packaging counts and streams placed assets by asset_id.
                    r["asset_id"]=interactive_shape
                src=safe_asset(ref,archive)
                if src is None: raise FileNotFoundError("asset reference is missing, unsafe, or outside data/live_assets")
                digest=sha(src); shape_paths.setdefault(digest,src)
                if digest not in asset_cache:
                    try:
                        asset_cache[digest]=export_dts(src,str(ref),world_dir,texture_index)
                        optimisation_rows.extend(apply_material_passes(asset_cache[digest],world_dir,passes))
                    except Exception as e:
                        asset_cache[digest]={"error":str(e),"sha256":digest}
                asset=asset_cache[digest]
                if "error" in asset: raise ValueError(asset["error"])
                if asset.get("conversion_blockers"):
                    r["geometry_diagnostic"]={"asset_hash":digest,"mesh":asset["mesh"],"bounds":asset["bounds"]}
                    r["disposition"]="blocked"
                    for blocker in asset["conversion_blockers"]:
                        diagnostic={"level":"error","source_span":r.get("source_span"),**blocker}
                        r["diagnostics"].append(diagnostic)
                        diagnostics.append({"object_id":r["object_id"],**diagnostic})
                    records.append(r)
                    continue
                r["renderable"]={"asset_hash":digest,"mesh":asset["mesh"],"bounds":asset["bounds"],"materials":asset.get("materials",[])}
                if asset.get("collision_only"): r["renderable"]["collision_only"]=True
                elif texture_file is not None:
                    # asset_id, asset_hash, bounds and collision stay the shape's; only the drawn mesh and materials are the (shape, texture) variant.
                    vkey=asset_key(digest,sha(texture_file["path"]))
                    if vkey not in variant_cache:
                        try:
                            variant_cache[vkey]=export_dts(src,str(ref),world_dir,texture_index,texture_file)
                            optimisation_rows.extend(apply_material_passes(variant_cache[vkey],world_dir,passes))
                        except Exception as e:
                            variant_cache[vkey]={"error":str(e)}
                    variant=variant_cache[vkey]
                    if "error" in variant or variant.get("conversion_blockers"):
                        r["diagnostics"].append({"level":"warning","code":"could_not_locate_texture","texture_file":texture_ref,"reason":variant.get("error") or "texture_not_usable","source_span":r.get("source_span"),"message":"Could not use textureFile; the shape keeps its own textures."})
                    else:
                        r["renderable"]["texture_override"]={"reference":texture_file["resource_path"],"sha256":sha(texture_file["path"]),"asset_key":vkey,"mesh":variant["mesh"],"materials":variant.get("materials",[])}
                r["renderable"]["collision"]=asset.get("collision",{})
                # Bounds are the asset-local unscaled AABB. Collision is explicit
                # and remains outside this placement conversion.
                r["bounds"]=asset["bounds"]
                collision_status=asset.get("collision",{}).get("status")
                r["collision_profile"]="source" if collision_status=="source" else "blocked" if collision_status=="blocked" else "none" if collision_status=="empty" else "unknown"
                if collision_status in ("blocked","unsupported"):
                    r["diagnostics"].append({"level":"warning","code":"unsupported_collision_semantics","source_span":r.get("source_span"),"collision_status":collision_status,"message":"DTS collision source is unresolved; no runtime shape is attached."})
                r["disposition"]="converted_candidate"; placed+=1
            except (ValueError,FileNotFoundError,OSError) as e:
                r["disposition"]="blocked"
                code="static_source_missing" if isinstance(e,FileNotFoundError) else "static_conversion_blocked"
                r["diagnostics"].append({"level":"error","code":code,"source_span":r.get("source_span"),"message":str(e)})
                diagnostics.append({"code":code,"object_id":r["object_id"],"source_span":r.get("source_span"),"message":str(e)})
        elif r["class"] in BLOCKER_CLASSES:
            blocker=blocker_rows.get(r["object_id"])
            r["disposition"]="converted_candidate" if blocker else "blocked"
            # "source" means a DTS collision mesh to the static collision loaders
            # (OVStaticShapeCollision, OVSceneCollisionBinder); blockers are boxes
            # loaded from blocker_collider instead, so they get their own profile.
            r["collision_profile"]="blocker" if blocker else "blocked"
            if blocker:
                r["blocker_collider"]={"records_file":"blockers/blockers.json","scene":"blockers/blockers.tscn","object_id":r["object_id"],"query_actor":blocker["query_actor"],"source_type_mask":blocker["source_type_mask"],"activation":blocker["activation"]}
            else:
                r["diagnostics"].extend(d for d in blocker_doc["diagnostics"] if d["object_id"]==r["object_id"])
        elif r["class"] not in SUPPORTED_METADATA and r["class"] not in INTERIOR_CLASSES:
            r["disposition"]="unsupported"
            r["diagnostics"].append({"level":"warning","code":"unsupported_class_semantics","source_span":r.get("source_span"),"message":"Source metadata retained; no renderable semantics are claimed."})
        records.append(r)
    diagnostics.extend(blocker_doc["diagnostics"])
    object_light_stats=_attach_object_lights(records,source,archive,terrain,lm_page_raw,lm_bound,lm_decoded,interior_placements,shape_paths,diagnostics)
    records_path=world_dir/"world_object_records.json"
    records_doc={"schema":"ovu.world-object-records.v2","world_id":world,"source":doc["source"],"records":records,"diagnostics":doc.get("diagnostics",[])}
    records_path.write_bytes(canonical(records_doc))
    scene=world_dir/(world+".tscn")
    project_relative=_project_relative(world_dir,consumer_root,world)
    animation_node_class=_uv_animation_node_class(consumer_root) if any(r.get("renderable",{}).get("mesh",{}).get("uv_animation") for r in records) else "MeshInstance3D"
    actual=_scene_for(world,records,scene,project_relative,animation_node_class)
    if actual!=placed+placed_liquids: raise AssertionError("scene placement count diverges from converted geometry")
    scene_interiors=scene.read_text(encoding="utf-8").count('groups=["placed_interior"]')
    if scene_interiors!=placed_interiors: raise AssertionError("scene interior placement count diverges from converted interiors")
    manifest={"schema":SCHEMA,"world_id":world,"source_file":source.name,"source_hash":full_hash,"chunk_key_frame":"floor(source_x/256):floor(source_y/256)=floor(godot_x/256):floor(-godot_z/256)","source_object_count":len(records),"metadata_accounted_count":len(records),"actually_placed_geometry_count":actual,"actually_placed_liquid_count":placed_liquids,"actually_placed_interior_count":placed_interiors,"interior_record_count":sum(r["class"] in INTERIOR_CLASSES for r in records),"renderable_asset_count":sum(1 for a in asset_cache.values() if "error" not in a and not a.get("conversion_blockers")),"interior_asset_count":sum(1 for a in dif_cache.values() if "error" not in a and not a.get("conversion_blockers")),"retained_interior_asset_count":len(interior_cache),"blocked_record_count":sum(r.get("disposition")=="blocked" for r in records),"unsupported_record_count":sum(r.get("disposition")=="unsupported" for r in records),"world_scene":scene.name,"world_scene_sha256":sha(scene),"records_file":records_path.name,"records_sha256":sha(records_path),"diagnostics":diagnostics,"object_lights":object_light_stats,"interior_lightmaps":{"terrain_lightmap":("terrain_lightmap/terrain_lightmap.json" if lm_terrain is not None else None),"terrain_origin":(lm_terrain[0]["source"]["origin"] if lm_terrain is not None else None),"cache":lm_source,"applied_count":sum(1 for r in records if (r.get("interior_lightmaps") or {}).get("status")=="applied")},"deduplicated_assets":[{"sha256":k,"status":"blocked" if "error" in v or v.get("conversion_blockers") else "converted","error":v.get("error"),"conversion_blockers":v.get("conversion_blockers",[])} for k,v in sorted(asset_cache.items())],"deduplicated_interiors":[{"sha256":k,"status":"blocked" if "error" in v or v.get("conversion_blockers") else "converted","source_reference":v.get("source",{}).get("reference"),"error":v.get("error"),"conversion_blockers":v.get("conversion_blockers",[]),"skipped_features":v.get("reader",{}).get("skipped_features",[]),"orientation":v.get("mesh",{}).get("orientation"),"collision_shapes":v.get("collision",{}).get("shape_count")} for k,v in sorted(dif_cache.items())],"retained_interior_assets":[v for _,v in sorted(interior_cache.items())],"dif_reader_attribution":"converters/interiors/dif reader ported from HiGuyMB/dif (BSD-3-Clause); see tools/third_party/higuy_dif/NOTICE"}
    manifest["semantic_records"]={"file":"world_semantics.json","sha256":sha(semantics_path),"schema":semantics["schema"],"counts":semantics["counts"],"error_count":sum(d["level"]=="error" for d in semantics["diagnostics"])}
    manifest["blocker_colliders"]={"records_file":"blockers/blockers.json","records_sha256":sha(world_dir/"blockers/blockers.json"),"scene":blocker_doc["scene"],"scene_sha256":blocker_doc["scene_sha256"],"source_count":blocker_doc["source_count"],"converted_count":blocker_doc["converted_count"],"activation":blocker_doc["activation"]}
    report_path=world_dir/optimisation_passes.REPORT_FILE
    if passes:
        placements: dict[str,int]={}
        for r in records:
            used=(r.get("renderable") or {}).get("asset_hash")
            if used: placements[used]=placements.get(used,0)+1
        for row in optimisation_rows: row["placements"]=placements.get(row["asset_sha256"],0)
        report=optimisation_passes.build_report(world,optimise,passes,optimisation_rows)
        report_path.write_bytes(canonical(report))
        manifest["optimisation"]={"preset":optimise,"passes":report["passes"],"report":report_path.name,"report_sha256":sha(report_path),"changed_material_count":report["changed_material_count"]}
    else:
        report_path.unlink(missing_ok=True)
    manifest_path=world_dir/"placement_manifest.json"; manifest_path.write_bytes(canonical(manifest))
    return {"world":world,"manifest":str(manifest_path),"records":str(records_path),"scene":str(scene),"source_object_count":len(records),"actually_placed_geometry_count":actual,"actually_placed_interior_count":placed_interiors}


def compile_worlds(sources: list[str|Path], output: str|Path, lightmap_cache: bool|None=None, optimise: str="none") -> dict[str,Any]:
    out=Path(output); results=[compile_world(source,out,lightmap_cache=lightmap_cache,optimise=optimise) for source in sources]
    index={"schema":SCHEMA,"worlds":[{"world":r["world"],"manifest":str(Path(r["manifest"]).relative_to(out)),"scene":str(Path(r["scene"]).relative_to(out))} for r in results]}
    (out/"index.json").write_bytes(canonical(index)); return {"worlds":results,"index":str(out/"index.json")}


def main() -> None:
    p=argparse.ArgumentParser(); p.add_argument("missions",nargs="+",type=Path); p.add_argument("--output",required=True,type=Path)
    p.add_argument("--lightmap-cache",type=Path); p.add_argument("--lightmap-cache-sha256"); p.add_argument("--no-lightmap-cache",action="store_true")
    p.add_argument("--optimise",choices=sorted(optimisation_passes.PRESETS),default="none",help="optimisation preset (UNB-222); none changes nothing")
    a=p.parse_args()
    if bool(a.lightmap_cache)!=bool(a.lightmap_cache_sha256): p.error("--lightmap-cache and --lightmap-cache-sha256 go together")
    if a.lightmap_cache:
        if len(a.missions)!=1: p.error("a lighting cache belongs to exactly one mission")
        print(json.dumps(compile_world(a.missions[0],a.output,lightmap_cache=(a.lightmap_cache,a.lightmap_cache_sha256),optimise=a.optimise),sort_keys=True,indent=2)); return
    print(json.dumps(compile_worlds(a.missions,a.output,lightmap_cache=False if a.no_lightmap_cache else None,optimise=a.optimise),sort_keys=True,indent=2))


if __name__=="__main__": main()
