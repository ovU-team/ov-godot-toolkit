"""Bounded reader for Torque Game Engine InteriorResource (.dif) files.

Read path ported to Python from HiGuyMB/dif (BSD-3-Clause, Copyright (c) 2015
HiGuy Smith; see tools/third_party/higuy_dif/ and THIRD_PARTY.md). Field order and widths are
cross-checked against the Onverse client, onverse.bin (stripped i386 ELF):

* InteriorResource::read  - function containing 0x8304c0e (rejects any
  resource version other than 44; message "InteriorResource::read:
  incompatible file version found." at 0x8496844).
* Interior::read          - 0x82f4c50; rejects interior versions greater than
  the bound stored at 0x8526444 (= 14) at 0x82f4c8a.
* BSP node children       - 0x82f52c4: U32 front/back when version > 13,
  otherwise U16.
* Interior::readVehicleCollision - 0x82f3fe0 (0x38-byte convex hull records).

Only parsing happens here. No Torque script is evaluated. Lightmap PNG bytes and source spans are retained without decoding. The normal
conversion path still records lighting as skipped.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

RESOURCE_VERSION = 44
MAX_INTERIOR_VERSION = 14  # onverse.bin 0x8526444
NUM_COORD_BINS = 16
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class DifError(ValueError):
    """Raised when a DIF does not match the supported InteriorResource layout."""


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.pos = 0

    def _take(self, fmt: str) -> tuple:
        size = struct.calcsize(fmt)
        if self.pos + size > len(self.data):
            raise DifError(f"unexpected end of file at byte {self.pos} reading {fmt}")
        out = struct.unpack_from(fmt, self.data, self.pos)
        self.pos += size
        return out

    def u8(self) -> int: return self._take("<B")[0]
    def u16(self) -> int: return self._take("<H")[0]
    def s16(self) -> int: return self._take("<h")[0]
    def u32(self) -> int: return self._take("<I")[0]
    def s32(self) -> int: return self._take("<i")[0]
    def f32(self) -> float: return self._take("<f")[0]

    def count(self, limit: int = 1 << 26) -> int:
        n = self.u32()
        if n > limit:
            raise DifError(f"implausible vector length {n} at byte {self.pos - 4}")
        return n

    def array(self, code: str, n: int) -> list:
        return list(self._take("<%d%s" % (n, code))) if n else []

    def vec(self, code: str) -> list:
        return self.array(code, self.count())

    def vec3s(self) -> list[tuple[float, float, float]]:
        flat = self.array("f", 3 * self.count())
        return [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]

    def records(self, fn: Callable[["_Reader"], Any]) -> list:
        return [fn(self) for _ in range(self.count())]

    def string(self) -> str:
        n = self.u8()
        raw = self._take("<%ds" % n)[0] if n else b""
        return raw.decode("latin-1")

    def dictionary(self) -> list[tuple[str, str]]:
        return [(self.string(), self.string()) for _ in range(self.count())]

    def read_as(self, code: str, alt_code: str, use_alt: Callable[[bool, int], bool]) -> list[int]:
        """HiGuy IO::read_as: a set sign bit on the count adds one param byte
        and may select the narrower element type."""
        n = self.u32()
        signed = bool(n & 0x80000000)
        param = 0
        if signed:
            n ^= 0x80000000
            param = self.u8()
        if n > 1 << 26:
            raise DifError(f"implausible index-list length {n}")
        return self.array(alt_code if use_alt(signed, param) else code, n)

    def png(self) -> int:
        """Skip one embedded PNG by walking its chunks; return its byte size."""
        start = self.pos
        if self.data[self.pos:self.pos + 8] != PNG_SIGNATURE:
            raise DifError(f"expected embedded PNG at byte {self.pos}")
        self.pos += 8
        while True:
            length = self._take(">I")[0]  # PNG chunk lengths are big-endian
            kind = self._take("4s")[0]
            if self.pos + length + 4 > len(self.data):
                raise DifError("truncated embedded PNG chunk")
            self.pos += length + 4
            if kind == b"IEND":
                return self.pos - start


@dataclass
class Surface:
    winding_start: int
    winding_count: int
    plane_index: int
    plane_flipped: bool
    texture_index: int
    texgen_index: int
    flags: int
    fan_mask: int
    lightmap_texgen: tuple[int, float, float]
    light_count: int
    light_state_info_start: int
    map_offset: tuple[int, int]
    map_size: tuple[int, int]
    source_span: tuple[int, int] = (0, 0)


@dataclass
class ConvexHull:
    hull_start: int
    hull_count: int
    min: tuple[float, float, float]
    max: tuple[float, float, float]
    surface_start: int
    surface_count: int
    plane_start: int
    poly_list_plane_start: int
    poly_list_point_start: int
    poly_list_string_start: int


@dataclass
class Interior:
    version: int
    detail_level: int
    min_pixels: int
    bounding_box: tuple[float, ...]
    bounding_sphere: tuple[float, ...]
    normals: list[tuple[float, float, float]] = field(default_factory=list)
    planes: list[tuple[int, float]] = field(default_factory=list)
    points: list[tuple[float, float, float]] = field(default_factory=list)
    texgens: list[tuple[tuple[float, ...], tuple[float, ...]]] = field(default_factory=list)
    material_list_version: int = 0
    material_names: list[str] = field(default_factory=list)
    indices: list[int] = field(default_factory=list)
    surfaces: list[Surface] = field(default_factory=list)
    null_surface_count: int = 0
    zone_count: int = 0
    # Interior::Zone start and count of each zone's run in zone_surfaces (portalStart, portalCount, surfaceStart,
    # surfaceCount), and the surface indices of those runs; the shadow pass walks them (Windows 0x657380).
    # BSP nodes as stored: (plane index with the 0x8000 flip bit, front child, back child). A child with the leaf bit
    # (0x8000 below version 14, 0x80000 from 14) is a leaf; bit 0x4000 / 0x40000 marks a solid leaf; the low 14 / 16
    # bits of an empty leaf are its zone (0xfff meaning none). Interior::getZoneForPoint (Windows 0x582320) walks them.
    bsp_nodes: list[tuple[int, int, int]] = field(default_factory=list)
    zones: list[tuple[int, int, int, int]] = field(default_factory=list)
    zone_surfaces: list[int] = field(default_factory=list)
    portal_count: int = 0
    bsp_node_count: int = 0
    solid_leaf_count: int = 0
    lightmap_count: int = 0
    lightmap_bytes: int = 0
    convex_hulls: list[ConvexHull] = field(default_factory=list)
    hull_indices: list[int] = field(default_factory=list)
    hull_plane_indices: list[int] = field(default_factory=list)
    hull_surface_indices: list[int] = field(default_factory=list)
    poly_list_plane_indices: list[int] = field(default_factory=list)
    poly_list_point_indices: list[int] = field(default_factory=list)
    poly_list_strings: bytes = b""
    animated_light_count: int = 0
    sub_object_count: int = 0
    has_alarm: bool = False
    normal_lightmap_indices: list[int] = field(default_factory=list)
    alarm_lightmap_indices: list[int] = field(default_factory=list)
    lightmap_index_spans: list[tuple[int, int]] = field(default_factory=list)
    lightmap_pngs: list[bytes] = field(default_factory=list)
    lightmap_png_spans: list[tuple[int, int]] = field(default_factory=list)
    source_span: tuple[int, int] = (0, 0)

    def plane(self, index: int, flipped: bool = False) -> tuple[tuple[float, float, float], float]:
        """Torque Interior::getPlane: PlaneF(normal[normalIndex], d), negated
        when the surface stores the 0x8000 flip bit."""
        normal_index, d = self.planes[index]
        n = self.normals[normal_index]
        if flipped:
            return (-n[0], -n[1], -n[2]), -d
        return n, d


@dataclass
class InteriorResource:
    version: int
    preview_bytes: int
    detail_levels: list[Interior]
    sub_objects: list[Interior]
    trigger_count: int
    path_follower_count: int
    force_field_count: int
    ai_special_node_count: int
    vehicle_collision: bool
    game_entity_count: int
    trailing_bytes: int
    skipped_features: list[str]


def _texgen(r: _Reader):
    x = r._take("<4f")
    y = r._take("<4f")
    return (x, y)


def _bsp_node(version: int):
    def read(r: _Reader):
        plane = r.u16()
        if version >= 14:  # onverse.bin 0x82f52c4
            return (plane, r.u32(), r.u32())
        return (plane, r.u16(), r.u16())
    return read


def _surface(version: int, r: _Reader) -> Surface:
    start = r.pos
    winding_start = r.u32()
    winding_count = r.u32() if version >= 13 else r.u8()
    plane = r.u16()
    texture_index = r.u16()
    texgen_index = r.u32()
    flags = r.u8()
    fan_mask = r.u32()
    # HiGuyMB/dif 818a7d95 reads 9 extra bytes when flags & 0x20 (custom
    # transparent interiors). No shipped Onverse surface sets 0x20, and all
    # 401 readable files end exactly at EOF without them, so they are not read.
    lm = (r.u16(), r.f32(), r.f32())
    light_count = r.u16()
    light_state = r.u32()
    if version >= 13:
        off = (r.u32(), r.u32()); size = (r.u32(), r.u32())
    else:
        off = (r.u8(), r.u8()); size = (r.u8(), r.u8())
    return Surface(winding_start, winding_count, plane & 0x7FFF, bool(plane & 0x8000), texture_index,
                   texgen_index, flags, fan_mask, lm, light_count, light_state, off, size, (start, r.pos))


def _hull(version: int):
    def read(r: _Reader) -> ConvexHull:
        hs = r.u32(); hc = r.u16()
        mnx, mxx, mny, mxy, mnz, mxz = r._take("<6f")
        ss = r.u32(); sc = r.u16()
        ps, plps, plpt, plst = r._take("<4I")
        if version >= 12:
            r.u8()
        return ConvexHull(hs, hc, (mnx, mny, mnz), (mxx, mxy, mxz), ss, sc, ps, plps, plpt, plst)
    return read


def read_interior(r: _Reader, skipped: set[str]) -> Interior:
    start = r.pos
    version = r.u32()
    if version > MAX_INTERIOR_VERSION:
        raise DifError(f"interior version {version} exceeds onverse.bin bound {MAX_INTERIOR_VERSION}")
    if version == 4 or 2 <= version <= 5 or version >= 10:
        # Present in other engines' branches but never in onverse data; refuse
        # rather than guess.
        raise DifError(f"interior version {version} layout is not supported by this bounded reader")
    it = Interior(version, r.u32(), r.u32(), r._take("<6f"), r._take("<4f"))
    has_alarm = r.u8(); r.u32()  # numLightStateEntries
    it.has_alarm = bool(has_alarm)
    if has_alarm:
        skipped.add("alarm_lighting_state")
    it.normals = r.vec3s()
    it.planes = r.records(lambda q: (q.u16(), q.f32()))
    it.points = r.vec3s()
    r.vec("B")  # pointVisibility
    it.texgens = r.records(_texgen)
    it.bsp_nodes = r.records(_bsp_node(version))
    it.bsp_node_count = len(it.bsp_nodes)
    it.solid_leaf_count = len(r.records(lambda q: (q.u32(), q.u16())))
    it.material_list_version = r.u8()
    it.material_names = [r.string() for _ in range(r.count())]
    it.indices = r.read_as("I", "H", lambda signed, param: bool(param))
    r.records(lambda q: (q.u32(), q.u32()))  # windingIndex (per-zone surface windings)
    if version >= 12:
        r.records(lambda q: q._take("<4i"))
    def zone(q: _Reader):
        portal_start, portal_count, surface_start, surface_count = q.u16(), q.u16(), q.u32(), q.u32()
        if version >= 12:
            q.u32(); q.u32()
        return (portal_start, portal_count, surface_start, surface_count)
    it.zones = r.records(zone)
    it.zone_count = len(it.zones)
    it.zone_surfaces = r.read_as("H", "H", lambda s, p: False)  # zoneSurface
    if version >= 12:
        r.vec("I")
    r.read_as("H", "H", lambda s, p: False)  # zonePortalList
    it.portal_count = len(r.records(lambda q: (q.u16(), q.u16(), q.u32(), q.u16(), q.u16())))
    it.surfaces = r.records(lambda q: _surface(version, q))
    for name in ("normal_lightmap_indices", "alarm_lightmap_indices"):
        index_start = r.pos
        values = r.read_as("B", "I", lambda s, p: True) if version >= 13 else r.vec("B")
        setattr(it, name, values)
        it.lightmap_index_spans.append((index_start, r.pos))
    def null_surface(q: _Reader):
        q.u32(); q.u16(); q.u8()
        q.u32() if version >= 13 else q.u8()
    it.null_surface_count = len(r.records(null_surface))
    n_lm = r.count()
    for _ in range(n_lm):
        png_start = r.pos
        it.lightmap_bytes += r.png()
        it.lightmap_pngs.append(r.data[png_start:r.pos])
        it.lightmap_png_spans.append((png_start, r.pos))
        r.u8()  # keepLightMap
    it.lightmap_count = n_lm
    r.read_as("I", "H", lambda signed, p: signed)  # solidLeafSurface
    it.animated_light_count = len(r.records(lambda q: q._take("<IIHHI")))
    r.records(lambda q: (q._take("<BBBIIH")))  # lightState
    r.records(lambda q: q._take("<IIH"))  # stateData
    n_state = r.count(); r.u32()  # stateDataBuffer size, flags
    r.array("B", n_state)
    r.vec("B")  # nameBuffer
    it.sub_object_count = r.u32()
    if it.sub_object_count:
        raise DifError("interior sub-objects are not supported by this bounded reader")
    it.convex_hulls = r.records(_hull(version))
    r.vec("B")  # convexHullEmitStringCharacter
    it.hull_indices = r.read_as("I", "H", lambda signed, p: signed)
    it.hull_plane_indices = r.read_as("H", "H", lambda s, p: True)
    r.read_as("I", "H", lambda signed, p: signed)  # hullEmitStringIndex
    it.hull_surface_indices = r.read_as("I", "H", lambda signed, p: signed)
    it.poly_list_plane_indices = r.read_as("H", "H", lambda s, p: True)
    it.poly_list_point_indices = r.read_as("I", "H", lambda signed, p: signed)
    it.poly_list_strings = bytes(r.vec("B"))
    r.array("I", 2 * NUM_COORD_BINS * NUM_COORD_BINS)
    r.read_as("H", "H", lambda s, p: True)  # coordBinIndex
    r.u32()  # coordBinMode
    r._take("<4B"); r._take("<4B")  # base / alarm ambient colour
    r._take("<3I")  # texNormal/texMatrix/texMatIndex counts (version < 11)
    if r.u32():  # extendedLightMapData
        r.u32(); r.u32()
        skipped.add("extended_lightmap_data")
    it.source_span = (start, r.pos)
    return it


def _skip_vehicle_collision(r: _Reader) -> None:
    r.u32()
    r.records(_hull(0)); r.vec("B")
    for code in ("I", "H", "I", "I", "H", "I"):
        r.vec(code)
    r.vec("B")
    r.records(lambda q: (q.u32(), q.u16(), q.u8(), q.u32()))
    r.vec3s(); r.records(lambda q: q._take("<4f")); r.vec("I"); r.records(lambda q: (q.u32(), q.u32()))


def read_dif_bytes(data: bytes) -> InteriorResource:
    r = _Reader(data)
    version = r.u32()
    if version != RESOURCE_VERSION:
        raise DifError(f"InteriorResource version {version} != {RESOURCE_VERSION} (onverse.bin 0x8304c0e)")
    skipped: set[str] = set()
    preview = r.png() if r.u8() else 0
    details = [read_interior(r, skipped) for _ in range(r.count(4096))]
    subs = [read_interior(r, skipped) for _ in range(r.count(4096))]
    def trigger(q: _Reader):
        q.string(); q.string()
        q.vec3s(); q.records(lambda z: z._take("<4f")); q.records(lambda z: z._take("<4I"))
        q._take("<3f")
    triggers = r.records(trigger)
    def follower(q: _Reader):
        q.string(); q.string(); q.u32(); q._take("<3f"); q.dictionary(); q.vec("I")
        q.records(lambda z: z._take("<3f4fII")); q.u32()
    followers = r.records(follower)
    def force_field(q: _Reader):
        raise DifError("force fields are not supported by this bounded reader")
    fields = r.records(force_field)
    nodes = r.records(lambda q: (q.string(), q._take("<3f")))
    vehicle = False
    # onverse.bin 0x8305536: vehicle collision only when the flag equals 1.
    if r.u32() == 1:
        _skip_vehicle_collision(r); vehicle = True
    entities = 0
    # 0x8305562: game entities only when the flag equals 2; that branch reads
    # one further U32 after the entity list (0x83056d6).
    if r.u32() == 2:
        entities = len(r.records(lambda q: (q.string(), q.string(), q._take("<3f"), q.dictionary())))
        r.u32()
    if subs: skipped.add("sub_object_interiors")
    if triggers: skipped.add("interior_triggers")
    if followers: skipped.add("pathed_interiors")
    if nodes: skipped.add("ai_special_nodes")
    if vehicle: skipped.add("vehicle_collision")
    if entities: skipped.add("game_entities")
    if any(d.lightmap_count for d in details): skipped.add("lightmaps")
    if any(d.portal_count or d.zone_count > 1 for d in details): skipped.add("zones_portals_visibility")
    if any(d.animated_light_count for d in details): skipped.add("animated_lights")
    return InteriorResource(version, preview, details, subs, len(triggers), len(followers), len(fields),
                            len(nodes), vehicle, entities, len(data) - r.pos, sorted(skipped))


def read_dif(path: str | Path) -> InteriorResource:
    return read_dif_bytes(Path(path).read_bytes())
