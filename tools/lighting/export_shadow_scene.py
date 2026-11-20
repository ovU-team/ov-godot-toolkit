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
Interior BSPs: "IBSPFILE id" followed by the "IBSP" block of interior_bsp_lines (detail level 0).
Water blocks: "WATER x y z sx sy sz shoreDepth tile" per WaterBlock (position, scale, no rotation).
Terrain: "TILE 0|1", the terrain block's `tile` field (TerrainBlock +0x3a8; the constructor stores 1 at 0x60685a, so a block without the field tiles), written when a mission is given.
Animated line-of-sight meshes: "LANIM shapeId meshIndex cyclic duration keys" after the shape's LSHAPE meshes, then one line "dx dy dz" per keyframe: the
shape-space displacement of that LOS mesh from its rest pose in the "root" sequence (root_translation_deltas); only translation is exported and a shape whose
"root" rotates or scales a LOS node stops the export (UnsupportedLosAnimation). "WORLD name" (the mission's file name up to its first dot) seeds the per-instance phases of the compare tool.
Replicators: "REPL shapeId" and the numbers replicator_line documents, one per fxShapeReplicator / ClientEditShapeReplicator of the casters file;
the replicator's shape file gets a SHAPE and LSHAPE entry like a caster's.
Lights: "LIGHT x y z r g b a brightness radius localAmbient useNormals doubleSidedAmbient castsShadows diffuseRestrictZone ambientRestrictZone lightZoneNonZero otherZone(-1 none, 0 root, 1 other)" for each enabled
sgLightObject / ClientEditLightObject whose datablock has LightOn = 1, StaticLight = 1 and SpotLight = 0 (the lights
sgLightObject::registerLights, Windows 0x64f4d0, hands to the terrain as type 4 in the relight pass); the mission's Enable must be 1.
The datablocks come from server/datablocks/light_objects.cs under DATA_ROOT.
"""
import re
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


class UnsupportedLosAnimation(ValueError):
    """A line-of-sight node whose "root" sequence rotates or scales it (or an ancestor); only translation is posed."""


def los_mesh_entries(shape):
    """The meshes TSStatic::castRay (Windows 0x4c0d90) tests, as lists of triangles (shape space, node rest transform applied).

    TSStatic::onAdd (0x4c18d0) builds the list: for each detail whose lower-case name contains "collision-" at detail index k, the detail
    named "LOS-<k + 9>" when the shape has one, else the collision detail itself; then every detail whose name contains "los-" that is not
    listed yet. TSShapeInstance::castRay (0x617260) hands each object's mesh of the detail to TSMesh::castRay (0x6202b0)."""
    world = node_world(shape)
    names = [shape.name(d.name_index).lower() for d in shape.details]
    chosen = []
    for k, name in enumerate(names):
        if "collision-" in name:
            chosen.append(names.index("los-%d" % (k + 9)) if ("los-%d" % (k + 9)) in names else k)
    for k, name in enumerate(names):
        if "los-" in name and k not in chosen:
            chosen.append(k)
    meshes = []
    for k in chosen:
        detail = shape.details[k]
        first = shape.sub_shape_first_object[detail.sub_shape_num]
        for obj in shape.objects[first:first + shape.sub_shape_num_objects[detail.sub_shape_num]]:
            if detail.object_detail_num >= obj.num_meshes:
                continue
            mesh = shape.meshes[obj.start_mesh_index + detail.object_detail_num]
            if mesh is None:
                continue
            m = world[obj.node_index] if obj.node_index >= 0 else [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]
            verts = [tuple(sum(m[r][c] * v[c] for c in range(3)) + m[r][3] for r in range(3)) for v in mesh.verts[:mesh.verts_per_frame or len(mesh.verts)]]
            tris = []
            for p in mesh.primitives:
                idx = mesh.indices[p.start:p.start + p.num_elements]
                if p.mat_index & 0xC0000000 == 0:
                    ts = [tuple(idx[i:i + 3]) for i in range(0, len(idx) - 2, 3)]
                else:
                    ts = list(strip_triangles(idx))
                tris.extend(verts[a] + verts[b] + verts[c] for a, b, c in ts)
            meshes.append((tris, obj.node_index))
    return meshes


def los_meshes(shape):
    """The line-of-sight meshes of los_mesh_entries, triangles only."""
    return [tris for tris, _ in los_mesh_entries(shape)]


def root_translation_deltas(shape, node_index):
    """The "root" sequence of a shape as a translation of the mesh carried by `node_index`, or None when the sequence leaves that node alone.

    A ghost TSStatic with a sequence named "root" starts it at a random position and advances it every frame (TSStatic::onAdd 0x4c18d0,
    thread 0x6335e0 / 0x633720, the position being the global random number 0x86c8a8 times 2^-31; the advance 0x4c1330 -> 0x4c0760). TSStatic::castRay
    (0x4c0d90) poses the nodes (0x616a80) and moves the ray into each piece's node space (0x617260) before the hull test (0x6202b0).

    Returns (cyclic, duration, deltas): deltas[k] is the shape-space displacement of the node's mesh at keyframe k from its rest (default) pose, the
    node's own and its ancestors' animated translations applied through the unchanged default rotations. Raises UnsupportedLosAnimation when the sequence
    animates the rotation or scale of the node or an ancestor, which would need the posed matrix and not a displacement."""
    sequence = next((q for q in shape.sequences if shape.name(q.name_index).lower() == "root"), None)
    if sequence is None:
        return None
    chain = []
    node = node_index
    while node >= 0:
        chain.append(node)
        node = shape.nodes[node].parent_index
    moving = list(sequence.translation_matters.indices())
    if any(n in sequence.rotation_matters.indices() or n in sequence.scale_matters.indices() for n in chain):
        raise UnsupportedLosAnimation("root rotates or scales a line-of-sight node (node %d)" % node_index)
    if not any(n in moving for n in chain):
        return None
    keys = sequence.num_keyframes
    rest = node_world(shape)[node_index]
    deltas = []
    for key in range(keys):
        base = [row[:] for row in rest]
        override = {n: shape.node_translations[sequence.base_translation + moving.index(n) * keys + key] for n in chain if n in moving}
        world = []
        for index, nd in enumerate(shape.nodes):
            if index not in chain:
                world.append(None)
                continue
            rows = quat_matrix_rows(*shape.default_rotations[index].to_floats())
            t = override.get(index, shape.default_translations[index])
            local = [rows[0] + [t[0]], rows[1] + [t[1]], rows[2] + [t[2]]]
            world.append(matmul(world[nd.parent_index], local) if nd.parent_index >= 0 else local)
        posed = world[node_index]
        deltas.append(tuple(posed[r][3] - base[r][3] for r in range(3)))
    return sequence.is_cyclic(), sequence.duration, deltas


def obb_side(interior, plane_word, center, axes, half):
    """Which side of a BSP plane an oriented box lies on: 1 in front, -1 behind, 0 straddling (Windows 0x4c7e50): with dist = n . centre + d and
    radius the sum over the three half-extent vectors of |n . v|, 1 when radius < dist, -1 when dist <= -radius, else 0. Interior::scanZones'
    recursion (0x588b40) negates the answer when the stored plane index has the 0x8000 flip bit; the plane itself is not flipped.
    `axes` are unit directions and `half` the common half extent, so each half-extent vector is half * axis."""
    normal, d = interior.plane(plane_word & 0x7FFF, False)
    dist = sum(normal[i] * center[i] for i in range(3)) + d
    radius = sum(abs(half * sum(normal[i] * axis[i] for i in range(3))) for axis in axes)
    side = 1 if radius < dist else -1 if dist <= -radius else 0
    return -side if plane_word & 0x8000 else side


def scan_zones(interior, center, axes, half):
    """Interior::scanZones (Windows 0x588c60 over the recursion 0x588b40) for a box in interior space. Returns (touches_outside, zones):
    the distinct non-zero zones of the empty leaves the box reaches, and True when it reaches zone 0 or no zone at all."""
    wide = interior.version >= 14
    leaf, solid, low = (0x80000, 0x40000, 0xFFFF) if wide else (0x8000, 0x4000, 0x3FFF)
    found = []

    def walk(child):
        while True:
            if child & leaf:
                if child & solid:
                    return
                zone = child & low
                if zone != 0xFFF and zone not in found:
                    found.append(zone)
                return
            plane, front, back = interior.bsp_nodes[child]
            side = obb_side(interior, plane, center, axes, half)
            if side == -1:
                child = back
            elif side == 0:
                walk(front)
                child = back
            else:
                child = front

    if interior.bsp_nodes:
        walk(0)
    outside = not found or 0 in found
    return outside, [z for z in found if z != 0]


def light_zones(position, interiors):
    """(light zone, other zone) of a light object at `position` as LightInfo +0x4c / +0x50 hold them: zones are 0 for the outside or
    (interior index, local zone); the other zone is -1 when the object overlaps no zone besides its own. The overlap list follows
    SceneGraph::rezoneObject (0x5d3290): interiors from the last to the first, stopping after the first that does not also reach the
    outside, then the root zone; sgLightObject::registerLights (0x64f4d0) takes the first entry of the reversed list that differs from
    the light's zone. The scene graph's order of interiors is taken to be the mission's."""
    light = 0
    for index, (rows, pos, scale, interior) in enumerate(interiors):
        if not interior.zones:
            continue
        q = [position[i] - pos[i] for i in range(3)]
        local = [sum(rows[r][c] * q[r] for r in range(3)) / scale[c] for c in range(3)]
        zone = interior_zone_for_point(interior, local)
        if zone not in (-1, 0):
            light = (index, zone)
            break
    stack = []
    broke = False
    for index in range(len(interiors) - 1, -1, -1):
        rows, pos, scale, interior = interiors[index]
        box = getattr(interior, "bounding_box", None)
        q = [position[i] - pos[i] for i in range(3)]
        center = [sum(rows[r][c] * q[r] for r in range(3)) / scale[c] for c in range(3)]
        if box is not None and any(center[i] + 0.5 < box[i] - 1e-6 or center[i] - 0.5 > box[3 + i] + 1e-6 for i in range(3)):
            continue
        axes = [[rows[j][c] / scale[c] for c in range(3)] for j in range(3)]
        outside, zones = scan_zones(interior, center, axes, 0.5)
        stack.extend((index, z) for z in zones)
        if not outside:
            broke = True
            break
    if not broke:
        stack.append(0)
    other = next((z for z in reversed(stack) if z != light), -1)
    return light, other


def terrain_tile_line(text):
    """The TILE line of the scene for the mission text: the terrain block's `tile` field, 1 when the field is absent (0x60685a stores 1 in the constructor).

    Returns None when the mission has no terrain block, so the compare tool keeps its own default (tiled)."""
    block = re.search(r'new\s+(?:ClientEdit)?TerrainBlock\s*\([^)]*\)\s*\{(.*?)\n\s*\};', text, re.S)
    if not block:
        return None
    field = re.search(r'^\s*tile\s*=\s*"([^"]*)"', block.group(1), re.M)
    return "TILE %d" % (1 if field is None or field.group(1).strip() not in ("0", "false", "") else 0)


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
        light_zone, other_zone = light_zones(position, interiors)
        row = position + colour + [float(d.get("Brightness", 1)), float(d.get("Radius", 0)), float(d.get("LocalAmbientAmount", 0)),
                                   float(d.get("UseNormals", 1)), float(d.get("DoubleSidedAmbient", 0)), float(d.get("castsShadows", 0)),
                                   float(d.get("DiffuseRestrictZone", 0)), float(d.get("AmbientRestrictZone", 0)), float(light_zone != 0),
                                   float(-1 if other_zone == -1 else 0 if other_zone == 0 else 1)]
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


def water_list(path):
    import json
    return json.load(open(path)).get("water", [])


def replicator_list(path):
    import json
    return json.load(open(path)).get("replicators", [])


def replicator_line(shape_id, r):
    """"REPL" line for tests/native/terrain_object_shadow_compare.cpp: the shape id, then the numbers of native_core::ReplicatorSettings in the order
    seed count retries innerX innerY outerX outerY allowTerrain allowInteriors allowStatics allowWater allowWaterSurface alignToTerrain slope
    alignment(3) fixAspect scaleMin(3) scaleMax(3) rotateMin(3) rotateMax(3) offsetZ hide interactions, then the replicator's object-to-world rows (12)
    and the shape's object-space bounds (6)."""
    f = r["fields"]
    num = lambda name, count: [float(v) for v in (f[name].split() + ["0"] * count)[:count]]
    flag = lambda name: 1.0 if f[name].strip() in ("1", "true") else 0.0
    seed_raw = f["Seed"].strip()
    try:
        seed = int(seed_raw)
    except ValueError:
        seed = int(float(seed_raw))
    values = ([float(f["ShapeCount"]), float(f["ShapeRetries"])] + [float(int(float(f[k]))) for k in ("InnerRadiusX", "InnerRadiusY", "OuterRadiusX", "OuterRadiusY")]
              + [flag(k) for k in ("AllowOnTerrain", "AllowOnInteriors", "AllowOnStatics", "AllowOnWater", "AllowWaterSurface", "AlignToTerrain")]
              + [float(int(float(f["AllowedTerrainSlope"])))] + num("TerrainAlignment", 3) + [flag("FixShapeAspect")] + num("ShapeScaleMin", 3) + num("ShapeScaleMax", 3)
              + num("ShapeRotateMin", 3) + num("ShapeRotateMax", 3) + [float(int(float(f["OffsetZ"]))), flag("HideReplications"), flag("Interactions")])
    row = caster_row({"position": r["position"], "rotation": r["rotation"], "scale": [1.0, 1.0, 1.0], "box": r["box"]})
    return "REPL %d %d " % (shape_id, seed) + " ".join("%.9g" % v for v in values + row[:12] + row[15:21])


def interior_bsp_lines(interior):
    """"IBSP version nodes planes" then one "planeWord front back" line per BSP node and one "nx ny nz d" line per plane index, for Interior::castRay_r
    (Windows 0x588400): detail level 0 (InteriorInstance::castRay 0x58f4d0 asks the first detail level)."""
    lines = ["IBSP %d %d %d" % (interior.version, len(interior.bsp_nodes), len(interior.planes))]
    lines.extend("%d %d %d" % node for node in interior.bsp_nodes)
    for normal_index, d in interior.planes:
        n = interior.normals[normal_index]
        lines.append(" ".join("%.9g" % v for v in (n[0], n[1], n[2], d)))
    return lines


def interior_casters(path):
    import json
    return [c for c in json.load(open(path))["casters"] if "Interior" in c["kind"]]


def main(casters_json, root, out, mission=None):
    root = Path(root)
    shapes, lines, missing, loaded = {}, [], 0, {}
    casters = static_casters(casters_json)
    replicators = replicator_list(casters_json)
    ids = []
    for c in casters:
        if c["file"] not in shapes:
            try:
                shapes[c["file"]] = (len(shapes), collision_triangles(read_shape_file(str(root / c["file"].removeprefix("~/")))))
            except Exception:
                shapes[c["file"]] = (len(shapes), [])
                missing += 1
        ids.append(shapes[c["file"]][0])
    replicator_ids = []
    for r in replicators:
        if r["file"] not in shapes:
            try:
                shapes[r["file"]] = (len(shapes), collision_triangles(read_shape_file(str(root / r["file"].removeprefix("~/")))))
            except Exception:
                shapes[r["file"]] = (len(shapes), [])
                missing += 1
        replicator_ids.append(shapes[r["file"]][0])
    for sid, tris in sorted(shapes.values()):
        lines.append("SHAPE %d %d" % (sid, len(tris)))
        lines.extend(" ".join("%.9g" % v for v in t) for t in tris)
    for path, (sid, _) in sorted(shapes.items(), key=lambda kv: kv[1][0]):
        try:
            shape = read_shape_file(str(root / path.removeprefix("~/")))
            entries = los_mesh_entries(shape)
            animations = [root_translation_deltas(shape, node) if node >= 0 else None for _, node in entries]
        except UnsupportedLosAnimation:
            raise
        except Exception:
            entries, animations = [], []
        lines.append("LSHAPE %d %d" % (sid, len(entries)))
        for tris, _ in entries:
            lines.append("MESH %d" % len(tris))
            lines.extend(" ".join("%.9g" % v for v in t) for t in tris)
        for mesh_index, animation in enumerate(animations):
            if animation is None:
                continue
            cyclic, duration, deltas = animation
            lines.append("LANIM %d %d %d %.9g %d" % (sid, mesh_index, 1 if cyclic else 0, duration, len(deltas)))
            lines.extend(" ".join("%.9g" % v for v in d) for d in deltas)
    for sid, c in zip(ids, casters):
        lines.append("CASTER %d " % sid + " ".join("%.9g" % v for v in caster_row(c)))
    for sid, r in zip(replicator_ids, replicators):
        lines.append(replicator_line(sid, r))
    for w in water_list(casters_json):
        lines.append("WATER " + " ".join("%.9g" % v for v in w["position"] + w["scale"] + [w["shoreDepth"], 1.0 if w["tile"] else 0.0]))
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
    for path, (iid, _) in sorted(interiors.items(), key=lambda kv: kv[1][0]):
        try:
            bsp = interior_bsp_lines(read_dif(root / path.removeprefix("~/")).detail_levels[0])
        except Exception:
            bsp = ["IBSP 0 0 0"]
        lines.append("IBSPFILE %d" % iid)
        lines.extend(bsp)
    for iid, c in interior_ids:
        lines.append("ICASTER %d " % iid + " ".join("%.9g" % v for v in caster_row(c)))
    if mission:
        lines.append("WORLD " + Path(mission).name.split(".")[0])
        tile_line = terrain_tile_line(Path(mission).read_text(errors="replace"))
        if tile_line:
            lines.append(tile_line)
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