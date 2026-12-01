import copy
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from baikal import knowledge
from baikal.core import atomic_json
from scripts.build_sprint11_coverage import ROOT, build, contains_numeric_value, duplicate_sections, note_status


class Sprint11Coverage(unittest.TestCase):
    def test_snow_ranges_keep_media_and_page_continuation_separate(self):
        data = json.loads((ROOT / "datasets/sprint11_source_extracts.json").read_text())
        rows = data["snow_ranges"]
        self.assertEqual(len(rows), 55)
        iron = next(r for r in rows if r["territory"].startswith("Участок") and r["indicator"] == "Соединения железа")
        self.assertEqual((iron["physical_page"], iron["continuation_page"]), (150, 151))
        self.assertIn("100,78", iron["continuation_quote"])
        phenols = next(r for r in rows if r["indicator"] == "Фенолы")
        self.assertEqual(phenols["unit_original"], "мг/дм³")
        self.assertEqual(iron["unit_original"], "г/км²·сутки")
        self.assertTrue(any(r["min_original"] == "0,00" for r in rows))

    def test_numeric_substrings_are_not_evidence_for_other_values(self):
        self.assertFalse(contains_numeric_value("PDF167", "16"))
        self.assertFalse(contains_numeric_value("190,9*Е-5 Бк/м³", "0,9"))
        self.assertTrue(contains_numeric_value("Среднее 0,9 Бк/м²·сутки", "0,9"))
        data = json.loads((ROOT / "datasets/sprint11_source_extracts.json").read_text())
        khilok = next(r for r in data["prose_records"] if r["document_year"] == 2022 and r["territory"] == "Хилок")
        self.assertIn("станции Хилок", khilok["exact_source_quote"])

    def test_build_is_byte_reproducible_and_values_keep_missing_cells(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)
            stats = build(ROOT, output)
            self.assertEqual(stats["snow_republication_checks"], 32)
            for path in output.glob("*.csv"):
                self.assertEqual(path.read_bytes(), (ROOT / "datasets" / path.name).read_bytes(), path.name)
            with (output / "sprint11_table_transcription.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len({r["record_id"] for r in rows}), len(rows))
            missing = next(r for r in rows if r["document_year"] == "2015"
                           and r["indicator"] == "МЭД" and r["statistic"] == "min"
                           and r["territory"].startswith("Иркутская"))
            self.assertEqual(missing["second_value_original"], "")
            disputed = next(r for r in rows if r["document_year"] == "2016"
                            and r["indicator"] == "Радиоактивные аэрозоли")
            self.assertEqual((disputed["first_value_original"], disputed["published_change_percent"]), ("136,2", "27"))

    def test_shared_pages_are_not_duplicate_sections(self):
        sections = json.loads((ROOT / "config/sprint11_verified_sections.json").read_text())["sections"]
        self.assertEqual(duplicate_sections(sections), [])
        self.assertTrue(duplicate_sections(sections + [copy.deepcopy(sections[0])]))
        snow = next(s for s in sections if s["year"] == 2024 and s["section_id"] == "1.2.7")
        climate = next(s for s in sections if s["year"] == 2024 and s["section_id"] == "1.2.8")
        self.assertEqual(snow["end_pdf_page"], climate["start_pdf_page"])

    def test_interval_overlap_does_not_promote_note(self):
        sections = json.loads((ROOT / "config/sprint11_verified_sections.json").read_text())["sections"]
        section = sections[0]
        note = dict(path="another-note.md", pages=list(range(section["start_pdf_page"], section["end_pdf_page"]+1)))
        self.assertEqual(note_status(note, sections)[0], "uncertain")
        note["path"] = section["note_path"]
        note["reviewed_section"] = dict(number=section["section_id"], start_page=section["start_pdf_page"], end_page=section["end_pdf_page"]+1)
        self.assertEqual(note_status(note, sections)[0], "uncertain")

    def test_manual_boundary_is_kept_when_machine_heading_is_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            atomic_json(root / "config/sources.json", {"sources": [dict(id="fixture", sha256="a"*64, report_year=2024, pages=3)]})
            atomic_json(root / "datasets/corpus_inventory.json", {"documents": [], "sections": []})
            atomic_json(root / "datasets/knowledge_notes.json", {"notes": [dict(
                path="notes/fixture/n.md", source_id="fixture", report_year=2024, title="Checked section",
                section="1.2.9 Radiation", pages=[2, 3], articles=[], themes=[], territories=[], indicators=[],
                reviewed_section=dict(number="1.2.9", start_page=2, end_page=3,
                                      start_marker="After prior section", end_marker="End of conclusions"))]})
            knowledge.build(root)
            with (root / "datasets/coverage_matrix.csv").open() as stream:
                rows = list(csv.DictReader(stream))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["coverage"], "reviewed_note_section")
            self.assertEqual(rows[0]["candidate_end_page"], "3")

    def test_previous_observations_archives_and_human_notes_are_preserved(self):
        baseline = json.loads((ROOT / "config/sprint11_preservation.json").read_text())
        for mapping in (baseline["archives"], baseline["protected_files"]):
            for rel, expected in mapping.items():
                self.assertEqual(hashlib.sha256((ROOT / rel).read_bytes()).hexdigest(), expected, rel)
        for rel, expected in baseline["human_notes"].items():
            body = (ROOT / rel).read_bytes().partition(b"<!-- HUMAN NOTES -->")[2]
            self.assertEqual(hashlib.sha256(body).hexdigest(), expected, rel)


if __name__ == "__main__":
    unittest.main()
