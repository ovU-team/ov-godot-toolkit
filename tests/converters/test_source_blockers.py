"""Original box equations compared with converted resources, including reflections."""
import itertools
import json
import math
import os
from pathlib import Path
import tempfile
import unittest

from converters.packages.source_blockers import convert_blocker, emit_blockers
from converters.terrain.sli007_terrain_materials import parse_world_records


def record(dim='0.5 0.5 1', pos='2 3 4', rot='0 0 1 90', scale='2 3 4', cls='ClientEditPlayerBlocker'):
    fields = dict(dimensions=dim, position=pos, rotation=rot, scale=scale)
    return {'object_id':'a'*20,'class':cls,'source_file':'fixture.mis','source_hash':'b'*64,
            'source_span':{'start_line':1,'end_line':1,'start_offset':0,'end_offset':1,'sha256':'c'*64},
            'assignments':[{'property':k,'raw_value':json.dumps(v),'line':1} for k,v in fields.items()]}


def original_vertices(row):
    # Independent Rodrigues evaluation in Torque space, then basis adaptation.
    source = row['source_transform'];d=row['source_dimensions'];a=source['rotation_axis_angle_degrees'];n=math.sqrt(sum(v*v for v in a[:3]));axis=[v/n for v in a[:3]] if n else [1,0,0]
    angle=-math.radians(a[3]);c=math.cos(angle);s=math.sin(angle);out=[]
    for x,y,z in itertools.product((-d[0],d[0]),(-d[1],d[1]),(0,d[2])):
        v=[x*source['scale'][0],y*source['scale'][1],z*source['scale'][2]]
        dot=sum(v[i]*axis[i] for i in range(3));cross=[axis[1]*v[2]-axis[2]*v[1],axis[2]*v[0]-axis[0]*v[2],axis[0]*v[1]-axis[1]*v[0]]
        p=[v[i]*c+cross[i]*s+axis[i]*dot*(1-c)+source['position'][i] for i in range(3)]
        out.append([p[0],p[2],-p[1]])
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

    @unittest.skipUnless(os.environ.get('SLI007_FIXTURES'), 'set SLI007_FIXTURES')
    def test_all_hub_blocker_geometry_resources_and_counts(self):
        root=Path(os.environ['SLI007_FIXTURES']);records=parse_world_records(root/'server/data/Hub2012.builder.mis')['records']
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
