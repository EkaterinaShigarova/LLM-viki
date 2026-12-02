import copy
import csv
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from scripts.build_sprint14 import ROOT,build

def rows(name):
    with (ROOT/'datasets'/name).open() as f:return list(csv.DictReader(f))

class Sprint14Verification(unittest.TestCase):
    def test_exact_outputs_and_reproduction(self):
        expected={'sprint14_table_rows.csv','sprint14_hydrology_versions.csv','sprint14_atmospheric_deposition.csv','sprint14_arithmetic_checks.csv','sprint14_comparability.csv','sprint14_note_audit.csv','sprint14_review_queue.csv','sprint14_section_coverage.csv','sprint14_evidence_chain.csv','sprint14_series_inventory.csv','sprint14_visual_inventory.csv','sprint14_prose_records.csv'}
        with tempfile.TemporaryDirectory() as temp:
            out=Path(temp);result=build(output=out)
            self.assertEqual(result['notes_checked'],20)
            self.assertEqual(result['notes_pending'],107)
            self.assertEqual({p.name for p in out.glob('*.csv')},expected)
            for p in out.glob('*.csv'):self.assertEqual(p.read_bytes(),(ROOT/'datasets'/p.name).read_bytes(),p.name)

    def test_audit_partition_and_scope(self):
        new=rows('sprint14_note_audit.csv');pending=rows('sprint14_review_queue.csv')
        old=[r for r in rows('sprint13_note_audit.csv') if r['verification_status']=='pending_source_review']
        self.assertEqual({r['note_path'] for r in old},{r['note_path'] for r in new+pending})
        self.assertFalse({r['note_path'] for r in new}&{r['note_path'] for r in pending})
        self.assertEqual(sum(r['new_status']=='complete' for r in new),11)
        n=next(r for r in new if r['document_year']=='2022' and '/hydrology.md' in r['note_path'])
        self.assertIn('Рисунок',n['scope']);self.assertIn('гидрохимический текст',n['scope'])

    def test_versions_preserve_original_errors_and_dates(self):
        data=rows('sprint14_hydrology_versions.csv')
        self.assertEqual(len(data),1026)
        self.assertEqual(len({r['record_id'] for r in data}),1026)
        vals={r['document_year']:r['value_numeric'] for r in data if r['observation_year']=='2019' and r['statistic']=='monthly_lower'}
        self.assertEqual(vals['2019'],'455.48');self.assertEqual(vals['2020'],'456.48')
        dates=[r for r in data if r['document_year']=='2019' and r['observation_year']=='2019' and r['statistic']=='daily_upper']
        self.assertIn('01.05',dates[0]['period_original'])
        self.assertEqual(len([r for r in rows('sprint14_comparability.csv') if r['comparison_id'].startswith('hydro-republication')]),6)

    def test_full_atmospheric_grid_and_nested_components(self):
        data=rows('sprint14_atmospheric_deposition.csv')
        self.assertEqual(len(data),270)
        for station in {r['station'] for r in data}:
            for indicator in {r['indicator_original'] for r in data}:
                self.assertEqual({int(r['observation_year']) for r in data if r['station']==station and r['indicator_original']==indicator},set(range(2017,2026)))
        calc=rows('sprint14_arithmetic_checks.csv')
        self.assertEqual(next(r['result'] for r in calc if r['calculation_id']=='ship-closure-2018-oily_water'),'25.60')
        self.assertEqual(len([r for r in calc if r['calculation_id'].startswith('deposition-closure')]),45)
        self.assertTrue(all('sulfate' not in r['formula'] for r in calc if r['calculation_id'].startswith('deposition-closure')))

    def test_missing_and_statistical_break_footnotes_survive(self):
        tables=json.loads((ROOT/'datasets/sprint14_source_tables.json').read_text())['tables']
        road=next(t for t in tables if t['table_or_figure']=='1.3.7.2.1')
        self.assertIn('н.д.',str(road['rows']));self.assertIn('130,9',str(road['rows']));self.assertIn('конфиденциальна',road['footnotes'])
        mass=next(t for t in tables if t['table_or_figure']=='1.3.11.4')
        self.assertIn('2019',mass['footnotes']);self.assertTrue(any(c is None for r in mass['rows'] for c in r))
        prose=rows('sprint14_prose_records.csv')
        moose=next(r for r in prose if r['indicator']=='лось harvest')
        self.assertEqual(moose['observation_year'],'')
        self.assertIn('не повторён',moose['period'])

    def test_table_tampering_and_shifted_years_are_rejected(self):
        for tamper in ['grid','year_order','source_hash','annual_columns','annual_year']:
            with self.subTest(tamper=tamper),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);(root/'config').mkdir();(root/'datasets').mkdir();(root/'data').symlink_to(ROOT/'data',target_is_directory=True)
                shutil.copyfile(ROOT/'config/sources.json',root/'config/sources.json')
                for name in ['sprint14_note_audit.json','sprint13_note_audit.json','knowledge_notes.json']:shutil.copyfile(ROOT/'datasets'/name,root/'datasets'/name)
                d=json.loads((ROOT/'datasets/sprint14_source_tables.json').read_text())
                if tamper=='grid':d['tables'][0]['rows'][12][2]='max 999,00'
                elif tamper=='year_order':
                    t=next(t for t in d['tables'] if t['layout_status']=='exact_printed_figure_grid_visually_transcribed');t['rows'][1][1],t['rows'][1][2]=t['rows'][1][2],t['rows'][1][1]
                elif tamper=='annual_columns':
                    r=d['tables'][0]['annual_rows'][0];r['monthly_upper'],r['monthly_lower']=r['monthly_lower'],r['monthly_upper']
                elif tamper=='annual_year':d['tables'][0]['annual_rows'][0]['year']=2002
                else:d['tables'][0]['source_sha256']='0'*64
                (root/'datasets/sprint14_source_tables.json').write_text(json.dumps(d,ensure_ascii=False))
                with self.assertRaises(ValueError):build(root,require_local=True)

    def test_protected_bytes_and_previous_full_versions(self):
        base=json.loads((ROOT/'config/sprint14_baseline.json').read_text())
        for group in ['archives','canonical','observations']:
            for p,d in base[group].items():self.assertEqual(hashlib.sha256((ROOT/p).read_bytes()).hexdigest(),d,p)
        for p,d in base['human_notes'].items():self.assertEqual(hashlib.sha256((ROOT/p).read_bytes().partition(b'<!-- HUMAN NOTES -->')[2]).hexdigest(),d,p)
        # Later bounded audits may legitimately extend a previously protected note.
        # Every changed byte must still have its full previous archive below.
        known=set()
        for path in (ROOT/'datasets').glob('sprint*_note_audit.json'):
            known.update(json.loads(path.read_text()).get('modified_note_paths', []))
        for group in ['notes','articles']:
            for p,d in base[group].items():
                if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=d:
                    archive=ROOT/'data/wiki_updates/versions'/f'{d}.md'
                    self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(),d,p)
                    if group=='notes':self.assertIn(p.removeprefix('wiki/'),known)

if __name__=='__main__':unittest.main()
