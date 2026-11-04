# WIP: SLI-005 static DTS winding order & normal correction - TODO: require verification for geometry parity
#!/usr/bin/env python3
"""Convert a supported Torque DTS static shape to source-traceable mesh JSON."""
from __future__ import annotations
import argparse, hashlib, json, sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from converters.dtslib_loader import require_dtslib  # noqa: E402
require_dtslib()
from dtslib import PRIM_FAN, PRIM_STRIP, PRIM_TYPE_MASK, read_shape_file


def detail_ranges(shape) -> list[dict]:
    """Return source DTS detail rows without guessing their mesh semantics."""
    return [{"detail_index": i, "name": shape.name(d.name_index),
             "sub_shape_num": int(d.sub_shape_num),
             "object_detail_num": int(d.object_detail_num), "size": float(d.size),
             "average_error": float(d.average_error), "max_error": float(d.max_error),
             "poly_count": int(d.poly_count)} for i, d in enumerate(shape.details)]


def collision_detail_indices(shape) -> tuple[list[int], list[dict]]:
    """Identify explicit Torque Collision-* detail rows, reporting others."""
    indices=[]; diagnostics=[]
    for item in detail_ranges(shape):
        if item["name"].casefold().startswith("collision-"):
            indices.append(item["detail_index"])
    if not indices:
        diagnostics.append({"code":"source_collision_detail_absent",
                            "message":"DTS has no explicitly named Collision-* detail row."})
    return indices, diagnostics


def collision_meshes(shape, detail_indices: list[int]) -> tuple[list[dict], list[dict]]:
    meshes=[]; diagnostics=[]
    for detail_index in detail_indices:
        detail=shape.details[detail_index]; dnum=int(detail.object_detail_num)
        subshape=int(detail.sub_shape_num)
        if subshape < 0 or subshape >= len(shape.sub_shape_first_object):
            diagnostics.append({"detail_index":detail_index,"code":"collision_subshape_range_invalid","sub_shape_num":subshape}); continue
        first=int(shape.sub_shape_first_object[subshape]); count=int(shape.sub_shape_num_objects[subshape])
        for object_index in range(first,min(first+count,len(shape.objects))):
            obj=shape.objects[object_index]
            if dnum >= int(obj.num_meshes):
                continue
            mesh_index=int(obj.start_mesh_index)+dnum
            mesh=shape.meshes[mesh_index] if mesh_index < len(shape.meshes) else None
            base={"detail_index":detail_index,"detail_name":shape.name(detail.name_index),"object_index":object_index,"object_name":shape.name(obj.name_index),"source_mesh_index":mesh_index}
            if mesh is None:
                diagnostics.append({**base,"code":"collision_mesh_empty"}); continue
            if int(mesh.mesh_type) not in (0,1):
                diagnostics.append({**base,"code":"collision_mesh_unsupported","mesh_type":int(mesh.mesh_type)}); continue
            vertices=mesh.verts if mesh.mesh_type==0 else mesh.initial_verts
            normals=mesh.norms if mesh.mesh_type==0 else mesh.initial_norms
            if not vertices or len(normals)!=len(vertices):
                diagnostics.append({**base,"code":"collision_mesh_incomplete"}); continue
            meshes.append({**base,"vertices":[[float(c) for c in v] for v in vertices],"normals":[[float(c) for c in n] for n in normals],"uvs":[[float(c) for c in uv] for uv in mesh.tverts],"surfaces":_surfaces(mesh,len(vertices))})
    return meshes, diagnostics

