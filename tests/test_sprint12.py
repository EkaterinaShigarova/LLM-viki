import copy
import csv
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from scripts.build_sprint12_data import ROOT, build


def read(name):
    with (ROOT / 'datasets' / name).open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream))


class Sprint12Research(unittest.TestCase):
    def test_all_new_csv_rebuild_byte_identically(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            result = build(ROOT, folder)
            self.assertEqual(result['republished_groundwater_cells'], 63)
            for path in folder.glob('*.csv'):
                self.assertEqual(path.read_bytes(), (ROOT / 'datasets' / path.name).read_bytes(), path.name)

    def test_source_rows_preserve_missing_zeros_words_and_years(self):
        data = json.loads((ROOT / 'datasets/sprint12_source_extracts.json').read_text())['records']
        self.assertEqual(len({r['record_id'] for r in data}), len(data))
        missing = [r for r in data if r['qualifier'] == 'printed_missing']
        self.assertTrue(missing)
        self.assertTrue(all(r['value_original'] in ('-', '–') and r['value_numeric'] in ('-', '–') for r in missing))
        self.assertTrue(any(r['value_original'] == '0,0' for r in data))
        self.assertTrue(any('восьми' == r['value_original'] and r['value_numeric'] == '8' for r in data))
        reserve = next(r for r in data if r['document_year'] == 2024 and r['table_or_figure'] == '1.2.1.14')
        self.assertEqual(reserve['observation_year'], 2025)
        self.assertEqual(reserve['as_of_date'], '2025-01-01')
        self.assertTrue(all(r['observation_year'] == '' for r in data if r['station'] == 'Горячинское'))

    def test_wrong_hash_and_missing_to_zero_are_rejected(self):
        original = json.loads((ROOT / 'datasets/sprint12_source_extracts.json').read_text())
        for mutation in ('sha', 'zero'):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'config').mkdir()
                (root / 'datasets').mkdir()
                shutil.copyfile(ROOT / 'config/sources.json', root / 'config/sources.json')
                data = copy.deepcopy(original)
                if mutation == 'sha':
                    data['records'][0]['source_sha256'] = '0'*64
                else:
                    next(r for r in data['records'] if r['qualifier'] == 'printed_missing')['value_numeric'] = '0'
                (root / 'datasets/sprint12_source_extracts.json').write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    build(root)

    def test_radiation_media_and_lineage_are_not_merged(self):
        rows = read('sprint12_radiation_multiyear.csv')
        self.assertEqual(len({r['record_id'] for r in rows}), len(rows))
        self.assertTrue(all(r['origin_dataset'] and r['origin_record_id'] and r['origin_field'] for r in rows))
        be = next(r for r in rows if r['origin_record_id'] == 'radiation2023-034')
        self.assertEqual(be['medium'], 'deposition_isotope')
        self.assertEqual(be['quantity_kind'], 'surface_activity')
        self.assertFalse(any(r['document_year'] == '2019' and r['medium'] == 'aerosol_isotope' for r in rows))
        points = read('sprint12_radiation_plot_points.csv')
        self.assertFalse(any('мкР' in r['unit_original'] for r in points))
        self.assertEqual(len(points), 19)

    def test_republication_checks_do_not_duplicate_plot_years(self):
        checks = read('sprint12_groundwater_republication.csv')
        self.assertTrue(all(r['same'] == 'true' for r in checks))
        self.assertEqual(sum(r['first_value'] == '–' for r in checks), 6)
        plot = read('sprint12_groundwater_plot_points.csv')
        self.assertEqual(len({(r['observation_year'], r['indicator']) for r in plot}), len(plot))

    def test_climate_bases_remain_indicator_specific_and_old_queue_is_exact(self):
        bases = read('sprint12_climate_norms.csv')
        explicit = [r for r in bases if r['status'] == 'explicit_for_this_indicator']
        self.assertEqual({(r['baseline_start'], r['baseline_end']) for r in explicit}, {('1961', '1990'), ('1991', '2020')})
        self.assertTrue(all(not r['baseline_start'] for r in bases if r not in explicit))
        self.assertTrue(all(130 <= int(r['physical_page']) <= 200 for r in bases if r not in explicit))
        self.assertTrue(all(len(r['exact_source_quote'].splitlines()) == 1 for r in bases if r not in explicit))
        self.assertEqual(len(read('sprint12_old_note_review_queue.csv')), 138)
        self.assertTrue(all(r['new_status'] == 'partial' for r in read('sprint12_old_note_decisions.csv')))

    def test_calculations_use_the_stated_denominators_and_source_ids(self):
        from decimal import Decimal
        for row in read('sprint12_recalculations.csv'):
            inputs = json.loads(row['input_values_json'])
            self.assertEqual(set(inputs), set(row['record_ids'].split(';')))
            self.assertTrue(row['source_pages'] and row['observation_years'])
            if row['calculation_id'].endswith(('drinking-share', 'loss-share')):
                self.assertEqual(100*Decimal(row['second_value'])/Decimal(row['first_value']), Decimal(row['result']))

    def test_explicit_partial_scope_does_not_promote_a_shared_page(self):
        from scripts.build_sprint11_coverage import note_status
        note = {'path': 'notes/example.md', 'pages': [100, 101]}
        self.assertEqual(note_status(note, [])[0], 'uncertain')
        note['scope_review_decision'] = {'status': 'complete', 'reason': 'Only a title or overlap'}
        self.assertEqual(note_status(note, [])[0], 'uncertain')
        note['scope_review_decision']['status'] = 'partial'
        self.assertEqual(note_status(note, [])[0], 'partial')
        note['scope_review_decision']['reason'] = ''
        self.assertEqual(note_status(note, [])[0], 'uncertain')

    def test_strict_source_row_and_numeric_token_detect_cell_tampering(self):
        original = json.loads((ROOT / 'datasets/sprint12_source_extracts.json').read_text())
        for mutation in ('column', 'number'):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / 'config').mkdir()
                (root / 'datasets').mkdir()
                (root / 'data').symlink_to(ROOT / 'data', target_is_directory=True)
                shutil.copyfile(ROOT / 'config/sources.json', root / 'config/sources.json')
                data = copy.deepcopy(original)
                cell = next(r for r in data['records'] if r['table_or_figure'] == '1.2.1.11' and r['indicator'] == 'Запасы')
                if mutation == 'column':
                    cell['source_column_index'] += 1
                else:
                    cell['value_numeric'] = '999999'
                (root / 'datasets/sprint12_source_extracts.json').write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    build(root, require_local=True)

    def test_human_notes_observations_and_previous_archives_preserved(self):
        baseline = json.loads((ROOT / 'config/sprint12_preservation.json').read_text())
        for group in ('archives', 'observations'):
            for rel, digest in baseline[group].items():
                self.assertEqual(hashlib.sha256((ROOT / rel).read_bytes()).hexdigest(), digest, rel)
        for rel, digest in baseline['human_notes'].items():
            actual = (ROOT / rel).read_bytes().partition(b'<!-- HUMAN NOTES -->')[2]
            self.assertEqual(hashlib.sha256(actual).hexdigest(), digest, rel)


if __name__ == '__main__':
    unittest.main()
