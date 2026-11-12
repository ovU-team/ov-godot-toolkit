"""Protects: original per-instance RGB reconstruction and packed float32 UV2.
Truth: independently audited frozen step1 receipt (SHA in known-values fixture),
2015 instructions 0x5947d0/0x5a6260/0x655f50 and authenticated original files.
Set OV_INTERIOR_LM, OV_INTERIOR_MISSION, OV_INTERIOR_SOURCE_ROOT for original-data
checks; absence is reported as a skip and establishes no preservation claim.
"""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from converters.interiors.dif.geometry import build_mesh, lightmap_uv
from converters.interiors.dif.reader import read_dif
from converters.lighting import interior_lightmaps as im
from converters.lighting.lightmap import LightmapError, Reader, read_png

FIXTURE = json.loads((Path(__file__).parents[1] / 'fixtures/interior_lightmap_known_values.json').read_text())


class PackedUvTests(unittest.TestCase):
    """Protects: axes, float32 stores and refusal of unproven shift variants.
    Truth: direct-byte point0/surface0 example and packed-plane instruction masks.
    """
    def test_known_vertex_and_unsupported_variants(self):
        point = (52.149070739746094, 38.00687789916992, 2.5033937163243536e-06)
        self.assertEqual(lightmap_uv(point, (25356, 0.07421875, 0.875)), (0.08349777013063431, 0.875))
        for code in (6 << 13, 31, 31 << 6, 32, 32 << 6):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, 'unsupported packed'):
                lightmap_uv(point, (code, 0, 0))


@unittest.skipUnless(all(os.environ.get(k) for k in ('OV_INTERIOR_LM', 'OV_INTERIOR_MISSION', 'OV_INTERIOR_SOURCE_ROOT')),
                     'original LM/mission/source-root inputs not configured')
class OriginalInteriorTests(unittest.TestCase):
    """Protects: all winding UV2, restored original pages and duplicate bindings.
    Truth: 1244-surface/5336-winding direct-byte step1 audit, never converter output.
    """
    @classmethod
    def setUpClass(cls):
        cls.args = (Path(os.environ['OV_INTERIOR_LM']), Path(os.environ['OV_INTERIOR_MISSION']),
                    Path(os.environ['OV_INTERIOR_SOURCE_ROOT']), '~/data/live_assets/interiors/hub/hub_base.dif',
                    FIXTURE['lightmap_sha256'], FIXTURE['mission_sha256'])
        cls.document, cls.artifacts = im.prepare(*cls.args)

    def test_all_original_uvs_pages_and_distinct_bindings(self):
        document = self.document
        self.assertEqual(len(document['ordered_associations']), FIXTURE['ordered_crc_matches'])
        self.assertEqual(document['mesh_key'], FIXTURE['dif_sha256'])
        self.assertEqual(document['page_index_spans'], [tuple(FIXTURE['normal_page_span']), tuple(FIXTURE['alarm_page_span'])])
        self.assertEqual(document['base_pages'][0]['span'], tuple(FIXTURE['base_png_span']))
        self.assertEqual(document['base_pages'][0]['rgb_sha256'], FIXTURE['base_rgb_sha256'])
        actual = json.loads(json.dumps(document['geometry']['source_surfaces']))
        for expected, surface in zip(FIXTURE['surfaces'], actual, strict=True):
            self.assertEqual({k: surface[k] for k in expected}, expected)
        oracle = {(s['surface'], p): tuple(uv) for s in FIXTURE['surfaces']
                  for p, uv in zip(s['point_indices'], s['lightmap_uv'], strict=True)}
        for source, uv in zip(document['geometry']['vertex_sources'], document['geometry']['lightmap_uv'], strict=True):
            self.assertEqual(tuple(uv), oracle[tuple(source)])
        self.assertEqual(len(document['instances']), len(FIXTURE['instances']))
        page_names = []
        for expected, instance in zip(FIXTURE['instances'], document['instances'], strict=True):
            self.assertEqual(instance['chunk'], expected['chunk'])
            self.assertEqual(instance['object_id'], expected['object_id'])
            self.assertEqual(instance['source_transform'], expected['source_transform'])
            page = instance['pages'][0]
            self.assertEqual(page['rgb_sha256'], expected['rgb_sha256'])
            page_names.append(page['file'])
            cursor = Reader(self.artifacts[page['file']])
            metadata, _, _ = read_png(cursor)
            cursor.finish()
            self.assertEqual(metadata['rgb_sha256'], expected['rgb_sha256'])
        self.assertEqual(len(set(page_names)), 2)
        self.assertNotEqual(self.artifacts[page_names[0]], self.artifacts[page_names[1]])

    def test_opt_in_does_not_change_legacy_geometry(self):
        interior = read_dif(self.args[2] / self.args[3][2:]).detail_levels[0]
        legacy = build_mesh(interior)
        enhanced = build_mesh(interior, include_lightmaps=True)
        self.assertEqual(legacy.uv2, [])
        for name in ('positions', 'normals', 'uvs', 'triangles', 'orientation', 'invalid_surfaces'):
            self.assertEqual(getattr(legacy, name), getattr(enhanced, name))

    def test_required_source_identities_and_ordered_crc_fail_closed(self):
        for index in (4, 5):
            args = list(self.args)
            args[index] = '0' * 64
            with self.subTest(index=index), self.assertRaisesRegex(LightmapError, 'SHA-256 mismatch'):
                im.prepare(*args)
        real_resolve = im._resolve
        class CorruptSource:
            def read_bytes(self):
                return b'wrong original resource bytes'
        with patch.object(im, '_resolve', side_effect=lambda root, ref: CorruptSource() if ref != self.args[3] else real_resolve(root, ref)):
            with self.assertRaisesRegex(LightmapError, 'ordered interior CRC mismatch'):
                im.prepare(*self.args)

    def test_binding_validation_rejects_duplicate_or_missing_instance_pages(self):
        document = copy.deepcopy(self.document)
        document['instances'][1]['object_id'] = document['instances'][0]['object_id']
        with self.assertRaisesRegex(LightmapError, 'ambiguous'):
            im.validate(document)
        document = copy.deepcopy(self.document)
        document['instances'][0]['pages'] = []
        with self.assertRaisesRegex(LightmapError, 'incomplete'):
            im.validate(document)


if __name__ == '__main__':
    unittest.main()
