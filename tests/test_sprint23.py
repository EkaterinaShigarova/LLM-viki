import csv
import json
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from scripts.build_sprint23 import ROOT, build, validate_record, validate_article_verdict


class Sprint23Verification(unittest.TestCase):
    def test_final_note_queue_retains_schema_and_cohort(self):
        with tempfile.TemporaryDirectory() as folder:
            result = build(output=folder)
            self.assertEqual((result['notes_checked'], result['notes_pending']), (7, 0))
            with (Path(folder)/'sprint23_review_queue.csv').open() as stream:
                queue = csv.DictReader(stream)
                self.assertIn('note_path', queue.fieldnames)
                self.assertEqual(list(queue), [])
            self.assertEqual(result['unique_pages'], 38)
        with (ROOT/'datasets/sprint22_review_queue.csv').open() as stream:
            cohort = {r['note_path'] for r in csv.DictReader(stream)}
        audit = json.loads((ROOT/'datasets/sprint23_note_audit.json').read_text())['notes']
        self.assertEqual({r['note_path'] for r in audit}, cohort)

    def test_sample_cannot_be_promoted_to_full_article_verdict(self):
        articles = json.loads((ROOT/'datasets/sprint23_article_audit.json').read_text())['articles']
        sample = next(a for a in articles if not a['full_article_read'])
        for status in ['verified', 'corrected']:
            with self.assertRaises(ValueError):
                validate_article_verdict(dict(sample, final_status=status))
        whole = next(a for a in articles if a['full_article_read'])
        validate_article_verdict(whole)
        self.assertEqual(whole['article'], 'syntheses/environmental-impact-review.md')

    def test_visual_label_requires_explicit_evidence_not_guessed_number(self):
        records = json.loads((ROOT/'datasets/sprint23_source_extracts.json').read_text())['records']
        visual = next(r for r in records if r['record_id']=='s23-bap-baikal-figure')
        validate_record(visual)
        with self.assertRaises(ValueError):
            validate_record(dict(visual, visual_evidence=None))
        wrong = deepcopy(visual)
        wrong['visual_evidence']['printed_label'] = '0,29'
        with self.assertRaises(ValueError):
            validate_record(wrong)
        ordinary = next(r for r in records if not r['visual_evidence'])
        with self.assertRaises(ValueError):
            validate_record(dict(ordinary, value_original='999999.123', value_numeric='999999.123'))
