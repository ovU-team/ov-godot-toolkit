"""Shadow caster tools: the footprint check against a hand-derived prism, and the caster list's unresolved path."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHECK = ROOT / "tools/lighting/check_caster_footprints.py"
DUMP = ROOT / "tools/lighting/dump_shadow_casters.py"


def covered_rows_cols(caster, azimuth=0.0, elevation=45.0):
    """Run the footprint check on flat zero ground and return the set of covered (row, col) lexels."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "casters.json").write_text(json.dumps({"casters": [caster]}))
        (tmp / "t.ter").write_bytes(b"\0" + bytes(131072) + bytes(8))
        (tmp / "o.bgr").write_bytes(bytes(512 * 512 * 3))
        (tmp / "r.bgr").write_bytes(bytes(512 * 512 * 3))
        subprocess.run([sys.executable, str(CHECK), str(tmp / "casters.json"), str(tmp / "t.ter"), str(tmp / "o.bgr"),
                        str(tmp / "r.bgr"), str(azimuth), str(elevation), str(tmp / "cov.bin")], check=True, capture_output=True)
        data = (tmp / "cov.bin").read_bytes()
    return {(i // 512, i % 512) for i, v in enumerate(data) if v}


class TestFootprint(unittest.TestCase):
    def test_prism_of_a_box(self):
        """Protects: the ray-box test of the footprint check, in position, extent, and elevation.
        Truth: hand derivation. Box [-5, 6.5] x [-5, 5] x [-5, 5] at (0, 0, 20), sun azimuth 0 (towards +y) at 45
        degrees, ground z = 0: a ray from (x, y, 0) climbs z = t * .7071 while y grows by the same amount, so it meets
        the box when x is in [-5, 6.5] and y in [-H-10, -H+10] = [-30, -10]. Lexel centres are -1024 + 4 * (index + .5):
        columns 255, 256, 257 are x = -2, 2, 6 (inside), 254 and 258 are x = -6, 10 (outside)."""
        box = {"kind": "TSStatic", "file": "x", "position": [0.0, 0.0, 20.0], "rotation": [0, 0, 1, 0], "scale": [1, 1, 1],
               "box": [-5.0, -5.0, -5.0, 6.5, 5.0, 5.0]}
        got = covered_rows_cols(box)
        for row in (249, 250, 251, 252):  # y = -26 .. -14
            for col in (255, 256, 257):  # x = -2, 2, 6
                self.assertIn((row, col), got, (row, col))
        for cell in ((247, 255), (254, 255), (250, 254), (250, 258), (300, 256)):  # y -34, -6; x -6, 10; far
            self.assertNotIn(cell, got, cell)

    def test_scale_stretches_the_box(self):
        """Protects: object scale applied to the object-space bounds (SceneObject +0x13c).
        Truth: hand derivation. The same box scaled by 2 in x spans x in [-10, 10]; lexel centres are -6 (col 254, inside),
        -14 (col 252) and -18 (col 251), both outside."""
        box = {"kind": "TSStatic", "file": "x", "position": [0.0, 0.0, 20.0], "rotation": [0, 0, 1, 0], "scale": [2, 1, 1],
               "box": [-5.0, -5.0, -5.0, 5.0, 5.0, 5.0]}
        got = covered_rows_cols(box)
        self.assertIn((250, 254), got)
        self.assertNotIn((250, 252), got)
        self.assertNotIn((250, 251), got)


class TestRotation(unittest.TestCase):
    def test_rotating_a_long_box_swaps_its_extent(self):
        """Protects: the object rotation of the footprint check (SceneObject transform at +0xbc); either sense of the
        angle gives the same extent for 90 degrees.
        Truth: hand derivation. Box [-20, 20] x [-3, 3] x [-5, 5] at (0, 0, 20), sun azimuth 0 at 45 degrees. Unrotated, x
        spans [-20, 20] and the shadow rows y in [-H-8, -H+8] = [-28, -12] for the ray rule y + z in [-3, 3], z in
        [15, 25]. Turned 90 degrees about z, x spans [-3, 3] and y in [-45, 5]. Lexel (row 250, col 260) is x = 18, y = -22;
        lexel (row 245, col 256) is x = 2, y = -42."""
        flat = {"kind": "TSStatic", "file": "x", "position": [0.0, 0.0, 20.0], "rotation": [0, 0, 1, 0], "scale": [1, 1, 1],
                "box": [-20.0, -3.0, -5.0, 20.0, 3.0, 5.0]}
        turned = dict(flat, rotation=[0, 0, 1, 90])
        self.assertIn((250, 260), covered_rows_cols(flat))
        self.assertNotIn((245, 256), covered_rows_cols(flat))
        self.assertNotIn((250, 260), covered_rows_cols(turned))
        self.assertIn((245, 256), covered_rows_cols(turned))


class TestCasterList(unittest.TestCase):
    def test_unresolved_objects_are_listed_not_guessed(self):
        """Protects: an object whose shape file cannot be resolved is counted as unresolved with its reason.
        Truth: the synthetic mission below names a missing file."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "m.mis").write_text('new TSStatic() {\n position = "1 2 3";\n shapeName = "~/nope.dts";\n};\n')
            result = subprocess.run([sys.executable, str(DUMP), str(tmp / "m.mis"), str(tmp), str(tmp / "o.json")],
                                    capture_output=True, text=True, env=None)
            self.assertEqual(result.returncode, 0, result.stderr[-200:])
            data = json.loads((tmp / "o.json").read_text())
        self.assertEqual(data["casters"], [])
        self.assertEqual([u["kind"] for u in data["unresolved"]], ["TSStatic"])

    def test_interactive_objects_never_cast(self):
        """Protects: InteractiveObject (and its ClientEdit form) is left out of the casters, counted under "excluded", and
        not asked for a shape: sgIsCorrectStaticObjectType (Windows 0x652550) accepts only TSStatic and StaticShape by RTTI.
        Truth: the class hierarchy descriptor of InteractiveObject in the 2015 executable (sha256 0cc6d997...): bases
        ShapeBase, GameBase, SceneObject, NetObject, SimObject, ConsoleObject; TSStatic and StaticShape are not among them.
        The synthetic mission has one of each form and a datablock file whose shape exists nowhere."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "server/datablocks").mkdir(parents=True)
            (tmp / "server/datablocks/interactiveObjects.builder.cs").write_text(
                'datablock InteractiveObjectData(DB_0) {\n shapeFile = "~/missing.dts";\n};\n')
            (tmp / "m.mis").write_text('new InteractiveObject() {\n position = "4 5 6";\n dataBlock = "DB_0";\n};\n'
                                       'new ClientEditInteractiveObject() {\n position = "7 8 9";\n dataBlock = "DB_0";\n};\n')
            result = subprocess.run([sys.executable, str(DUMP), str(tmp / "m.mis"), str(tmp), str(tmp / "o.json")],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr[-200:])
            data = json.loads((tmp / "o.json").read_text())
        self.assertEqual(data["casters"], [])
        self.assertEqual(data["unresolved"], [])
        self.assertEqual(data["excluded"], {"InteractiveObject": 1, "ClientEditInteractiveObject": 1})


class TestExportTools(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "tools/lighting"))

    def test_mission_rotation_matrix_follows_quatf_setmatrix(self):
        """Protects: the rotation the exporters build from a mission's "rotation" (ConsoleType MatrixRotation setData 0x5ab090,
        QuatF from AngAxisF 0x5b01f0, QuatF::setMatrix 0x5b0460).
        Truth: the x87 code of 0x5ad460 (m_quatF_set_matF), traced by hand: m[0][1] = xy + wz, m[1][0] = xy - wz,
        m[2][0] = xz + wy, m[0][2] = xz - wy, m[2][1] = yz - wx, m[1][2] = yz + wx, with products of the doubled axis terms.
        For 90 degrees about +z, w = z = sin 45 = cos 45, so wz doubled is 1: row 0 is (0, 1, 0), row 1 is (-1, 0, 0), i.e. a point on
        +x lands on -y, the opposite sense to the textbook rotation."""
        import export_caster_matrices as e
        rows = e.mission_rotation_rows([0, 0, 1, 90])
        for got, want in zip(rows, [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]):
            for g, w in zip(got, want):
                self.assertAlmostEqual(g, w, places=5)
        # About +x by 90: x = w = .7071: m[1][2] = yz + wx = 1 (doubled), m[2][1] = yz - wx = -1.
        rows = e.mission_rotation_rows([1, 0, 0, 90])
        self.assertAlmostEqual(rows[1][2], 1.0, places=5)
        self.assertAlmostEqual(rows[2][1], -1.0, places=5)

    def test_no_shade_lightmap_statics_do_not_cast(self):
        """Protects: a TSStatic with noShadeLightmap is not exported as a caster.
        Truth: TerrainProxy::light (Windows 0x65b550) skips an object whose byte at +0x62 is set, and TSStatic::initPersistFields
        (0x4bfd70) binds +0x62 to noShadeLightmap (receiveSunLight 0x5e, receiveLMLighting 0x5d, useAdaptiveSelfIllumination 0x5f,
        useCustomAmbientLighting 0x60, customAmbientSelfIllumination 0x61, noShadeLightmap 0x62)."""
        import export_caster_matrices as e
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.json"
            base = {"file": "x", "position": [0, 0, 0], "rotation": [0, 0, 1, 0], "scale": [1, 1, 1], "box": [0] * 6}
            path.write_text(json.dumps({"casters": [dict(base, kind="TSStatic", noShadeLightmap=False),
                                                    dict(base, kind="TSStatic", noShadeLightmap=True),
                                                    dict(base, kind="InteriorInstance", noShadeLightmap=None)]}))
            self.assertEqual(len(e.static_casters(path)), 1)

    def test_strip_triangles_alternate_like_tsmesh_buildpolylist(self):
        """Protects: the strip walk of the collision mesh export (TSMesh::buildPolyList 0x61e970: the slot that receives the previous
        index alternates, a triple with a repeated index is skipped).
        Truth: the decompile of 0x61e970, worked by hand: indices 0 1 2 3 4 give (0,1,2) (2,1,3) (2,3,4); 0 1 1 2 gives nothing."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        import export_shadow_scene as s
        self.assertEqual(list(s.strip_triangles([0, 1, 2, 3, 4])), [(0, 1, 2), (2, 1, 3), (2, 3, 4)])
        self.assertEqual(list(s.strip_triangles([0, 1, 1, 2])), [])

    def test_interior_surfaces_follow_the_zone_runs_once_and_need_the_outside_flag(self):
        """Protects: which interior surfaces are exported and in what order (SceneLighting::TerrainProxy::light via 0x657380: each
        zone's run of the zone surface list in zone order, a surface once, only those with flag 0x10 of the surface flags).
        Truth: the decompile of 0x657380 worked by hand on a synthetic interior: zones (start 0, count 3) and (start 2, count 3) over the
        list [4, 1, 2, 2, 0] visit 4, 1, 2, then 2 again (skipped), 2 again, 0; surface 1 lacks flag 0x10, so 4, 2, 0 are exported."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        import types
        import export_shadow_scene as s
        surfaces = [types.SimpleNamespace(flags=0x10, winding_start=0, winding_count=3, plane_index=i, plane_flipped=False, fan_mask=7) for i in range(5)]
        surfaces[1].flags = 0x01
        interior = types.SimpleNamespace(
            zones=[(0, 0, 0, 3), (0, 0, 2, 3)], zone_surfaces=[4, 1, 2, 2, 0], surfaces=surfaces,
            points=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], indices=[0, 1, 2],
            plane=lambda index, flipped: ((0.0, 0.0, float(index + 1)), 0.5))
        lines = s.interior_surfaces(interior)
        self.assertEqual([float(line.split()[-2]) for line in lines], [5.0, 3.0, 1.0])  # plane normal z = plane_index + 1
        self.assertTrue(all(line.startswith("3 ") for line in lines))


class TestLightMask(unittest.TestCase):
    def test_mask_follows_radius_static_flag_and_spot_flag(self):
        """Protects: tools/lighting/dump_light_mask.py: which lights count as static point lights and which lexels they reach.
        Truth: geometry worked by hand on flat terrain at height 0 with 8 m squares and the block corner at -1024: lexel column c has its
        centre at x = -1024 + 4c + 2. A static light of radius 5 at (2, 2, 3) sits over lexel (256, 256); that centre is 3 away, its four
        neighbours at 4 m have distance sqrt(16 + 9) = 5 exactly (inside: the limit is inclusive), the diagonals sqrt(32 + 9) = 6.4 do not,
        nothing further does: 5 lexels.
        A StaticLight = 0 light and a StaticLight = 1 spot light at the same height reach 5 lexels each, in bit 1."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "m.mis").write_text(
                'new ClientEditLightObject() {\n position = "2 2 3";\n dataBlock = "A";\n};\n'
                'new sgLightObject() {\n position = "402 2 3";\n dataBlock = "B";\n};\n'
                'new ClientEditLightObject() {\n position = "-398 2 3";\n dataBlock = "C";\n};\n'
                'new ClientEditLightObject() {\n position = "2 402 2";\n dataBlock = "MISSING";\n};\n')
            (tmp / "d.cs").write_text(
                'datablock sgLightObjectData(A) {\n Radius = "5";\n StaticLight = "1";\n SpotLight = "0";\n};\n'
                'datablock sgLightObjectData(B) {\n Radius = "5";\n StaticLight = "0";\n SpotLight = "0";\n};\n'
                'datablock sgLightObjectData(C) {\n Radius = "5";\n StaticLight = "1";\n SpotLight = "1";\n};\n')
            (tmp / "t.ter").write_bytes(b"\0" + bytes(131072) + bytes(8))
            subprocess.run([sys.executable, str(ROOT / "tools/lighting/dump_light_mask.py"), str(tmp / "m.mis"), str(tmp / "d.cs"), str(tmp / "t.ter"), "8", str(tmp / "o.bin")],
                           check=True, capture_output=True)
            mask = (tmp / "o.bin").read_bytes()
        cells = lambda bit: {(i // 512, i % 512) for i, v in enumerate(mask) if v & bit}
        centre = lambda row, col: {(row, col), (row, col - 1), (row, col + 1), (row - 1, col), (row + 1, col)}
        self.assertEqual(cells(1), centre(256, 256))
        self.assertEqual(cells(2), centre(256, 356) | centre(256, 156))


class TestLightExport(unittest.TestCase):
    def test_only_enabled_static_point_lights_are_exported(self):
        """Protects: which lights export_shadow_scene.py hands to the terrain pass (sgLightObject::registerLights, Windows 0x64f4d0).
        Truth: the decompile worked by hand: the object must be enabled (+0x385), its datablock LightOn (+0x58); the relight pass registers
        StaticLight lights (+0x13c) and the type is point (4) when SpotLight (+0x13d) is clear. A synthetic mission has one light of each kind."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        sys.path.insert(0, str(ROOT / "tools/lighting"))
        import types
        import export_shadow_scene as s
        block = lambda name, **kw: 'datablock sgLightObjectData(%s) {\n' % name + "".join(' %s = "%s";\n' % kv for kv in {**dict(
            LightOn="1", StaticLight="1", SpotLight="0", Radius="10", Brightness="1.5", Colour="0.25 0.5 1 1", LocalAmbientAmount="0.2",
            UseNormals="1", DoubleSidedAmbient="0", castsShadows="1", DiffuseRestrictZone="1", AmbientRestrictZone="0"), **kw}.items()) + '};\n'
        light = lambda block_name, enable="1": 'new ClientEditLightObject() {\n position = "1 2 3";\n dataBlock = "%s";\n Enable = "%s";\n};\n' % (block_name, enable)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "d.cs").write_text(block("OK") + block("OFF", LightOn="0") + block("DYN", StaticLight="0") + block("SPOT", SpotLight="1"))
            (tmp / "m.mis").write_text(light("OK") + light("OK", enable="0") + light("OFF") + light("DYN") + light("SPOT") + light("MISSING"))
            lines = s.static_point_lights(tmp / "m.mis", tmp / "d.cs")
        self.assertEqual(lines, ["LIGHT 1 2 3 0.25 0.5 1 1 1.5 10 0.2 1 0 1 1 0 0 -1"])  # ends: DiffuseRestrictZone 1, AmbientRestrictZone 0, in no interior zone
        placed = [([[1, 0, 0], [0, 1, 0], [0, 0, 1]], (0, 0, 0), (1, 1, 1),
                   types.SimpleNamespace(version=0, bsp_nodes=[(0, 0x8000 | 2, 0x8000 | 2)], zones=[(0, 0, 0, 0)], plane=lambda i, f: ((0.0, 0.0, 1.0), 0.0)))]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "d.cs").write_text(block("OK"))
            (tmp / "m.mis").write_text(light("OK"))
            inside = s.static_point_lights(tmp / "m.mis", tmp / "d.cs", placed)
        self.assertEqual(inside, ["LIGHT 1 2 3 0.25 0.5 1 1 1.5 10 0.2 1 0 1 1 0 1 -1"])


