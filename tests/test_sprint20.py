import csv,json,tempfile,unittest
from pathlib import Path
from decimal import Decimal
from scripts.build_sprint20 import ROOT,build,validate_record,ratio_values

def rows(name):
 with (ROOT/'datasets'/name).open() as f:return list(csv.DictReader(f))

class Sprint20Verification(unittest.TestCase):
 def test_rebuild_queue_partition_and_shared_pages(self):
  with tempfile.TemporaryDirectory() as t:
   r=build(output=t);self.assertEqual((r['notes_checked'],r['notes_pending'],r['complete'],r['unique_pages'],r['tables'],r['figures']),(12,26,4,44,12,14))
   for p in Path(t).glob('*.csv'):self.assertEqual(p.read_bytes(),(ROOT/'datasets'/p.name).read_bytes())
  prior={r['note_path'] for r in rows('sprint19_review_queue.csv')};done={r['note_path'] for r in rows('sprint20_note_audit.csv')};pending={r['note_path'] for r in rows('sprint20_review_queue.csv')};self.assertFalse(done&pending);self.assertEqual(prior,done|pending)
 def test_count_area_plan_and_actual_cannot_be_merged(self):
  rs=json.loads((ROOT/'datasets/sprint20_source_extracts.json').read_text())['records'];count=next(r for r in rs if r['indicator']=='fire_count');area=next(r for r in rs if r['indicator']=='burned_area');plan=next(r for r in rs if r['indicator']=='sturgeon-plan')
  with self.assertRaises(ValueError):ratio_values([count,area])
  with self.assertRaises(ValueError):validate_record(dict(area,unit='га'))
  with self.assertRaises(ValueError):validate_record(dict(plan,statistic='actual_juvenile_release'))
  retro=next(r for r in rs if r['observation_year']<r['document_year'])
  with self.assertRaises(ValueError):validate_record(dict(retro,publication_version='table'))
 def test_roster_sensitivity_and_source_pie_not_rescaled(self):
  c={r['calculation_id']:Decimal(r['result']) for r in rows('sprint20_recalculations.csv')};self.assertEqual(c['land-published-total-difference'],2664);self.assertEqual(c['land-roster-sensitivity'],-4406);self.assertEqual(c['forest2019-pie-sum'],102)
  for y in [2018,2019]:
   for m in ['count','area']:self.assertEqual(c[f'fire-{y}-{m}-sum-residual'],0)
 def test_air_norms_incomplete_cells_and_intervals_preserved(self):
  cs={r['comparison_id']:r for r in json.loads((ROOT/'datasets/sprint20_air_comparability.json').read_text())['comparisons']};oz=cs['baikal-ozone-five-publications'];self.assertEqual(oz['years'],[2018,2019,2020,2023,2024]);self.assertEqual(oz['status'],'not comparable');self.assertNotEqual(oz['norms'][2],oz['norms'][3]);self.assertEqual(cs['selenginsk-pm10-2023-incomplete-cell']['values_original'][1],'6,')
