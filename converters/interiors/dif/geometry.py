"""Pure DIF -> Godot geometry conversion (no file output).

Conventions, each bound to onverse.bin or measured on the shipped data:

* Axes: Torque (x, y, z) -> Godot (x, z, -y), the same proper rotation the
  terrain and world asset DTS path uses (determinant +1, so winding is preserved).
* Triangulation: surfaces are drawn as GL_TRIANGLE_STRIP over
  indices[windingStart : windingStart + windingCount] (glDrawElements mode 5
  at 0x82e4147, 0x82e486d, 0x82e5875). Strip triangle j (j >= 2) is
  (w[j-2], w[j-1], w[j]) for even j and (w[j-1], w[j-2], w[j]) for odd j.
* Front faces: the client only ever calls glFrontFace(GL_CW) (six call sites,
  slot 0x8529fb8) and enables GL_CULL_FACE in the interior renderer at
  0x830ceee. Strip triangles are therefore emitted unchanged: Torque's
  clockwise order is Godot's clockwise front face. Across all 401 readable
  DIFs, 99.7% of non-degenerate strip triangles are clockwise with respect to
  the stored surface plane normal (plane index bit 0x8000 = flipped).
* UVs: s = planeX . (x, y, z, 1), t = planeY . (x, y, z, 1) in Torque object
  space (TexGenEq). GBitmap rows are stored top-first, so GL t = 0 is the
  image top, the same origin as Godot UV v.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass, field

from .reader import Interior


def to_godot(p) -> tuple[float, float, float]:
    return (float(p[0]), float(p[2]), -float(p[1]))


def _sub(a, b): return (a[0]-b[0], a[1]-b[1], a[2]-b[2])
def _cross(u, w): return (u[1]*w[2]-u[2]*w[1], u[2]*w[0]-u[0]*w[2], u[0]*w[1]-u[1]*w[0])
def _dot(u, w): return u[0]*w[0]+u[1]*w[1]+u[2]*w[2]


def strip_triangles(winding: list[int]) -> list[tuple[int, int, int]]:
    tris = []
    for j in range(2, len(winding)):
        if j % 2 == 0:
            tris.append((winding[j-2], winding[j-1], winding[j]))
        else:
            tris.append((winding[j-1], winding[j-2], winding[j]))
    return tris


@dataclass
class MeshData:
    # Godot-space vertices with per-surface flat normals and UVs.
    positions: list[tuple[float, float, float]] = field(default_factory=list)
    normals: list[tuple[float, float, float]] = field(default_factory=list)
    uvs: list[tuple[float, float]] = field(default_factory=list)
    # (material_slot, (i0, i1, i2)) zero-based, Torque/Godot clockwise front order.
    triangles: list[tuple[int, tuple[int, int, int]]] = field(default_factory=list)
    orientation: dict = field(default_factory=dict)
    skipped_degenerate: int = 0
    invalid_surfaces: list[dict] = field(default_factory=list)
    uv2: list[tuple[float, float]] = field(default_factory=list)
    vertex_sources: list[tuple[int, int]] = field(default_factory=list)
    triangle_sources: list[tuple[int, int]] = field(default_factory=list)


def lightmap_uv(point, texgen) -> tuple[float, float]:
    """2015 0x5947d0/0x5a6260: local-coordinate packed planes, float32 stores.

    Only the observed positive shift domain is supported; no V flip or texel
    offset belongs in this vertex operation.
    """
    code, offset_s, offset_t = texgen
    axes = ((0, 1), (0, 2), (1, 0), (1, 2), (2, 0), (2, 1))
    selector = code >> 13
    exponents = ((code >> 6) & 63, code & 63)
    if selector >= len(axes) or max(exponents) >= 31:
        raise ValueError("GEO-lightmap-texgen: unsupported packed axes/exponents")
    values = [point[axis] / (1 << exponent) + offset for axis, exponent, offset in
              zip(axes[selector], exponents, (offset_s, offset_t), strict=True)]
    if not all(math.isfinite(v) for v in values):
        raise ValueError("GEO-lightmap-texgen: nonfinite UV2")
    return tuple(struct.unpack("<f", struct.pack("<f", v))[0] for v in values)


def build_mesh(it: Interior, *, include_lightmaps: bool = False) -> MeshData:
    if include_lightmaps and len(it.normal_lightmap_indices) != len(it.surfaces):
        raise ValueError("GEO-lightmap-index: surface/page count mismatch")
    out = MeshData()
    agree = disagree = off_plane = 0
    area_agree = area_total = 0.0
    for si, s in enumerate(it.surfaces):
        end = s.winding_start + s.winding_count
        if end > len(it.indices) or s.plane_index >= len(it.planes) or s.texgen_index >= len(it.texgens) or s.texture_index >= len(it.material_names):
            out.invalid_surfaces.append({"surface": si, "code": "surface_index_out_of_range"})
            continue
        winding = it.indices[s.winding_start:end]
        if any(i >= len(it.points) for i in winding):
            out.invalid_surfaces.append({"surface": si, "code": "winding_point_out_of_range"})
            continue
        n_src, _ = it.plane(s.plane_index, s.plane_flipped)
        n_len = math.sqrt(_dot(n_src, n_src)) or 1.0
        normal = to_godot([c / n_len for c in n_src])
        tx, ty = it.texgens[s.texgen_index]
        local: dict[int, int] = {}
        def vertex(pi: int) -> int:
            if pi not in local:
                p = it.points[pi]
                local[pi] = len(out.positions)
                out.positions.append(to_godot(p))
                if include_lightmaps:
                    out.uv2.append(lightmap_uv(p, s.lightmap_texgen))
                    out.vertex_sources.append((si, pi))
                out.normals.append(normal)
                out.uvs.append((tx[0]*p[0] + tx[1]*p[1] + tx[2]*p[2] + tx[3],
                                ty[0]*p[0] + ty[1]*p[1] + ty[2]*p[2] + ty[3]))
            return local[pi]
        for a, b, c in strip_triangles(winding):
            if len({a, b, c}) < 3:
                out.skipped_degenerate += 1
                continue
            pa, pb, pc = it.points[a], it.points[b], it.points[c]
            g = _cross(_sub(pb, pa), _sub(pc, pa))  # counter-clockwise normal
            length = math.sqrt(_dot(g, g))
            if length < 1e-9:
                out.skipped_degenerate += 1
                continue
            cosine = -_dot(g, n_src) / (length * n_len)  # clockwise normal vs plane
            area_total += 0.5 * length
            if cosine > 0.5: area_agree += 0.5 * length
            if cosine > 0.5: agree += 1
            elif cosine < -0.5: disagree += 1
            else: off_plane += 1
            out.triangles.append((s.texture_index, (vertex(a), vertex(b), vertex(c))))
            if include_lightmaps:
                out.triangle_sources.append((si, it.normal_lightmap_indices[si]))
    judged = agree + disagree
    out.orientation = {
        "torque_front_face": "GL_CW (glFrontFace 0x900 only; GL_CULL_FACE 0x830ceee)",
        "godot_front_face": "clockwise",
        "clockwise_matches_plane": agree,
        "clockwise_opposes_plane": disagree,
        "off_plane_triangles": off_plane,
        "agreement_ratio": (agree / judged) if judged else 1.0,
        "area_weighted_agreement": (area_agree / area_total) if area_total else 1.0,
        "skipped_degenerate": out.skipped_degenerate,
        "policy": "Torque strip winding preserved per triangle; opposing triangles are culled in Torque too",
    }
    return out


def hull_shapes(it: Interior) -> tuple[list[list[tuple[float, float, float]]], list[dict]]:
    """Point sets for each InteriorConvex hull (hullIndices -> points)."""
    shapes, diagnostics = [], []
    for hi, h in enumerate(it.convex_hulls):
        idx = it.hull_indices[h.hull_start:h.hull_start + h.hull_count]
        if len(idx) != h.hull_count or any(i >= len(it.points) for i in idx):
            diagnostics.append({"hull": hi, "code": "hull_index_out_of_range"}); continue
        pts = [it.points[i] for i in idx]
        unique = sorted(set(pts))
        if len(unique) < 4:
            diagnostics.append({"hull": hi, "code": "hull_degenerate", "points": len(unique)}); continue
        tol = 1e-3
        if any(not all(h.min[k]-tol <= p[k] <= h.max[k]+tol for k in range(3)) for p in unique):
            diagnostics.append({"hull": hi, "code": "hull_points_outside_bounds"}); continue
        # Reject flat hulls: Godot cannot build a volume from coplanar points.
        a = unique[0]
        b = max(unique, key=lambda p: _dot(_sub(p, a), _sub(p, a)))
        ab = _sub(b, a)
        c = max(unique, key=lambda p: _dot(_cross(ab, _sub(p, a)), _cross(ab, _sub(p, a))))
        nrm = _cross(ab, _sub(c, a))
        span = max(abs(_dot(nrm, _sub(p, a))) for p in unique) / (math.sqrt(_dot(nrm, nrm)) or 1.0)
        if span < 1e-4:
            diagnostics.append({"hull": hi, "code": "hull_flat"}); continue
        shapes.append([to_godot(p) for p in unique])
    return shapes, diagnostics
