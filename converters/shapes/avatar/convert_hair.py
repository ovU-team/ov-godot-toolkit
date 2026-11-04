"""Source skinned default hair; selection is explicit server compatibility policy."""
from __future__ import annotations
import hashlib
import math
import shutil
from pathlib import Path

DEFAULT_HAIR_ID = "male/hair/hair.base"

# Torque Z-up -> Godot Y-up axis map used by convert_avatar._vector: (x, y, z) -> (x, z, -y).
_AXIS = ((1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, -1.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))
_AXIS_INVERSE = ((1.0, 0.0, 0.0, 0.0), (0.0, 0.0, -1.0, 0.0), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0))


def _mul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)) for i in range(4))


def _rest_matrix(bone):
    x, y, z, w = (float(v) for v in bone["rotation"])
    t = [float(v) for v in bone["translation"]]
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), t[0]),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), t[1]),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), t[2]),
        (0.0, 0.0, 0.0, 1.0),
    )


def _global_rest(bones, index):
    matrix = _rest_matrix(bones[index])
    parent = int(bones[index]["parent"])
    while parent >= 0:
        matrix = _mul(_rest_matrix(bones[parent]), matrix)
        parent = int(bones[parent]["parent"])
    return matrix


def _bind_matrix(initial_transform, avatar_rest):
    """Avatar bind-space transform for one hair skin bone.

    TSSkinMesh skins as node_world * initialTransform * vertex, with
    initialTransform stored row-major (translation in elements 3/7/11). The
    Godot runtime skins with the avatar Skin (bind = inverse global rest), so
    hair vertices are baked through avatar_rest * initialTransform first.
    """
    values = [float(v) for v in initial_transform]
    if len(values) != 16 or not all(math.isfinite(v) for v in values):
        raise ValueError("default hair initial transform malformed")
    torque = tuple(tuple(values[row * 4:row * 4 + 4]) for row in range(4))
    return _mul(avatar_rest, _mul(_mul(_AXIS, torque), _AXIS_INVERSE))


def _apply(matrix, vector, translate):
    w = 1.0 if translate else 0.0
    return [sum(matrix[i][k] * value for k, value in enumerate((*vector, w))) for i in range(3)]

def convert_default_hair(source_root: Path, output: Path, avatar_shape, read_shape, vector, surfaces, bones):
    relative = "onverse/data/live_assets/shapes/avatar/clothes/head/male/hair/hair.base.dts"
    path = source_root / relative
    texture = source_root / "onverse/data/live_assets/shapes/avatar/clothes/head/hair.base.png"
    shape = read_shape(path)
    names = {avatar_shape.node_name(i): i for i in range(len(avatar_shape.nodes))}
    meshes = []
    for obj in shape.objects:
        mesh = shape.meshes[int(obj.start_mesh_index)]
        if mesh is None or int(mesh.mesh_type) != 1:
            raise ValueError("default hair requires a skinned DTS mesh")
        if len(mesh.tverts) != len(mesh.initial_verts):
            raise ValueError("default hair UV count mismatch")
        if len(mesh.initial_transforms) != len(mesh.node_index):
            raise ValueError("default hair bind transform count mismatch")
        rig_index = {str(bone["name"]): int(bone["index"]) for bone in bones}
        bind = []
        for local_bone, node in enumerate(mesh.node_index):
            bone_name = shape.node_name(int(node))
            if bone_name not in rig_index:
                raise ValueError("hair bone absent from avatar rig: " + bone_name)
            bind.append(_bind_matrix(mesh.initial_transforms[local_bone], _global_rest(bones, rig_index[bone_name])))
        local_weights = [[] for _ in mesh.initial_verts]
        weights = [[] for _ in mesh.initial_verts]
        for vertex, local_bone, weight in zip(mesh.vertex_index, mesh.bone_index, mesh.weight):
            vertex, local_bone, weight = int(vertex), int(local_bone), float(weight)
            if not 0 <= vertex < len(weights) or not 0 <= local_bone < len(mesh.node_index) or not math.isfinite(weight) or weight < 0:
                raise ValueError("invalid hair skin influence")
            bone_name = shape.node_name(int(mesh.node_index[local_bone]))
            if bone_name not in names:
                raise ValueError("hair bone absent from avatar: " + bone_name)
            if weight:
                weights[vertex].append((names[bone_name], weight))
                local_weights[vertex].append((local_bone, weight))
        influences = []
        for items in weights:
            if not items or len(items) > 8:
                raise ValueError("unsupported hair influence count")
            total = sum(w for _, w in items)
            influences.append({"bones": [b for b, _ in items] + [0] * (8-len(items)), "weights": [w/total for _, w in items] + [0.0] * (8-len(items))})
        vertices, normals = [], []
        for index, (source_vertex, source_normal) in enumerate(zip(mesh.initial_verts, mesh.initial_norms)):
            total = sum(w for _, w in local_weights[index])
            position, normal = [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]
            for local_bone, weight in local_weights[index]:
                share = weight / total
                p = _apply(bind[local_bone], vector(source_vertex), True)
                n = _apply(bind[local_bone], vector(source_normal), False)
                position = [a + share * b for a, b in zip(position, p)]
                normal = [a + share * b for a, b in zip(normal, n)]
            length = math.sqrt(sum(v * v for v in normal)) or 1.0
            vertices.append(position)
            normals.append([v / length for v in normal])
        meshes.append({"source_object_name": shape.name(obj.name_index), "vertices": vertices, "normals": normals, "bind_space": "avatar global rest * DTS initialTransform (row-major) applied per influence; runtime reuses the avatar Skin", "uvs": [[float(v) for v in uv] for uv in mesh.tverts], "surfaces": surfaces(mesh), "influences": influences})
    shutil.copyfile(texture, output / texture.name)
    return {"asset_id": DEFAULT_HAIR_ID, "selection": "server_compatibility_default_not_original_random_selection", "source": {"path": relative, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}, "material": {"source_name": "hair.base", "source_path": texture.relative_to(source_root).as_posix(), "source_sha256": hashlib.sha256(texture.read_bytes()).hexdigest(), "godot_texture": texture.name}, "meshes": meshes}