def _surfaces(mesh, vertex_count: int) -> list[dict]:
    out=[]
    for primitive in mesh.primitives:
        source=mesh.indices[int(primitive.start):int(primitive.start)+int(primitive.num_elements)]
        kind=int(primitive.mat_index)&PRIM_TYPE_MASK; tris=[]
        if kind == PRIM_STRIP:
            for i in range(len(source)-2):
                a,b,c=source[i:i+3]
                if i&1:a,b=b,a
                if len({a,b,c})==3:tris.extend((a,b,c))
        elif kind == PRIM_FAN:
            for i in range(1,len(source)-1):tris.extend((source[0],source[i],source[i+1]))
        else:
            if len(source)%3: raise ValueError("static DTS triangle primitive has incomplete index triplet")
            tris.extend(source)
        if any(int(i)<0 or int(i)>=vertex_count for i in tris): raise ValueError("static DTS primitive references an invalid vertex")
        # The DTS source winding is retained. The SLI-008 axis basis has
        # determinant +1, so changing winding here would invert front faces.
        out.append({"material_index":int(primitive.mat_index)&0x0fffffff,"indices":[int(i) for i in tris]})
    return out

def convert_shape(source: str|Path, output: str|Path) -> dict:
    source_path=Path(source); shape=read_shape_file(source_path); meshes=[]
    for object_index,obj in enumerate(shape.objects):
        if int(obj.num_meshes)<=0: continue
        mesh=shape.meshes[int(obj.start_mesh_index)]
        if mesh is None: continue
        if int(mesh.mesh_type) not in (0,1): raise ValueError(f"unsupported static DTS mesh type {mesh.mesh_type}")
        vertices=mesh.verts if mesh.mesh_type==0 else mesh.initial_verts
        normals=mesh.norms if mesh.mesh_type==0 else mesh.initial_norms
        if not vertices or len(normals)!=len(vertices): raise ValueError("static DTS mesh has no complete vertex/normal arrays")
        meshes.append({"source_mesh_index":int(obj.start_mesh_index),"source_object_index":object_index,"source_object_name":shape.name(obj.name_index),"vertices":[[float(c) for c in v] for v in vertices],"normals":[[float(c) for c in n] for n in normals],"uvs":[[float(c) for c in uv] for uv in mesh.tverts],"surfaces":_surfaces(mesh,len(vertices))})
    if not meshes: raise ValueError("static DTS contains no supported mesh geometry")
    collision_indices, collision_diagnostics = collision_detail_indices(shape)
    collision_geometry, mesh_diagnostics = collision_meshes(shape, collision_indices)
    collision_diagnostics.extend(mesh_diagnostics)
    if collision_indices and not collision_geometry:
        collision_diagnostics.append({"code":"collision_geometry_empty","message":"Explicit Collision-* details contain no supported non-empty mesh geometry."})
    document={"schema":"sli005.static-dts.v1","source":{"name":source_path.name,"sha256":hashlib.sha256(source_path.read_bytes()).hexdigest(),"dts_version":shape.source_version},"pose":"source_static_pose","bounds":[float(v) for v in shape.bounds],"materials":[m.name for m in shape.materials],"detail_ranges":detail_ranges(shape),"collision_detail_indices":collision_indices,"collision":{"status":"source" if collision_geometry else "empty" if collision_indices else "unsupported","meshes":collision_geometry,"diagnostics":collision_diagnostics},"mesh_count":len(meshes),"meshes":meshes,"deferred":["animation","runtime_skeleton","traversal","source_material_textures"]}
    target=Path(output);target.parent.mkdir(parents=True,exist_ok=True);data=(json.dumps(document,sort_keys=True,separators=(",",":"))+"\n").encode();target.write_bytes(data)
    return {"output":str(target),"sha256":hashlib.sha256(data).hexdigest(),"mesh_count":len(meshes),"vertex_count":sum(len(m["vertices"]) for m in meshes),"triangle_count":sum(len(s["indices"])//3 for m in meshes for s in m["surfaces"])}

if __name__ == "__main__":
    parser=argparse.ArgumentParser();parser.add_argument("source",type=Path);parser.add_argument("--output",required=True,type=Path);args=parser.parse_args();print(json.dumps(convert_shape(args.source,args.output),sort_keys=True,indent=2))
