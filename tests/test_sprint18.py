import copy,csv,json,tempfile,unittest
from pathlib import Path
from decimal import Decimal
from scripts.build_sprint18 import ROOT,build,validate_record,ratio_values

def rows(name):
    with (ROOT/'datasets'/name).open() as stream:return list(csv.DictReader(stream))

class Sprint18Verification(unittest.TestCase):
    def test_exact_rebuild_and_pending_partition(self):
        with tempfile.TemporaryDirectory() as temp:
            result=build(output=temp);self.assertEqual(result['notes_checked'],10);self.assertEqual(result['notes_pending'],49)
            self.assertEqual(result['unique_pages'],28);self.assertEqual(result['tables'],4)
            for path in Path(temp).glob('*.csv'):self.assertEqual(path.read_bytes(),(ROOT/'datasets'/path.name).read_bytes(),path.name)
        prior={r['note_path'] for r in rows('sprint17_review_queue.csv')};done={r['note_path'] for r in rows('sprint18_note_audit.csv')};pending={r['note_path'] for r in rows('sprint18_review_queue.csv')}
        self.assertFalse(done&pending);self.assertEqual(prior,done|pending)

    def test_child_scope_and_shared_pages_do_not_inflate_reading(self):
        a=json.loads((ROOT/'datasets/sprint18_note_audit.json').read_text())['notes']
        self.assertTrue(all(r['new_status']=='partial' and r['bounded_fragment_complete'] for r in a))
        self.assertGreater(sum(len(r['checked_pages']) for r in a),len({(r['source_id'],p) for r in a for p in r['checked_pages']}))
        self.assertEqual(sum(r['checked_tables'] for r in a),4);self.assertEqual(sum(r['checked_figures'] for r in a),0)

    def test_units_statistics_and_station_detail_cannot_be_invented(self):
        data=json.loads((ROOT/'datasets/sprint18_source_extracts.json').read_text())['records']
        zoo=copy.deepcopy(next(r for r in data if r['group']=='zoo'))
        with self.assertRaises(ValueError):validate_record(dict(zoo,unit='тыс. экз/м²'))
        event=copy.deepcopy(next(r for r in data if r['indicator']=='listed_cases'))
        for field,value in [('statistic','station_month_count'),('station','ПНЗ1')]:
            with self.subTest(field=field),self.assertRaises(ValueError):validate_record(dict(event,**{field:value}))
        with self.assertRaises(ValueError):ratio_values([zoo,dict(zoo,indicator='biomass',unit='мг/м³')])

    def test_republication_pairs_preserve_numeric_and_header_conflicts(self):
        r=rows('sprint18_republication_checks.csv');self.assertEqual(len(r),104)
        changed=[x for x in r if x['same_published_value']=='False'];self.assertEqual(len(changed),2)
        self.assertEqual({x['original_value'] for x in changed},{'1-57 11','1-13 5'})
        units=[x for x in r if x['same_printed_unit']=='False'];self.assertEqual(len(units),4)
        self.assertTrue(all(x['original_unit']=='экз/м²' and x['republication_unit']=='тыс. экз/м²' for x in units))

    def test_season_directions_and_alternative_versions_remain_separate(self):
        c={r['calculation_id']:Decimal(r['result']) for r in rows('sprint18_recalculations.csv')}
        self.assertGreater(c['north2020-season-abundance'],1);self.assertLess(c['north2020-season-biomass'],1)
        self.assertGreater(c['north-bacteria-sensitivity-prose'],c['north-bacteria-sensitivity-table'])
        self.assertLess(c['kos2019-2020-control-biomass'],1);self.assertGreater(c['kos2019-2020-background-biomass'],1)
        comp=rows('sprint18_comparability.csv');self.assertEqual(sum(r['status']=='insufficient evidence' for r in comp),2)
        self.assertEqual(c['air2019-sum-listed-cases'],32)
