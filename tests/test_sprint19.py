import csv,json,tempfile,unittest,copy,hashlib,tarfile,io
from pathlib import Path
from decimal import Decimal
from scripts.build_sprint19 import ROOT,build,validate_record,ratio_values
from scripts.backup_corpus import verify,sha

def rows(name):
 with (ROOT/'datasets'/name).open() as f:return list(csv.DictReader(f))

class Sprint19Verification(unittest.TestCase):
 def test_rebuild_queue_and_unique_page_partition(self):
  with tempfile.TemporaryDirectory() as t:
   result=build(output=t);self.assertEqual(result['notes_checked'],11);self.assertEqual(result['notes_pending'],38);self.assertEqual(result['unique_pages'],28);self.assertEqual(result['tables'],8)
   for p in Path(t).glob('*.csv'):self.assertEqual(p.read_bytes(),(ROOT/'datasets'/p.name).read_bytes())
  old={r['note_path'] for r in rows('sprint18_review_queue.csv')};done={r['note_path'] for r in rows('sprint19_note_audit.csv')};pending={r['note_path'] for r in rows('sprint19_review_queue.csv')}
  self.assertFalse(done&pending);self.assertEqual(done|pending,old);self.assertTrue(all(r['new_status']=='partial' for r in rows('sprint19_note_audit.csv')))
 def test_conflicting_period_and_retrospective_year_must_survive(self):
  data=json.loads((ROOT/'datasets/sprint19_source_extracts.json').read_text())['records'];south=next(r for r in data if r['territory']=='Култук–Слюдянка');retro=next(r for r in data if r['publication_version']=='retrospective_table')
  with self.assertRaises(ValueError):validate_record(dict(south,observation_period='2023-08'))
  with self.assertRaises(ValueError):validate_record(dict(retro,observation_year=2023))
  with self.assertRaises(ValueError):ratio_values([south,dict(south,unit='г/м²')])
 def test_season_directions_and_source_multiplier_preserved(self):
  c={r['calculation_id']:Decimal(r['result']) for r in rows('sprint19_recalculations.csv')}
  self.assertLess(c['malo2021-season-phyto-abundance'],1);self.assertGreater(c['malo2021-season-zoo-abundance'],1)
  self.assertLess(c['malo2022-2023-june-phyto-biomass'],1);self.assertGreater(c['malo2022-2023-june-phyto-abundance'],1)
  self.assertEqual(c['north2023-bacteria-multiplier'],Decimal('2.27'))
  comp=rows('sprint19_comparability.csv');self.assertEqual(next(r['status'] for r in comp if r['comparison_id']=='north2021-2023-summer-calendar'),'not comparable')
 def test_corrected_note_preserves_full_previous_version(self):
  audit=json.loads((ROOT/'datasets/sprint19_note_audit.json').read_text());n=audit['notes'][0];p=ROOT/'wiki'/n['note_path'];self.assertIn('0,2–53 тыс.экз/м³',p.read_text());self.assertNotIn('0,2–35 тыс.экз/м³',p.read_text())
  b=json.loads((ROOT/'config/sprint19_baseline.json').read_text());h=b['notes']['wiki/'+n['note_path']];self.assertEqual(sha(ROOT/'data/wiki_updates/versions'/(h+'.md')),h)

class BackupIntegrity(unittest.TestCase):
 def fixture(self,root):
  payload=b'checked fixture';member='data/raw/fixture.pdf';p=root/'part.tar'
  with tarfile.open(p,'w') as t:
   x=tarfile.TarInfo(member);x.size=len(payload);t.addfile(x,io.BytesIO(payload))
  h=hashlib.sha256(payload).hexdigest();m={'files':{member:{'sha256':h,'bytes':len(payload)}},'archives':[{'name':p.name,'sha256':sha(p),'bytes':p.stat().st_size}],'sources':[{'source_id':'fixture','relative_path':member,'sha256':h,'bytes':len(payload),'pages':1}]};(root/'manifest.json').write_text(json.dumps(m));return m
 def test_every_member_and_archive_hash_and_source_mapping(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);m=self.fixture(root);self.assertEqual(verify(root)['members_verified'],1);self.assertFalse(verify(root)['external_copy_verified'])
   m['sources'][0]['sha256']='0'*64;(root/'manifest.json').write_text(json.dumps(m))
   with self.assertRaisesRegex(ValueError,'Source inventory'):verify(root)
 def test_corrupted_archive_rejected_before_restore(self):
  with tempfile.TemporaryDirectory() as t:
   root=Path(t);self.fixture(root)
   with (root/'part.tar').open('ab') as f:f.write(b'corrupted')
   with self.assertRaisesRegex(ValueError,'Archive checksum'):verify(root)
