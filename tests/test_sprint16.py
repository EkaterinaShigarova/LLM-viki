import copy
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from scripts.build_sprint16 import ROOT,build,validate_record,seasonal_ratio

def rows(name):
    with (ROOT/'datasets'/name).open() as stream:return list(csv.DictReader(stream))

class Sprint16Hydrobiology(unittest.TestCase):
    def test_exact_rebuild_and_pending_partition(self):
        with tempfile.TemporaryDirectory() as temp:
            result=build(output=temp)
            self.assertEqual(result['notes_checked'],10);self.assertEqual(result['notes_pending'],68)
            for path in Path(temp).glob('*.csv'):
                self.assertEqual(path.read_bytes(),(ROOT/'datasets'/path.name).read_bytes(),path.name)
        old={r['note_path'] for r in rows('sprint15_review_queue.csv')}
        checked={r['note_path'] for r in rows('sprint16_note_audit.csv')};pending={r['note_path'] for r in rows('sprint16_review_queue.csv')}
        self.assertFalse(checked&pending);self.assertEqual(old,checked|pending)

    def test_shared_pages_and_whole_numbered_scope_are_distinct(self):
        audit=rows('sprint16_note_audit.csv')
        self.assertEqual(sum(r['new_status']=='complete' for r in audit),1)
        self.assertEqual(next(r for r in audit if r['new_status']=='complete')['document_year'],'2025')
        self.assertTrue(all(r['new_status']=='partial' for r in audit if r['document_year']=='2022'))
        self.assertEqual(sum(int(r['checked_tables']) for r in audit),7)
        self.assertEqual(sum(int(r['checked_figures']) for r in audit),0)

    def test_dimensions_taxa_months_and_aggregates_cannot_be_substituted(self):
        data=json.loads((ROOT/'datasets/sprint16_source_extracts.json').read_text())['records']
        for field,value in [('unit','тыс. экз/м²'),('observation_period','2022-09'),('taxon','весь зоопланктон')]:
            record=copy.deepcopy(next(r for r in data if r['group']=='epischura' and r['observation_period']=='2022-06'))
            record[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):validate_record(record)
        maximum=copy.deepcopy(next(r for r in data if r['document_year']==2025));maximum['statistic']='district_mean'
        with self.assertRaises(ValueError):validate_record(maximum)
        district=next(r for r in data if r['territory']=='smallsea' and r['group']=='zoo' and r['indicator']=='abundance')
        maximum=next(r for r in data if r['document_year']==2025 and r['group']=='zoo' and r['indicator']=='abundance')
        with self.assertRaises(ValueError):seasonal_ratio(district,maximum)

    def test_conflicts_and_opposite_seasonal_directions_survive(self):
        data=rows('sprint16_publication_records.csv')
        vals={(r['document_year'],r['publication_version']):r['value_original'] for r in data if r['territory']=='selenga' and r['group']=='benthos' and r['document_year'] in {'2017','2022'}}
        self.assertEqual(vals,{('2017','table'):'18027',('2017','prose'):'10827',('2022','table'):'6',('2022','prose'):'5895'})
        from decimal import Decimal
        calc={r['calculation_id']:Decimal(r['result']) for r in rows('sprint16_recalculations.csv')}
        self.assertGreater(calc['2022-north-zoo-abundance'],1);self.assertLess(calc['2022-north-zoo-biomass'],1)
        self.assertLess(calc['2022-kos-epischura-abundance'],1);self.assertGreater(calc['2022-kos-epischura-biomass'],1)
        self.assertLess(calc['selenga2018-2017-version-sensitivity-table'],1)
        self.assertGreater(calc['selenga2018-2017-version-sensitivity-prose'],1)
        comp={r['comparison_id']:r for r in rows('sprint16_comparability.csv')}
        self.assertEqual(comp['smallsea-zoo-abundance-2022mean-2025maximum']['status'],'not comparable')
        self.assertEqual(comp['selenga2022-conflicting-publication-versions']['status'],'insufficient evidence')

    def test_protected_corpus_and_archived_changed_texts_survive(self):
        baseline=json.loads((ROOT/'config/sprint16_baseline.json').read_text())
        digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
        for group in ['archives','canonical','observations']:
            for name,checksum in baseline[group].items():self.assertEqual(digest(ROOT/name),checksum,name)
        for name,checksum in baseline['human_notes'].items():
            suffix=(ROOT/name).read_bytes().partition(b'<!-- HUMAN NOTES -->')[2]
            self.assertEqual(hashlib.sha256(suffix).hexdigest(),checksum,name)
        for group in ['notes','articles']:
            for name,checksum in baseline[group].items():
                if digest(ROOT/name)!=checksum:
                    self.assertEqual(digest(ROOT/'data/wiki_updates/versions'/(checksum+'.md')),checksum,name)
