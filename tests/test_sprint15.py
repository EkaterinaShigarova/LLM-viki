import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.build_sprint15 import ROOT, build, validate_dimensions


def rows(name):
    with (ROOT / 'datasets' / name).open() as stream:
        return list(csv.DictReader(stream))


class Sprint15Verification(unittest.TestCase):
    def test_rebuild_is_byte_identical_and_queue_is_a_partition(self):
        with tempfile.TemporaryDirectory() as temp:
            result = build(output=temp)
            self.assertEqual(result['notes_checked'], 29)
            for path in Path(temp).glob('*.csv'):
                self.assertEqual(path.read_bytes(), (ROOT / 'datasets' / path.name).read_bytes(), path.name)
        prior = {r['note_path'] for r in rows('sprint14_review_queue.csv')}
        checked = {r['note_path'] for r in rows('sprint15_note_audit.csv')}
        pending = {r['note_path'] for r in rows('sprint15_review_queue.csv')}
        self.assertFalse(checked & pending)
        self.assertEqual(checked | pending, prior)
        self.assertEqual(len(pending), 78)

    def test_shared_pages_do_not_complete_parent_sections(self):
        audit = rows('sprint15_note_audit.csv')
        completed = [r for r in audit if r['new_status'] == 'complete']
        self.assertEqual({Path(r['note_path']).stem for r in completed},
                         {'tributary-runoff', 'lake-hydrochemistry', 'bottom-sediment-monitoring'})
        self.assertTrue(all(r['document_year'] == '2025' for r in completed))
        self.assertTrue(all(r['new_status'] == 'partial' for r in audit if '/baikal-omul.md' in r['note_path']))
        # A table numbered .2 must not be mistaken for a fourth figure.
        omul = next(r for r in audit if r['document_year'] == '2023' and '/baikal-omul.md' in r['note_path'])
        self.assertEqual(omul['checked_figures'], '3')
        self.assertEqual(omul['checked_tables'], '1')

    def test_units_and_retrospective_periods_cannot_silently_change(self):
        data = json.loads((ROOT / 'datasets/sprint15_source_extracts.json').read_text())['records']
        for key, field, wrong in [('s15-point1-total', 'unit', 'тыс. экз/м³'),
                                  ('s15-selenga-flow-2025', 'unit', 'мг/л'),
                                  ('s15-phyto-2024-3-abundance', 'observation_period', '2024-08'),
                                  ('s15-tds-2020', 'observation_period', '2021')]:
            with self.subTest(key=key):
                record = next(r.copy() for r in data if r['record_id'] == key)
                record[field] = wrong
                with self.assertRaises(ValueError):
                    validate_dimensions(record)

    def test_new_calculations_keep_aggregation_and_dimensions(self):
        data = {r['calculation_id']: r for r in rows('sprint15_recalculations.csv')}
        self.assertEqual(data['spawn-delta-all']['result'], '0.12')
        self.assertEqual(data['spawn-delta-upper-angara']['result'], '0.28')
        self.assertEqual(data['other-rivers-change']['result'], '-0.16')
        self.assertEqual(data['point1-species-closure']['result'], '-0.02')
        self.assertEqual(data['point1-species-closure']['unit'], 'тыс. экз/м²')
        self.assertEqual(data['release-basis-closure']['result'], '0.00')
        self.assertEqual(data['biomass-method-difference']['result'], '0.6')
        self.assertEqual(data['selenga-implied-concentration-2025']['unit'], 'мг/л')
        contrasts = rows('sprint15_seasonal_contrasts.csv')
        from decimal import Decimal
        current = {r['indicator']: Decimal(r['ratio_august_to_june']) for r in contrasts if r['document_year'] == '2024'}
        self.assertGreater(current['abundance'], 1)
        self.assertLess(current['biomass'], 1)
        comparisons = {r['comparison_id']: r for r in rows('sprint15_comparability.csv')}
        self.assertEqual(comparisons['ambiguous-baseline-year']['status'], 'insufficient evidence')
        self.assertEqual(comparisons['release-versus-spawners']['status'], 'not comparable')

    def test_originals_human_notes_observations_and_archives_survive(self):
        baseline = json.loads((ROOT / 'config/sprint15_baseline.json').read_text())
        for group in ['archives', 'canonical', 'observations']:
            for name, checksum in baseline[group].items():
                self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), checksum, name)
        for name, checksum in baseline['human_notes'].items():
            suffix = (ROOT / name).read_bytes().partition(b'<!-- HUMAN NOTES -->')[2]
            self.assertEqual(hashlib.sha256(suffix).hexdigest(), checksum, name)
        known = {p for audit in (ROOT / 'datasets').glob('sprint*_note_audit.json')
                 for p in json.loads(audit.read_text()).get('modified_note_paths', [])}
        for group in ['notes', 'articles']:
            for name, checksum in baseline[group].items():
                if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != checksum:
                    archive = ROOT / 'data/wiki_updates/versions' / (checksum + '.md')
                    self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), checksum, name)
                    if group == 'notes':
                        self.assertIn(name.removeprefix('wiki/'), known)
