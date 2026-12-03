import csv,json,tempfile,unittest
from pathlib import Path
from decimal import Decimal
from scripts.build_sprint21 import ROOT,build,validate_record,ratio_values,percent_change

def rows(name):
 with (ROOT/'datasets'/name).open() as f:return list(csv.DictReader(f))

class Sprint21Verification(unittest.TestCase):
 def test_rebuild_queue_shared_boundaries_and_visual_inventory(self):
  with tempfile.TemporaryDirectory() as t:
   r=build(output=t);self.assertEqual((r['notes_checked'],r['notes_pending'],r['complete'],r['unique_pages'],r['tables'],r['figures']),(11,15,2,55,36,3))
   for p in Path(t).glob('*.csv'):self.assertEqual(p.read_bytes(),(ROOT/'datasets'/p.name).read_bytes())
  prior={r['note_path'] for r in rows('sprint20_review_queue.csv')};done={r['note_path'] for r in rows('sprint21_note_audit.csv')};pending={r['note_path'] for r in rows('sprint21_review_queue.csv')};self.assertFalse(done&pending);self.assertEqual(prior,done|pending)
 def test_zero_baseline_plan_year_and_load_are_not_measurements(self):
  self.assertIsNone(percent_change(Decimal(0),Decimal('.43')))
  rs=json.loads((ROOT/'datasets/sprint21_source_extracts.json').read_text())['records'];plan=next(r for r in rs if r['statistic']=='planned_release');bod=next(r for r in rs if r['indicator']=='bod_load')
  with self.assertRaises(ValueError):validate_record(dict(plan,statistic='actual_release'))
  with self.assertRaises(ValueError):validate_record(dict(bod,unit='мг/л'))
  with self.assertRaises(ValueError):ratio_values([plan,bod])
 def test_arithmetic_diagnostics_keep_source_alternatives(self):
  c={r['calculation_id']:r for r in rows('sprint21_recalculations.csv')};self.assertEqual(Decimal(c['road-passenger-regional-residual']['result']),Decimal('62.1'));self.assertEqual(Decimal(c['municipal-capacity-difference']['result']),Decimal('27.15'));self.assertEqual(c['municipal-capacity-difference']['published_reference'],'27,08');self.assertEqual(c['agri-untreated-zero-baseline']['result'],'');self.assertEqual(c['agri-untreated-zero-baseline']['published_reference'],'100');self.assertEqual(Decimal(c['fish-funding-total-residual']['result']),0)
 def test_grayling_inclusive_estimate_and_full_old_archive(self):
  a=json.loads((ROOT/'datasets/sprint21_note_audit.json').read_text());n=a['notes'][4];text=(ROOT/'wiki'/n['note_path']).read_text();self.assertIn('экспертную оценку вылова с учётом неучтённого промысла 20–25 т',text);self.assertNotIn('экспертную оценку неучтённого вылова 20–25 т',text)
  b=json.loads((ROOT/'config/sprint21_baseline.json').read_text());h=b['notes']['wiki/'+n['note_path']];self.assertTrue((ROOT/'data/wiki_updates/versions'/(h+'.md')).is_file())
