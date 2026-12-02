import copy,csv,json,tempfile,unittest
from pathlib import Path
from decimal import Decimal
from scripts.build_sprint17 import ROOT,build,validate_record

def rows(name):
    with (ROOT/'datasets'/name).open() as stream:return list(csv.DictReader(stream))

class Sprint17Verification(unittest.TestCase):
    def test_exact_rebuild_and_pending_partition(self):
        with tempfile.TemporaryDirectory() as temp:
            result=build(output=temp);self.assertEqual(result['notes_checked'],9);self.assertEqual(result['notes_pending'],59)
            for path in Path(temp).glob('*.csv'):self.assertEqual(path.read_bytes(),(ROOT/'datasets'/path.name).read_bytes(),path.name)
        old={r['note_path'] for r in rows('sprint16_review_queue.csv')};checked={r['note_path'] for r in rows('sprint17_note_audit.csv')};pending={r['note_path'] for r in rows('sprint17_review_queue.csv')}
        self.assertFalse(checked&pending);self.assertEqual(old,checked|pending)

    def test_all_children_remain_partial_and_continuations_count_once(self):
        audit=rows('sprint17_note_audit.csv');self.assertTrue(all(r['new_status']=='partial' for r in audit));self.assertEqual(sum(int(r['checked_tables']) for r in audit),8)
        self.assertEqual(sum(int(r['checked_figures']) for r in audit),0)

    def test_taxa_units_periods_and_monthly_statistic_cannot_change(self):
        records=json.loads((ROOT/'datasets/sprint17_source_extracts.json').read_text())['records']
        for field,value in [('unit','тыс. экз/м²'),('observation_period','2020-06')]:
            r=copy.deepcopy(next(r for r in records if r['record_id']=='s17-2020-zoo-abundance'));r[field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):validate_record(r)
        event=copy.deepcopy(next(r for r in records if r['statistic']=='station_month_exceedance'));event['statistic']='instantaneous_maximum'
        with self.assertRaises(ValueError):validate_record(event)
        event=copy.deepcopy(next(r for r in records if r['statistic']=='station_month_exceedance'));event['unit']='ПДКс.г.'
        with self.assertRaises(ValueError):validate_record(event)

    def test_republication_keeps_unit_change_and_is_not_new_measurement(self):
        data=rows('sprint17_republication_checks.csv');self.assertEqual(len(data),24);self.assertTrue(all(r['same_published_values']=='True' for r in data))
        r=next(r for r in data if r['comparison_id']=='republication-2022-2023-7');self.assertEqual(r['original_unit'],'экз/м²');self.assertEqual(r['republication_unit'],'тыс. экз/м²');self.assertEqual(r['status'],'partially comparable')
        calc={r['calculation_id']:Decimal(r['result']) for r in rows('sprint17_recalculations.csv')}
        self.assertGreater(calc['selenga2019-2020-zoo-abundance'],1);self.assertLess(calc['selenga2019-2020-zoo-biomass'],1)
        self.assertLess(calc['selenga2019-2020-benthos-abundance'],1);self.assertGreater(calc['selenga2019-2020-benthos-biomass'],1)

    def test_listed_months_are_not_all_samples_or_short_episode_counts(self):
        months=rows('sprint17_bap_month_inventory.csv');self.assertEqual(sum(int(r['listed_station_month_exceedances']) for r in months),14)
        self.assertEqual({r['month'] for r in months},{'01','02','03','10','11','12'})
        self.assertEqual(next(r['listed_station_month_exceedances'] for r in months if r['month']=='12'),'5')
        comp=rows('sprint17_comparability.csv');self.assertEqual(next(r['status'] for r in comp if r['comparison_id']=='monthly-bap-norm-denominator'),'not comparable')
