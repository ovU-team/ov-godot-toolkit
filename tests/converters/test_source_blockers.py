"""Converted blocker boxes against the original object box and the shared static transform."""
import itertools
import json
import math
import os
from pathlib import Path
import tempfile
import unittest

from converters.packages.source_blockers import convert_blocker, emit_blockers
from converters.terrain.terrain_materials import _canonical_transform, parse_world_records
from tests.converters.env_compat import env_value  # noqa: E402


def record(dim='0.5 0.5 1', pos='2 3 4', rot='0 0 1 90', scale='2 3 4', cls='ClientEditPlayerBlocker'):
    fields = dict(dimensions=dim, position=pos, rotation=rot, scale=scale)
    return {'object_id':'a'*20,'class':cls,'source_file':'fixture.mis','source_hash':'b'*64,
            'source_span':{'start_line':1,'end_line':1,'start_offset':0,'end_offset':1,'sha256':'c'*64},
            'assignments':[{'property':k,'raw_value':json.dumps(v),'line':1} for k,v in fields.items()]}


def original_vertices(row):
    """Box corners placed with the shared static-object transform.

    The original object box is (-dx,-dy,0)..(dx,dy,dz) (VehicleBlocker::onAdd
    0x5104d0). Placement goes through the same _canonical_transform the
    converted statics use (its Torque matrix convention is cited there), so a
    blocker cannot drift from the statics it sits beside.
    """
    source = row['source_transform']; d = row['source_dimensions']
    props = {'position': source['position'], 'rotation': source['rotation_axis_angle_degrees'],
             'scale': source['scale']}
    transform, _, diagnostics = _canonical_transform(props)
    assert not diagnostics, diagnostics
    ax, ay, az, angle = transform['rotation']; c = math.cos(angle); s = math.sin(angle)
    out = []
    for x, y, z in itertools.product((-d[0], d[0]), (-d[1], d[1]), (0, d[2])):
        v = [a * b for a, b in zip((x, z, -y), transform['scale'])]
        dot = ax * v[0] + ay * v[1] + az * v[2]
        cross = [ay * v[2] - az * v[1], az * v[0] - ax * v[2], ax * v[1] - ay * v[0]]
        axis = (ax, ay, az)
        out.append([v[i] * c + cross[i] * s + axis[i] * dot * (1 - c) + transform['position'][i] for i in range(3)])
    return out


class SourceBlockerTests(unittest.TestCase):
    def test_original_feet_box_and_masks(self):
        r=convert_blocker(record(rot='1 0 0 0'))
        self.assertEqual(r['shape'], {'type':'BoxShape3D','size':[2,4,3],'center':[0,2,0]})
        self.assertEqual(r['source_type_mask'],0x04010000)
        self.assertEqual(convert_blocker(record(cls='ClientEditVehicleBlocker'))['source_type_mask'],0x10000)

    def test_arbitrary_rotations_signed_scale_match_original_equations(self):
        for rotation in ['0 0 1 90','0 0 1 178.76266','1 2 3 67','1 0 0 0']:
            for scale in ['2 3 4','-2 3 -4','.01 365.32727 1']:
                with self.subTest(rotation=rotation,scale=scale):
                    row=convert_blocker(record(rot=rotation,scale=scale))
                    for a,b in zip(original_vertices(row),row['world_vertices']):
                        for x,y in zip(a,b):self.assertAlmostEqual(x,y,places=9)

    def test_invalid_fields_emit_no_collider(self):
        for kwargs in [dict(dim='0 .5 1'),dict(scale='1 0 1'),dict(pos='nan 0 0'),dict(rot='0 0 0 90')]:
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as temp:
                d=emit_blockers([record(**kwargs)],Path(temp),'test')
                self.assertEqual(d['converted_count'],0)
                self.assertEqual(d['diagnostics'][0]['code'],'GEO-blocker-invalid')

    @unittest.skipUnless(env_value("OVU_TERRAIN_FIXTURES"), 'set OVU_TERRAIN_FIXTURES')
    def test_all_hub_blocker_geometry_resources_and_counts(self):
        root=Path(env_value("OVU_TERRAIN_FIXTURES"));records=parse_world_records(root/'server/data/Hub2012.builder.mis')['records']
        with tempfile.TemporaryDirectory() as temp:
            d=emit_blockers(records,Path(temp),'Hub2012')
            self.assertEqual(d['source_count'],96);self.assertEqual(d['converted_count'],96)
            self.assertEqual(sum(r['kind']=='player' for r in d['records']),95)
            self.assertFalse(d['diagnostics'])
            for row in d['records']:
                for a,b in zip(original_vertices(row),row['world_vertices']):
                    for x,y in zip(a,b):self.assertAlmostEqual(x,y,places=9)
            scene=(Path(temp)/'blockers/blockers.tscn').read_text()
            self.assertEqual(scene.count('type="StaticBody3D"'),96)
            self.assertEqual(scene.count('collision_layer = 0'),96)
            self.assertNotIn('MeshInstance3D',scene)
