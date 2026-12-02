import copy
import csv
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from scripts.build_sprint13 import ROOT, build, decimal


def read(name):
    with (ROOT/'datasets'/name).open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream))


class Sprint13Verification(unittest.TestCase):
    def test_all_new_csv_rebuild_identically(self):
        with tempfile.TemporaryDirectory() as temp:
            output=Path(temp)
            result=build(ROOT,output)
            self.assertEqual(result['notes_pending'],127)
            expected={'sprint13_monitoring_records.csv','sprint13_note_audit.csv','sprint13_review_queue.csv',
                      'sprint13_section_coverage.csv','sprint13_recalculations.csv','sprint13_comparability.csv',
                      'sprint13_figure_points.csv','sprint13_conflict_inventory.csv',
                      'sprint13_article_audit.csv','sprint13_domain_coverage.csv'}
            self.assertEqual({p.name for p in output.glob('*.csv')},expected)
            for p in output.glob('*.csv'):
                self.assertEqual(p.read_bytes(),(ROOT/'datasets'/p.name).read_bytes(),p.name)

    def test_original_cohort_is_not_auto_completed(self):
        rows=read('sprint13_note_audit.csv')
        self.assertEqual(len({r['note_path'] for r in rows}),138)
        self.assertEqual(sum(r['verification_status']=='pending_source_review' for r in rows),127)
        self.assertEqual(sum(r['new_status']=='complete' for r in rows),2)
        for r in rows:
            if r['verification_status']=='pending_source_review':
                self.assertEqual(r['checked_tables'],'')
                self.assertEqual(r['new_status'],'uncertain')

    def test_shared_pages_and_unverified_ends_are_preserved(self):
        rows=read('sprint13_section_coverage.csv')
        hydro=next(r for r in rows if r['document_year']=='2024' and r['body_section_number']=='1.1.1.1')
        self.assertEqual(hydro['end_pdf_page'],'14')
        egp=next(r for r in rows if r['document_year']=='2023' and r['body_section_number']=='1.2.2.2')
        following=next(r for r in rows if r['document_year']=='2023' and r['body_section_number']=='1.2.2.3')
        self.assertEqual(egp['end_pdf_page'],following['start_pdf_page'])
        self.assertTrue(all(not r['end_pdf_page'] for r in rows if r['coverage_status']!='complete'))

    def test_contents_preserve_duplicate_numbers_and_missing_printed_pages(self):
        sections=json.loads((ROOT/'datasets/document_contents.json').read_text())['sections']
        self.assertEqual(len({(r['source_id'],r['section_id']) for r in sections}),len(sections))
        duplicates=[r for r in sections if r['document_year']==2023 and r['section_number_original']=='1.2.3']
        self.assertEqual({r['body_section_number'] for r in duplicates},{'1.2.3'})
        self.assertEqual({r['printed_start_page'] for r in duplicates},{145,149})
        self.assertEqual(sum(r['start_pdf_page'] is None for r in sections),2)
        self.assertEqual({r['document_year'] for r in sections},set(range(2015,2026)))

    def test_missing_and_malformed_road_values_do_not_become_zero(self):
        rows=read('sprint13_monitoring_records.csv')
        self.assertEqual(len({r['record_id'] for r in rows}),len(rows))
        malformed=next(r for r in rows if r['value_original']=='141,')
        self.assertEqual(malformed['value_numeric'],'')
        self.assertEqual(malformed['observation_year'],'2014')
        self.assertEqual(malformed['document_year'],'2015')
        self.assertEqual(sum(r['value_original']=='н.д.' for r in rows),6)
        self.assertTrue(all(not r['value_numeric'] for r in rows if r['value_original'] in ('-','н.д.')))
        self.assertTrue(any(r['value_original']=='0,000' and decimal(r['value_numeric'])==0 for r in rows))

    def test_source_disagreements_are_detected_but_not_corrected(self):
        rows=read('sprint13_recalculations.csv')
        self.assertEqual(next(r for r in rows if r['calculation_id']=='olkhon-sum-difference')['result'],'0.035474')
        self.assertEqual(next(r for r in rows if r['calculation_id']=='olkhon-source-discrepancy')['result'],'0.021574')
        self.assertEqual(next(r for r in rows if r['calculation_id']=='sulfate-mean-above-max')['result'],'0.3')
        source=read('sprint13_monitoring_records.csv')
        self.assertEqual({r['value_original'] for r in source if r['medium']=='surface_water'},{'6,5','7,9','8,2'})
        self.assertEqual({r['status'] for r in read('sprint13_comparability.csv')},{'partially comparable','not comparable','insufficient evidence'})
        self.assertTrue(all(r['left_source_id'] and r['right_source_id'] and r['left_physical_page'] and r['right_physical_page'] for r in read('sprint13_comparability.csv')))

    def test_numeric_substring_and_table_column_tampering_are_rejected(self):
        original=json.loads((ROOT/'datasets/sprint13_source_extracts.json').read_text())
        for kind in ('token','column','missing'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as temp:
                root=Path(temp)
                (root/'config').mkdir()
                (root/'datasets').mkdir()
                (root/'data').symlink_to(ROOT/'data',target_is_directory=True)
                shutil.copyfile(ROOT/'config/sources.json',root/'config/sources.json')
                data=copy.deepcopy(original)
                if kind=='token':
                    row=next(r for r in data['records'] if r['value_original']=='81')
                    row['exact_source_quote']='1481,9'
                elif kind=='column':
                    row=next(r for r in data['records'] if r['medium']=='activity_statistics' and r['value_original']=='172,6')
                    row['source_grid_column']+=2
                else:
                    next(r for r in data['records'] if r['value_original']=='н.д.')['value_numeric']='0'
                (root/'datasets/sprint13_source_extracts.json').write_text(json.dumps(data))
                with self.assertRaises(ValueError):
                    build(root,require_local=True)

    def test_verified_contents_replace_machine_navigation_without_promoting_parent(self):
        from baikal import knowledge
        source=json.loads((ROOT/'config/sources.json').read_text())['sources'][0]
        real=next(r for r in json.loads((ROOT/'datasets/document_contents.json').read_text())['sections'] if r['source_id']==source['id'] and r['scope']=='scientific_section')
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'config').mkdir()
            (root/'datasets').mkdir()
            (root/'config/sources.json').write_text(json.dumps({'sources':[source]}))
            (root/'datasets/knowledge_notes.json').write_text(json.dumps({'notes':[]}))
            (root/'datasets/corpus_inventory.json').write_text(json.dumps({'documents':[], 'sections':[{'source_id':source['id'],'section':'9.9','title':'False machine heading','start_page':1}]}))
            (root/'datasets/document_contents.json').write_text(json.dumps({'sections':[real]}))
            knowledge.build(root)
            with (root/'datasets/coverage_matrix.csv').open() as stream:
                rows=list(csv.DictReader(stream))
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['section'],real['body_section_number'])
            self.assertEqual(rows[0]['candidate_end_page'],str(real['candidate_end_pdf_page']))
            self.assertNotEqual(rows[0]['coverage'],'reviewed_note_section')
        rows=read('sprint13_section_coverage.csv')
        parent=next(r for r in rows if r['document_year']=='2015' and r['section_id']=='main:1.2')
        self.assertEqual(parent['coverage_status'],'partial')
        self.assertTrue(parent['known_read_descendant_notes'])
        self.assertFalse(parent['end_pdf_page'])
        partial_parent=next(r for r in rows if r['document_year']=='2016' and r['section_id']=='main:1.1')
        self.assertEqual(partial_parent['coverage_status'],'partial')
        self.assertIn('ports.md',partial_parent['known_read_descendant_notes'])
        self.assertTrue(all(r['coverage_status']=='indexed_only' for r in rows if r['scope']!='scientific_section'))

    def test_strict_contents_source_version_and_quotes_are_checked(self):
        for kind in ('sha','quote'):
            with self.subTest(kind=kind),tempfile.TemporaryDirectory() as temp:
                root=Path(temp)
                (root/'config').mkdir()
                (root/'datasets').mkdir()
                (root/'data').symlink_to(ROOT/'data',target_is_directory=True)
                shutil.copyfile(ROOT/'config/sources.json',root/'config/sources.json')
                for name in ('sprint13_source_extracts.json','sprint13_note_audit.json','knowledge_notes.json'):
                    shutil.copyfile(ROOT/'datasets'/name,root/'datasets'/name)
                catalog=json.loads((ROOT/'datasets/document_contents.json').read_text())
                row=catalog['sections'][0]
                if kind=='sha':
                    row['source_sha256']='0'*64
                else:
                    row['contents_evidence'][0]['quote']='This quotation was invented.'
                (root/'datasets/document_contents.json').write_text(json.dumps(catalog))
                with self.assertRaises(ValueError):
                    build(root,require_local=True)

    def test_preservation_and_archives_of_all_changed_previous_texts(self):
        base=json.loads((ROOT/'config/sprint13_baseline.json').read_text())
        for group in ('archives','observations','canonical'):
            for name,digest in base[group].items():
                self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),digest,name)
        for name,digest in base['human_notes'].items():
            self.assertEqual(hashlib.sha256((ROOT/name).read_bytes().partition(b'<!-- HUMAN NOTES -->')[2]).hexdigest(),digest,name)
        # Later source-verified sprints may extend a note; every changed old text
        # must still have its full archive and an explicit recorded audit.
        modified=set()
        for audit_path in (ROOT/'datasets').glob('sprint*_note_audit.json'):
            modified.update(json.loads(audit_path.read_text()).get('modified_note_paths',[]))
        for name,digest in {**base['notes'],**base['articles']}.items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
                self.assertTrue((ROOT/'data/wiki_updates/versions'/f'{digest}.md').is_file(),name)
                if name.startswith('wiki/notes/'):
                    self.assertIn(name.removeprefix('wiki/'),modified)


if __name__=='__main__':
    unittest.main()
