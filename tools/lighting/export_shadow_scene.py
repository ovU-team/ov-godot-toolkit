#!/usr/bin/env python3
"""Write the static casters of a mission with their collision meshes, for tests/native/terrain_object_shadow_compare.cpp.

Read-only on the source tree. Usage: export_shadow_scene.py CASTERS.json DATA_ROOT OUT.txt [MISSION.mis]
Needs dtslib importable (converters/dtslib_loader.py).

TSStatic::buildPolyList (Windows 0x4c0e70) hands the object's collision details to TSShapeInstance::buildPolyList (0x616e30)
and TSMesh::buildPolyList (0x61e970): the details whose lowercase name contains "collision-" (TSStatic::onAdd 0x4c18d0),
each object of the detail's sub shape with a mesh at the detail's object-detail number, frame 0, the vertices taken through the
node's rest transform (default rotation and translation up the parent chain, QuatF::setMatrix as in
export_caster_matrices.py) and then scaled and moved by the object. Triangle primitives give their triples; every other
primitive type is walked as a strip that alternates the slot it overwrites, skipping triples with a repeated index.

Interior instances (InteriorInstance, ClientEditInteriorInstance) are exported with the surfaces that
SceneLighting::TerrainProxy::light feeds to its shadow tree (Windows 0x657380): the last detail level of the interior resource, the
surfaces reached through the zones' surface lists in zone order, each once, that carry the outside-visible flag (0x10 of the surface flags).
For each: the number of winding points, the points in winding order (object space), the fan mask, and the outward plane
(Interior::getPlane with the flip applied).

Output: "SHAPE id count" followed by count lines of nine numbers (three object-space corners, node transform applied),
then "CASTER id" lines of 21 numbers (rows, scale, bounds) as export_caster_matrices.py writes them; "IFILE id count" followed by
count surface lines "n x y z ... fan nx ny nz d", then "ICASTER id" lines of 21 numbers for the instances.
Lights: "LIGHT x y z r g b a brightness radius localAmbient useNormals doubleSidedAmbient castsShadows diffuseRestrictZone ambientRestrictZone inInteriorZone" for each enabled
sgLightObject / ClientEditLightObject whose datablock has LightOn = 1, StaticLight = 1 and SpotLight = 0 (the lights
sgLightObject::registerLights, Windows 0x64f4d0, hands to the terrain as type 4 in the relight pass); the mission's Enable must be 1.
The datablocks come from server/datablocks/light_objects.cs under DATA_ROOT.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from converters.dtslib_loader import require_dtslib  # noqa: E402
from export_caster_matrices import caster_row, quat_matrix_rows, static_casters  # noqa: E402
from converters.interiors.dif.reader import read_dif  # noqa: E402

require_dtslib()
from dtslib import read_shape_file  # noqa: E402


def matmul(a, b):
    """Rows of three plus translation: a * b for 3x4 affine matrices."""
    return [[sum(a[r][k] * b[k][c] for k in range(3)) + (a[r][3] if c == 3 else 0.0) for c in range(4)] for r in range(3)]


def node_world(shape):
    world = []
    for index, node in enumerate(shape.nodes):
        q = shape.default_rotations[index].to_floats()
        rows = quat_matrix_rows(*q)
        t = shape.default_translations[index]
        local = [rows[0] + [t[0]], rows[1] + [t[1]], rows[2] + [t[2]]]
        world.append(matmul(world[node.parent_index], local) if node.parent_index >= 0 else local)
    return world


def strip_triangles(indices):
    if len(indices) < 3:
        return
    a, b = indices[0], indices[1]
    slot_is_b, previous = True, b
    for current in indices[2:]:
        if slot_is_b:
            b = previous
        else:
            a = previous
        slot_is_b = not slot_is_b
        previous = current
        if a != b and a != current and b != current:
            yield a, b, current


def collision_triangles(shape):
    world = node_world(shape)
    triangles = []
    for detail in shape.details:
        if "collision-" not in shape.name(detail.name_index).lower():
            continue
        first = shape.sub_shape_first_object[detail.sub_shape_num]
        for obj in shape.objects[first:first + shape.sub_shape_num_objects[detail.sub_shape_num]]:
            if detail.object_detail_num >= obj.num_meshes:
                continue
            mesh = shape.meshes[obj.start_mesh_index + detail.object_detail_num]
            if mesh is None:
                continue
            m = world[obj.node_index] if obj.node_index >= 0 else [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]
            verts = [tuple(sum(m[r][k] * v[k] for k in range(3)) + m[r][3] for r in range(3)) for v in mesh.verts[:mesh.verts_per_frame or len(mesh.verts)]]
            for p in mesh.primitives:
                idx = mesh.indices[p.start:p.start + p.num_elements]
                if p.mat_index & 0xC0000000 == 0:
                    tris = [tuple(idx[i:i + 3]) for i in range(0, len(idx) - 2, 3)]
                else:
                    tris = list(strip_triangles(idx))
                for a, b, c in tris:
                    triangles.append(verts[a] + verts[b] + verts[c])
    return triangles


def static_point_lights(mission, blocks, interiors=()):
    """The lights of the relight pass as LIGHT lines (see the module docstring); needs the mission text and light_objects.cs."""
    import re
    from dump_light_mask import datablocks, LIGHT_KINDS
    text, db = Path(mission).read_text(errors="replace"), datablocks(blocks)
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"new (\w+)\(", text)]
    lines = []
    for i, (start, kind) in enumerate(starts):
        if kind not in LIGHT_KINDS:
            continue
        span = text[start:starts[i + 1][0] if i + 1 < len(starts) else len(text)]
        field = lambda name: (re.search(r'\b' + name + r'\s*=\s*"([^"]*)"', span) or [None, None])[1]
        d = db.get(field("dataBlock") or "")
        if d is None or field("Enable") != "1" or d.get("LightOn") != "1" or d.get("StaticLight") != "1" or d.get("SpotLight") == "1":
            continue
        position = [float(v) for v in (field("position") or "0 0 0").split()[:3]]
        colour = ([float(v) for v in d.get("Colour", "1 1 1 1").split()] + [1.0] * 4)[:4]
        in_zone = any(point_in_interior_zone(rows, pos, scale, interior, position) for rows, pos, scale, interior in interiors)
        row = position + colour + [float(d.get("Brightness", 1)), float(d.get("Radius", 0)), float(d.get("LocalAmbientAmount", 0)),
                                   float(d.get("UseNormals", 1)), float(d.get("DoubleSidedAmbient", 0)), float(d.get("castsShadows", 0)),
                                   float(d.get("DiffuseRestrictZone", 0)), float(d.get("AmbientRestrictZone", 0)), float(in_zone)]
        lines.append("LIGHT " + " ".join("%.9g" % v for v in row))
    return lines


def interior_zone_for_point(interior, p):
    """Interior::getZoneForPoint (Windows 0x582320): walk the BSP with the point in interior space. Returns the zone of the empty
    leaf reached, or -1 for a solid leaf, the 0xfff marker, or an interior without nodes. Zone 0 is the outside."""
    if not interior.bsp_nodes:
        return -1
    wide = interior.version >= 14
    leaf, solid, low = (0x80000, 0x40000, 0xFFFF) if wide else (0x8000, 0x4000, 0x3FFF)
    node = interior.bsp_nodes[0]
    while True:
        plane, front, back = node
        normal, d = interior.plane(plane & 0x7FFF, bool(plane & 0x8000))
        value = normal[2] * p[2] + p[0] * normal[0] + normal[1] * p[1] + d
        child = back if value < 0 else front  # 0x582320 takes the back child only for a negative distance
        if child & leaf:
            break
        node = interior.bsp_nodes[child]
    if child & solid:
        return -1
    zone = child & low
    return -1 if zone == 0xFFF else zone


def point_in_interior_zone(rows, position, scale, interior, point):
    """InteriorInstance::getPointZone (0x58ef80) for the first detail level: true when the world point is in an inside zone (not 0, not -1).
    rows: the instance's rotation as rows of three (export_caster_matrices.mission_rotation_rows)."""
    if not interior.zones:
        return False
    q = [point[i] - position[i] for i in range(3)]
    local = [sum(rows[r][c] * q[r] for r in range(3)) / scale[c] for c in range(3)]
    zone = interior_zone_for_point(interior, local)
    return zone not in (-1, 0)


