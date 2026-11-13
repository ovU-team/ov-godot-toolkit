"""Lossless semantics: literals, dependency failures, source identity and Hub counts."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from converters.packages.semantic_records import DatablockIndex, build_semantics, raw_fields, validate_schema
from converters.terrain.terrain_materials import parse_world_records
from tests.converters.env_compat import env_value  # noqa: E402


class SemanticRecordsTests(unittest.TestCase):
    def test_leading_zero_case_last_wins_and_byte_spans(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"sample.builder.mis"
            source = '// café\r\nnew SimGroup(Root) { new ClientEditGameScriptObject() { pattern0 = "0101"; Pattern0 = "0000"; Arg[0] = "001"; command = "evil();"; }; };\r\n'
            path.write_bytes(source.encode())
            doc = parse_world_records(path)
            result = build_semantics(doc, None)
            row = result['records'][1]
            self.assertEqual(row['fields']['pattern0'], '0000')
            self.assertEqual(row['fields']['arg[0]'], '001')
            self.assertEqual(row['fields']['command'], 'evil();')
            self.assertEqual(row['parent_id'], result['records'][0]['object_id'])
            for a in row['ordered_assignments']:
                self.assertEqual(path.read_bytes()[a['value_byte_start']:a['value_byte_end']].decode().strip(), a['raw_value'])

    def test_inherited_closure_preserves_overrides_and_source_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = '// café\r\ndatablock Kind(Base) { Pattern = "0101"; };\r\ndatablock Kind(Child : Base) { pattern = "0000"; ParticleEmitter = "DB_1"; };\r\ndatablock Emitter(DB_1) { particles = "DB_2"; };\r\ndatablock Particle(DB_2) { sizes[0] = "001"; };'
            (root/'db.cs').write_bytes(data.encode())
            index = DatablockIndex(root, ('db.cs',))
            closure = index.closure({'Child'})
            self.assertFalse(closure['diagnostics'])
            rows = {r['name']:r for r in closure['datablocks']}
            self.assertEqual(set(rows), {'Child','Base','DB_1','DB_2'})
            self.assertEqual(rows['Child']['effective_fields']['pattern'], '0000')
            for row in rows.values():
                span = row['source_span']
                self.assertEqual(hashlib.sha256(data.encode()[span['start_offset']:span['end_offset']]).hexdigest(), span['sha256'])
                for a in row['ordered_assignments']:
                    self.assertEqual(data.encode()[a['value_byte_start']:a['value_byte_end']].decode().strip(), a['raw_value'])

    def test_missing_duplicate_cycle_and_expressions_fail_explicitly(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'db.cs').write_text('datablock K(A : B) {}; datablock K(B : A) {}; datablock K(D) {}; datablock K(D) {}; datablock K(E) { command = foo(1); };')
            closure = DatablockIndex(root, ('db.cs',)).closure({'A','D','E','Missing'})
            codes = {d['code'] for d in closure['diagnostics']}
            self.assertTrue({'SEM-datablock-cycle','SEM-datablock-ambiguous','SEM-datablock-missing','SEM-datablock-expression'} <= codes)

    def test_compact_inheritance_and_parent_expression_are_not_silently_accepted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'db.cs').write_text('datablock K(Base) { value = dangerous(); }; datablock K(Child:Base) {};')
            closure = DatablockIndex(root, ('db.cs',)).closure({'Child'})
            child = next(r for r in closure['datablocks'] if r['name']=='Child')
            self.assertEqual(child['parent'], 'Base')
            self.assertTrue(any(d['code']=='SEM-datablock-expression' for d in child['diagnostics']))

    def test_schema_rejects_lost_strings_and_tampered_accounting(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'fixture.builder.mis'
            path.write_text('new SimGroup(Root) { pattern0="0101"; };')
            doc = build_semantics(parse_world_records(path), None)
            doc['records'][0]['fields']['pattern0'] = 101
            with self.assertRaisesRegex(ValueError, 'SEM-schema-type'):
                validate_schema(doc, 'world_semantics')

    @unittest.skipUnless(env_value("OVU_TERRAIN_FIXTURES"), 'set OVU_TERRAIN_FIXTURES to recovered onverse root')
    def test_hub_counts_closure_patterns_and_links(self):
        root = Path(env_value("OVU_TERRAIN_FIXTURES"))
        d = build_semantics(parse_world_records(root/'server/data/Hub2012.builder.mis'), root)
        self.assertEqual(d['counts']['objects'], 2743)
        self.assertEqual([d['counts'][k] for k in ['interactive_placements','interactive_datablocks','interactive_shapes','datablocks']], [525,93,77,116])
        self.assertFalse([x for x in d['diagnostics'] if x['level']=='error'])
        scripts = [r for r in d['records'] if r['class']=='ClientEditGameScriptObject']
        self.assertEqual(scripts[0]['fields']['pattern2'], '0101')
        self.assertEqual(scripts[0]['fields']['pattern1'], '0000')
        self.assertEqual(sum(len(r['links']) for r in d['records'] if r['class']=='ClientEditTrigger'), 109)
        self.assertTrue(all(x['status']=='present' for x in d['asset_dependencies']))
        self.assertTrue({'SEM-prefix-case-mismatch','SEM-pattern-target-count','SEM-trigger-inert-source'} <= {x['code'] for x in d['diagnostics']})
