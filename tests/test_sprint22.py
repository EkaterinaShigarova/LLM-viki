import csv,json,tempfile,unittest
from decimal import Decimal
from pathlib import Path
from scripts.build_sprint22 import ROOT,build,calculate,validate_record
class Sprint22Verification(unittest.TestCase):
 def test_queue_and_bounded_visual_inventory_rebuild(self):
  with tempfile.TemporaryDirectory() as t:
   r=build(output=t);self.assertEqual((r['notes_checked'],r['notes_pending'],r['complete'],r['unique_pages'],r['tables'],r['figures']),(8,7,0,45,23,2))
   for p in Path(t).glob('*.csv'):self.assertEqual(p.read_bytes(),(ROOT/'datasets'/p.name).read_bytes())
  def names(f):
   with (ROOT/'datasets'/f).open() as h:return {r['note_path'] for r in csv.DictReader(h)}
  done=names('sprint22_note_audit.csv');pending=names('sprint22_review_queue.csv');self.assertFalse(done&pending);self.assertEqual(done|pending,names('sprint21_review_queue.csv'))
 def test_area_accounting_preserves_source_discrepancies(self):
  with (ROOT/'datasets/sprint22_recalculations.csv').open() as f:c={r['calculation_id']:r for r in csv.DictReader(f)}
  self.assertEqual(Decimal(c['g2020-area-closure']['result']),0);self.assertEqual(Decimal(c['g2022-area-residual']['result']),Decimal('.01'));self.assertEqual(Decimal(c['g2024-area-residual']['result']),Decimal('.03'));self.assertEqual(Decimal(c['budget2024-closure']['result']),0)
 def test_plan_effect_units_and_zero_denominator_guards(self):
  d=json.loads((ROOT/'datasets/sprint22_source_extracts.json').read_text());rs={r['record_id']:r for r in d['records']};p=rs['s22-alkali-plan']
  with self.assertRaises(ValueError):validate_record(dict(p,stage='reported_work'))
  with self.assertRaises(ValueError):validate_record(dict(p,stage='measured_ecological_effect'))
  with self.assertRaises(ValueError):calculate(dict(operation='ratio_percent',input_record_ids=['s22-oil2015','s22-level2020']),rs)
  recipe=d['calculation_recipes'][0];bad={**rs,'s22-zplan':dict(rs['s22-zplan'],value_numeric='0')};self.assertIsNone(calculate(recipe,bad))
 def test_verified_derivative_corrections_and_archives(self):
  a=json.loads((ROOT/'datasets/sprint22_note_audit.json').read_text());note=(ROOT/'wiki'/a['notes'][4]['note_path']).read_text();self.assertIn('18 респондентов',note);self.assertNotIn('Ни состав респондентов, ни методика',note)
  article=(ROOT/'wiki/syntheses/waste-and-pollution.md').read_text();self.assertIn('накопленным объёмом 30,5 тыс. м³',article)
  baseline=json.loads((ROOT/'config/sprint22_baseline.json').read_text());checksum=baseline['articles']['wiki/syntheses/waste-and-pollution.md'];self.assertTrue((ROOT/'data/wiki_updates/versions'/(checksum+'.md')).exists())
  claims=json.loads((ROOT/'datasets/scientific_review_claims.json').read_text())['claims'];c=next(c for c in claims if c['id']=='sprint08-waste-areas');self.assertIn('30,5',c['article_excerpt'])
  d=json.loads((ROOT/'datasets/sprint22_source_extracts.json').read_text());r=next(r for r in d['records'] if r['record_id']=='s22-regional-volume24')
  with self.assertRaises(ValueError):validate_record(dict(r,value_original='30,35',value_numeric='30.35'))