def interior_surfaces(interior):
    """Surfaces in the order 0x657380 visits them: zone by zone, each surface once, outside-visible ones only."""
    seen, lines = set(), []
    for _, _, start, count in interior.zones:
        for index in interior.zone_surfaces[start:start + count]:
            if index in seen:
                continue
            seen.add(index)
            s = interior.surfaces[index]
            if not s.flags & 0x10:
                continue
            points = [interior.points[interior.indices[s.winding_start + k]] for k in range(s.winding_count)]
            normal, d = interior.plane(s.plane_index, s.plane_flipped)
            lines.append(" ".join([str(len(points))] + ["%.9g" % v for p in points for v in p] + [str(s.fan_mask)] + ["%.9g" % v for v in normal + (d,)]))
    return lines


def interior_casters(path):
    import json
    return [c for c in json.load(open(path))["casters"] if "Interior" in c["kind"]]


def main(casters_json, root, out, mission=None):
    root = Path(root)
    shapes, lines, missing, loaded = {}, [], 0, {}
    casters = static_casters(casters_json)
    ids = []
    for c in casters:
        if c["file"] not in shapes:
            try:
                shapes[c["file"]] = (len(shapes), collision_triangles(read_shape_file(str(root / c["file"].removeprefix("~/")))))
            except Exception:
                shapes[c["file"]] = (len(shapes), [])
                missing += 1
        ids.append(shapes[c["file"]][0])
    for sid, tris in sorted(shapes.values()):
        lines.append("SHAPE %d %d" % (sid, len(tris)))
        lines.extend(" ".join("%.9g" % v for v in t) for t in tris)
    for sid, c in zip(ids, casters):
        lines.append("CASTER %d " % sid + " ".join("%.9g" % v for v in caster_row(c)))
    interiors, interior_ids, unreadable = {}, [], 0
    for c in interior_casters(casters_json):
        if c["file"] not in interiors:
            try:
                surfaces = interior_surfaces(read_dif(root / c["file"].removeprefix("~/")).detail_levels[-1])
            except Exception:
                surfaces, unreadable = [], unreadable + 1
            interiors[c["file"]] = (len(interiors), surfaces)
        interior_ids.append((interiors[c["file"]][0], c))
    for iid, surfaces in sorted(interiors.values()):
        lines.append("IFILE %d %d" % (iid, len(surfaces)))
        lines.extend(surfaces)
    for iid, c in interior_ids:
        lines.append("ICASTER %d " % iid + " ".join("%.9g" % v for v in caster_row(c)))
    if mission:
        from export_caster_matrices import mission_rotation_rows
        placed = []
        for c in interior_casters(casters_json):
            if c["file"] not in loaded:
                try:
                    loaded[c["file"]] = read_dif(root / c["file"].removeprefix("~/")).detail_levels[0]
                except Exception:
                    loaded[c["file"]] = None
            if loaded[c["file"]] is not None:
                placed.append((mission_rotation_rows(c["rotation"]), c["position"], c["scale"], loaded[c["file"]]))
        lights = static_point_lights(mission, Path(root) / "server/datablocks/light_objects.cs", placed)
        lines.extend(lights)
        print("lights", len(lights))
    print("interiors", len(interiors), "unreadable", unreadable, "instances", len(interior_ids), "surfaces", sum(len(s) for _, s in interiors.values()))
    Path(out).write_text("\n".join(lines) + "\n")
    print("shapes", len(shapes), "without collision triangles or unreadable", sum(1 for _, t in shapes.values() if not t), "(unreadable %d)" % missing,
          "triangles", sum(len(t) for _, t in shapes.values()), "casters", len(casters))


if __name__ == "__main__":
    main(*sys.argv[1:5])