class TestInteriorZones(unittest.TestCase):
    def setUp(self):
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        sys.path.insert(0, str(ROOT / "tools/lighting"))
        import types
        import export_shadow_scene as s
        self.s, self.types = s, types

    def interior(self, version, nodes, zones=1, d=0.0):
        flip = lambda normal, d, flipped: ((-normal[0], -normal[1], -normal[2]), -d) if flipped else (normal, d)
        return self.types.SimpleNamespace(version=version, bsp_nodes=nodes, zones=[(0, 0, 0, 0)] * zones,
                                          plane=lambda index, flipped: flip((0.0, 0.0, 1.0), d, flipped))

    def test_zone_of_a_point_follows_the_bsp_walk_of_getzoneforpoint(self):
        """Protects: Interior::getZoneForPoint (Windows 0x582320) as the exporter ports it: the back child only for a negative plane
        distance, the leaf and solid bits of the child (0x8000 / 0x4000 below version 14, 0x80000 / 0x40000 from 14), the zone in the low
        bits, 0xfff meaning none, and the 0x8000 flip bit of the stored plane index.
        Truth: the decompile of 0x582320 worked by hand on one node with the plane z = 0 (normal +z): z = 1 and z = 0 take the front child,
        z = -1 the back child."""
        s = self.s
        leaf, solid = 0x8000, 0x4000
        old = self.interior(0, [(0, leaf | 2, leaf | solid)])
        self.assertEqual(s.interior_zone_for_point(old, (0, 0, 1)), 2)
        self.assertEqual(s.interior_zone_for_point(old, (0, 0, 0)), 2)
        self.assertEqual(s.interior_zone_for_point(old, (0, 0, -1)), -1)
        flipped = self.interior(0, [(0x8000, leaf | 2, leaf | 3)])  # the flip bit negates the plane: z = 1 is now behind it
        self.assertEqual(s.interior_zone_for_point(flipped, (0, 0, 1)), 3)
        wide = self.interior(14, [(0, 0x80000 | 5, 0x80000 | 0xFFF)])
        self.assertEqual(s.interior_zone_for_point(wide, (0, 0, 1)), 5)
        self.assertEqual(s.interior_zone_for_point(wide, (0, 0, -1)), -1)
        deep = self.interior(0, [(0, 1, leaf | solid), (0, leaf | 7, leaf | 8)])  # front child is node 1, which splits again
        self.assertEqual(s.interior_zone_for_point(deep, (0, 0, 1)), 7)
        self.assertEqual(s.interior_zone_for_point(self.interior(0, []), (0, 0, 1)), -1)

    def test_point_zone_uses_the_instance_transform_and_ignores_zone_zero(self):
        """Protects: InteriorInstance::getPointZone (Windows 0x58ef80): the world point goes through the inverse transform and the scale,
        and only a zone other than 0 or -1 counts as inside.
        Truth: by hand: an instance at (10, 0, 0) scaled by 2 turns the world point (10, 0, 6) into the local point (0, 0, 3)."""
        s = self.s
        rows = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        leaf = 0x8000
        inside = self.interior(0, [(0, leaf | 2, leaf | 0)])
        self.assertTrue(s.point_in_interior_zone(rows, (10, 0, 0), (2, 2, 2), inside, (10, 0, 6)))
        self.assertFalse(s.point_in_interior_zone(rows, (10, 0, 0), (2, 2, 2), inside, (10, 0, -6)))  # zone 0
        self.assertTrue(s.point_in_interior_zone(rows, (10, 0, 6), (2, 2, 2), inside, (10, 0, 6.5)))  # local z = 0.25: front, zone 2
        self.assertFalse(s.point_in_interior_zone(rows, (10, 0, 0), (2, 2, 2), self.interior(0, [(0, leaf | 2, leaf | 0)], zones=0), (10, 0, 6)))
        # The scale matters: with the plane z = 4 the world point (10, 0, 6) is local z = 3 (behind, zone 0) when divided by 2, local z = 6 (in front) if not.
        cut = self.interior(0, [(0, leaf | 2, leaf | 0)], d=-4.0)
        self.assertFalse(s.point_in_interior_zone(rows, (10, 0, 0), (2, 2, 2), cut, (10, 0, 6)))
        self.assertTrue(s.point_in_interior_zone(rows, (10, 0, 0), (1, 1, 1), cut, (10, 0, 6)))


class TestOtherZone(unittest.TestCase):
    def test_scan_zones_and_the_other_zone_of_a_light(self):
        """Protects: Interior::scanZones (Windows 0x588c60 / 0x588b40) as the exporter ports it and the zone list of SceneGraph::rezoneObject
        (0x5d3290) read by sgLightObject::registerLights (0x64f4d0).
        Truth: by hand on one BSP node with the plane z = 0 (+z normal), front leaf zone 2, back leaf zone 0, an axis-aligned box of half extent 0.5:
        centre z = 2 is wholly in front (zone 2 only, no outside); centre z = 0.25 straddles (zones {2} and the outside); centre z = -2 is wholly
        behind (outside only). The loop stops at the first interior that does not reach the outside, so a light box in front of the plane has
        the interior's zone as its only zone (other zone none), and a box straddling it also gets the root zone 0 (other zone 0)."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        sys.path.insert(0, str(ROOT / "tools/lighting"))
        import types
        import export_shadow_scene as s
        leaf = 0x8000
        interior = types.SimpleNamespace(version=0, bsp_nodes=[(0, leaf | 2, leaf | 0)], zones=[(0, 0, 0, 0)] * 3,
                                         plane=lambda index, flipped: ((0.0, 0.0, 1.0), 0.0))
        axes = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        self.assertEqual(s.scan_zones(interior, [0, 0, 2], axes, 0.5), (False, [2]))
        self.assertEqual(s.scan_zones(interior, [0, 0, 0.25], axes, 0.5), (True, [2]))
        self.assertEqual(s.scan_zones(interior, [0, 0, -2], axes, 0.5), (True, []))
        rows = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        placed = [(rows, (0, 0, 0), (1, 1, 1), interior)]
        self.assertEqual(s.light_zones((0, 0, 2), placed), ((0, 2), -1))
        self.assertEqual(s.light_zones((0, 0, 0.25), placed), ((0, 2), 0))
        self.assertEqual(s.light_zones((0, 0, -2), placed), (0, -1))
        # Boundaries of 0x4c7e50: dist == radius is not "in front" (straddles), dist == -radius is "behind". Centre z = 0.5 touches the plane from
        # the front side: both leaves (zones {2} and the outside); centre z = -0.5 touches from behind: the back leaf only.
        self.assertEqual(s.scan_zones(interior, [0, 0, 0.5], axes, 0.5), (True, [2]))
        self.assertEqual(s.scan_zones(interior, [0, 0, -0.5], axes, 0.5), (True, []))
        # The flip bit of the stored plane index negates the answer: with the same plane z = 0 and a flipped index, the box at z = 2 (in front) goes to the back child.
        flipped = types.SimpleNamespace(version=0, bsp_nodes=[(0x8000, leaf | 2, leaf | 3)], zones=[(0, 0, 0, 0)] * 4, plane=lambda index, flipped: ((0.0, 0.0, 1.0), 0.0))
        self.assertEqual(s.scan_zones(flipped, [0, 0, 2], axes, 0.5), (False, [3]))
        # A box only in a solid leaf finds no zone at all: that counts as reaching the outside. Two overlapping interiors both straddling the box:
        # the list is walked from the last interior to the first, then the root; registerLights reads it reversed, so the root zone 0 comes first.
        solid = types.SimpleNamespace(version=0, bsp_nodes=[(0, leaf | 2, leaf | 0x4000)], zones=[(0, 0, 0, 0)] * 3, plane=lambda index, flipped: ((0.0, 0.0, 1.0), 0.0))
        self.assertEqual(s.scan_zones(solid, [0, 0, -2], axes, 0.5), (True, []))
        both = [(rows, (0, 0, 0), (1, 1, 1), interior), (rows, (0, 0, 0), (1, 1, 1), interior)]
        self.assertEqual(s.light_zones((0, 0, 0.25), both), ((0, 2), 0))
        # A tilted box: an axis turned 45 degrees about y reaches further along z (radius 0.5 * (|n.a_x| + |n.a_z|) = 0.707): centre z = 0.6 straddles.
        tilted = [[0.70710678, 0, 0.70710678], [0, 1, 0], [-0.70710678, 0, 0.70710678]]
        self.assertEqual(s.scan_zones(interior, [0, 0, 0.6], tilted, 0.5), (True, [2]))
        self.assertEqual(s.scan_zones(interior, [0, 0, 0.6], axes, 0.5), (False, [2]))


class TestLosMeshes(unittest.TestCase):
    def test_los_detail_selection(self):
        """Protects: which details TSStatic::onAdd (Windows 0x4c18d0) puts in its line-of-sight list: for each "collision-" detail at index k the
        detail "LOS-<k + 9>" when present, otherwise the collision detail; then any other "los-" detail.
        Truth: the decompile worked by hand on a synthetic shape: details [collision-1, other, collision-2, LOS-11, los-extra]: collision-1 (k = 0)
        has no LOS-9 and stays; collision-2 (k = 2) finds LOS-11 (index 3); los-extra (index 4) is appended."""
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        sys.path.insert(0, str(ROOT / "tools/lighting"))
        import types
        import export_shadow_scene as s
        names = ["Collision-1", "detail2", "Collision-2", "LOS-11", "los-extra"]
        mesh = lambda x: types.SimpleNamespace(verts=[(x, 0, 0), (x, 1, 0), (x, 0, 1)], verts_per_frame=3, primitives=[types.SimpleNamespace(start=0, num_elements=3, mat_index=0)], indices=[0, 1, 2])
        shape = types.SimpleNamespace(
            details=[types.SimpleNamespace(name_index=i, sub_shape_num=0, object_detail_num=i) for i in range(5)],
            name=lambda i: names[i], nodes=[types.SimpleNamespace(parent_index=-1)],
            default_rotations=[types.SimpleNamespace(to_floats=lambda: (0, 0, 0, 1))], default_translations=[(0, 0, 0)],
            sub_shape_first_object=[0], sub_shape_num_objects=[1],
            objects=[types.SimpleNamespace(num_meshes=5, start_mesh_index=0, node_index=0)],
            meshes=[mesh(10 * i) for i in range(5)])
        got = [tri[0][0] if False else tri[0] for tri in (m[0] for m in s.los_meshes(shape))]
        self.assertEqual(got, [0, 30, 40])  # x of the first vertex: details 0, 3, 4


REPLICATOR_FIELDS_TEXT = """new ClientEditShapeReplicator() {
 position = "10 20 30";
 rotation = "0 0 1 90";
 shapeFile = "~/nope.dts";
 Seed = "5";
 ShapeCount = "7";
%s};
"""


class TestReplicators(unittest.TestCase):
    def setUp(self):
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])

    def test_replicator_missing_a_field_is_unresolved_and_names_it(self):
        """Protects: a replicator is exported only with every field CreateShapes (Windows 0x4d1c60) reads; one without a field is listed as
        unresolved with the first missing names, never filled with a default.
        Truth: the field table of fxShapeReplicator::initPersistFields (0x4d0d60): ShapeRetries is read at +0x298 and a mission that omits it would
        leave the object's constructor default (0x4d0c10 sets 10 for the radius, 100 for others), which this tool must not assume."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "m.mis").write_text(REPLICATOR_FIELDS_TEXT % "")
            result = subprocess.run([sys.executable, str(DUMP), str(tmp / "m.mis"), str(tmp), str(tmp / "o.json")], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr[-200:])
            data = json.loads((tmp / "o.json").read_text())
        self.assertEqual(data["replicators"], [])
        self.assertEqual(len(data["unresolved"]), 1)
        self.assertIn("ShapeRetries", data["unresolved"][0]["reason"])
        self.assertIn("replicator", data["unresolved"][0]["reason"])

    def test_replicator_line_order(self):
        """Protects: the REPL line that terrain_object_shadow_compare reads: shape id, 33 settings in the order of replicator_line, 12 matrix numbers, 6 bounds.
        Truth: hand layout. A replicator at (10, 20, 30) turned 90 degrees about z: the original's matrix (QuatF::setMatrix, a +z turn of t appears as -t)
        has m[1][0] = xy - wz = -sin(45 deg) * cos(45 deg) * 2 = -1 and m[0][1] = +1 (see export_caster_matrices), translation in the fourth column."""
        sys.path.insert(0, str(ROOT / "tools/lighting"))
        import export_shadow_scene
        fields = {"HideReplications": "0", "Seed": "5", "ShapeCount": "7", "ShapeRetries": "3", "InnerRadiusX": "1", "InnerRadiusY": "2", "OuterRadiusX": "30",
                  "OuterRadiusY": "40", "AllowOnTerrain": "1", "AllowOnInteriors": "0", "AllowOnStatics": "1", "AllowOnWater": "0", "AllowWaterSurface": "1",
                  "AlignToTerrain": "0", "Interactions": "1", "AllowedTerrainSlope": "45", "TerrainAlignment": "1 1 1", "FixShapeAspect": "1",
                  "ShapeScaleMin": "1 1 1", "ShapeScaleMax": "2 2 2", "ShapeRotateMin": "0 0 0", "ShapeRotateMax": "0 0 180", "OffsetZ": "-4"}
        line = export_shadow_scene.replicator_line(9, {"position": [10.0, 20.0, 30.0], "rotation": [0, 0, 1, 90], "file": "x", "box": [-1, -2, -3, 1, 2, 3], "fields": fields})
        words = line.split()
        self.assertEqual(words[:2], ["REPL", "9"])
        values = [float(w) for w in words[2:]]
        self.assertEqual(len(values), 33 + 12 + 6)
        self.assertEqual(values[:13], [5, 7, 3, 1, 2, 30, 40, 1, 0, 1, 0, 1, 0])  # seed, count, retries, radii, allowTerrain..alignToTerrain
        self.assertEqual(values[13], 45)  # slope
        self.assertEqual(values[30:33], [-4, 0, 1])  # offsetZ, hide, interactions
        rows = values[33:45]
        self.assertAlmostEqual(rows[1], 1.0, places=5)   # m[0][1]
        self.assertAlmostEqual(rows[4], -1.0, places=5)  # m[1][0]
        self.assertEqual([rows[3], rows[7], rows[11]], [10.0, 20.0, 30.0])
        self.assertEqual(values[45:], [-1, -2, -3, 1, 2, 3])

    def test_terrain_tile_line(self):
        """Protects: the TILE line of the scene is the mission's TerrainBlock `tile` field, and 1 when the field is absent.
        Truth: TerrainBlock's constructor stores 1 in +0x3a8 at 0x60685a and the unpacker overwrites it from the stream (0x607655); the mission texts below are written by hand in the shipped missions' layout."""
        sys.path.insert(0, str(ROOT / "tools/lighting"))
        import export_shadow_scene
        block = 'new ClientEditTerrainBlock(LocationTerrain) {\n   squareSize = "8";\n%s};\n'
        self.assertEqual(export_shadow_scene.terrain_tile_line("new SimGroup(A) {\n" + block % '   tile = "1";\n'), "TILE 1")
        self.assertEqual(export_shadow_scene.terrain_tile_line("new SimGroup(A) {\n   " + block % '   tile = "0";\n   '), "TILE 0")
        self.assertEqual(export_shadow_scene.terrain_tile_line(block % ""), "TILE 1")
        self.assertIsNone(export_shadow_scene.terrain_tile_line('new SimGroup(A) {\n   tile = "0";\n};\n'))

    def test_replicator_line_preserves_large_seeds(self):
        """Protects: Seed in replicator_line is formatted as an exact integer rather than a %.9g float.
        Truth: the digits of the seed. %.9g writes a 9-digit seed such as 686121918 exactly, so only the 10-digit 1234567891 fails when the exporter formats the seed as a float; the float32 rounding of 9-digit seeds (686121918 to 686121920) is in the C++ reader, covered by replicator_seed_test.cpp."""
        sys.path.insert(0, str(ROOT / "tools/lighting"))
        import export_shadow_scene
        base = {"HideReplications": "0", "ShapeCount": "1", "ShapeRetries": "1", "InnerRadiusX": "0", "InnerRadiusY": "0", "OuterRadiusX": "10",
                "OuterRadiusY": "10", "AllowOnTerrain": "1", "AllowOnInteriors": "0", "AllowOnStatics": "0", "AllowOnWater": "0", "AllowWaterSurface": "0",
                "AlignToTerrain": "0", "Interactions": "0", "AllowedTerrainSlope": "45", "TerrainAlignment": "1 1 1", "FixShapeAspect": "1",
                "ShapeScaleMin": "1 1 1", "ShapeScaleMax": "1 1 1", "ShapeRotateMin": "0 0 0", "ShapeRotateMax": "0 0 0", "OffsetZ": "0"}
        for seed in ("686121918", "1234567891"):
            fields = dict(base, Seed=seed)
            line = export_shadow_scene.replicator_line(1, {"position": [0.0, 0.0, 0.0], "rotation": [0, 0, 1, 0], "file": "x", "box": [0] * 6, "fields": fields})
            self.assertEqual(line.split()[2], seed)

    def test_water_blocks_are_listed_and_a_rotated_one_is_unresolved(self):
        """Protects: the WATER data of the compare: position, scale, ShoreDepth and tile of each WaterBlock (the box WaterBlock::castRay 0x612110 crosses, object space the unit box,
        and the inputs of fluid::SetInfo 0x5f9a40), and no guess for a rotated block, one without a field, or one with removeWetEdges (the flood fill 0x5f9510 is not ported).
        Truth: the mission text below: the first block is at (1, 2, 3) with scale (4, 5, 6), ShoreDepth 20, tile 1, listed as is; the second turns 30 degrees about z, and 0x612110 works in the
        block's object space with the scale only, so a rotation is unsupported; the third sets removeWetEdges 1; the fourth has no ShoreDepth."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "m.mis").write_text('new ClientEditWaterBlock() {\n position = "1 2 3";\n rotation = "1 0 0 0";\n scale = "4 5 6";\n ShoreDepth = "20";\n tile = "1";\n removeWetEdges = "0";\n};\n'
                                       'new WaterBlock() {\n position = "0 0 0";\n rotation = "0 0 1 30";\n scale = "1 1 1";\n ShoreDepth = "20";\n tile = "1";\n removeWetEdges = "0";\n};\n'
                                       'new WaterBlock() {\n position = "0 0 0";\n rotation = "1 0 0 0";\n scale = "1 1 1";\n ShoreDepth = "20";\n tile = "1";\n removeWetEdges = "1";\n};\n'
                                       'new WaterBlock() {\n position = "0 0 0";\n rotation = "1 0 0 0";\n scale = "1 1 1";\n tile = "1";\n removeWetEdges = "0";\n};\n')
            result = subprocess.run([sys.executable, str(DUMP), str(tmp / "m.mis"), str(tmp), str(tmp / "o.json")], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr[-200:])
            data = json.loads((tmp / "o.json").read_text())
        self.assertEqual(data["water"], [{"kind": "ClientEditWaterBlock", "position": [1.0, 2.0, 3.0], "scale": [4.0, 5.0, 6.0], "shoreDepth": 20.0, "tile": True}])
        reasons = [u["reason"] for u in data["unresolved"]]
        self.assertEqual(len(reasons), 3)
        self.assertIn("rotation", reasons[0])
        self.assertIn("removeWetEdges", reasons[1])
        self.assertIn("ShoreDepth", reasons[2])

    def test_interior_bsp_lines(self):
        """Protects: the IBSP block that Interior::castRay_r's port reads: version, node and plane counts, a node as (plane word with the 0x8000 flip bit, front, back), a plane as
        its normal and d with the normal looked up through the plane's normal index.
        Truth: hand layout. Two normals (0, 0, 1) and (1, 0, 0); planes (normal 1, d -2.5) and (normal 0, d 4); one node with plane word 0x8001 (index 1, flipped), front 0x8000, back 0."""
        sys.path.insert(0, str(ROOT / "tools/lighting"))
        import export_shadow_scene

        class Fake:
            version = 13
            bsp_nodes = [(0x8001, 0x8000, 0)]
            normals = [(0.0, 0.0, 1.0), (1.0, 0.0, 0.0)]
            planes = [(1, -2.5), (0, 4.0)]

        self.assertEqual(export_shadow_scene.interior_bsp_lines(Fake()), ["IBSP 13 1 2", "32769 32768 0", "1 0 0 -2.5", "0 0 1 4"])


class TestLosAnimation(unittest.TestCase):
    @staticmethod
    def shape(rotates=()):
        import types
        ident = types.SimpleNamespace(to_floats=lambda: (0.0, 0.0, 0.0, -1.0))
        ints = lambda *i: types.SimpleNamespace(indices=lambda: list(i))
        return types.SimpleNamespace(
            nodes=[types.SimpleNamespace(parent_index=-1), types.SimpleNamespace(parent_index=0)],
            default_rotations=[ident, ident], default_translations=[(1.0, 0.0, 0.0), (0.0, 2.0, 0.0)],
            node_translations=[(1.0, 0.0, 0.0), (3.0, 1.0, 0.0), (1.0, 0.0, 0.0)],
            name=lambda index: "root",
            sequences=[types.SimpleNamespace(name_index=0, flags=0, num_keyframes=3, duration=2.0, base_translation=0, is_cyclic=lambda: True,
                                             translation_matters=ints(0), rotation_matters=ints(*rotates), scale_matters=ints())])

    def setUp(self):
        try:
            sys.path.insert(0, str(ROOT))
            from converters.dtslib_loader import require_dtslib
            require_dtslib()
        except ImportError as error:
            self.skipTest("dtslib is not available (missing input: %s)" % str(error)[:60])
        sys.path.insert(0, str(ROOT / "tools/lighting"))

    def test_root_translation_of_a_parent_moves_the_child_mesh(self):
        """Protects: the keyframes the exporter writes for an animated line-of-sight mesh (TSShapeInstance poses the node chain, 0x616a80): the shape-space
        displacement of a mesh from its rest pose, for a node whose ancestor the "root" sequence translates.
        Truth: hand derivation. The parent rests at (1, 0, 0) and the keys put it at (1, 0, 0), (3, 1, 0), (1, 0, 0); the child rests 2 up on y under an identity
        rotation, so its mesh moves by the parent's displacement (0, 0, 0), (2, 1, 0), (0, 0, 0); the sequence is cyclic with duration 2."""
        import export_shadow_scene as s
        cyclic, duration, deltas = s.root_translation_deltas(self.shape(), 1)
        self.assertTrue(cyclic)
        self.assertEqual(duration, 2.0)
        self.assertEqual([tuple(round(c, 6) for c in d) for d in deltas], [(0.0, 0.0, 0.0), (2.0, 1.0, 0.0), (0.0, 0.0, 0.0)])

    def test_a_rotated_line_of_sight_node_stops_the_export(self):
        """Protects: that the exporter never writes a translation-only pose for a mesh whose "root" sequence rotates it or an ancestor.
        Truth: the packet's scope: only translation is posed. Rotating node 0 (the ancestor of node 1) must raise UnsupportedLosAnimation."""
        import export_shadow_scene as s
        with self.assertRaises(s.UnsupportedLosAnimation):
            s.root_translation_deltas(self.shape(rotates=(0,)), 1)

    def test_a_node_the_sequence_does_not_move_has_no_animation(self):
        """Protects: that static meshes get no LANIM line. Truth: hand derivation; the sequence only translates node 0, so a shape asked about a node
        outside its chain (a second root node) gets None."""
        import export_shadow_scene as s
        shape = self.shape()
        shape.nodes.append(shape.nodes[0].__class__(parent_index=-1))
        shape.default_rotations.append(shape.default_rotations[0])
        shape.default_translations.append((0.0, 0.0, 0.0))
        self.assertIsNone(s.root_translation_deltas(shape, 2))


if __name__ == "__main__":
    unittest.main()
