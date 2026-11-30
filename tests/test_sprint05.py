import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import build_sprint05_analysis as analysis
from scripts.check_sprint05_conflicts import validate


class Sprint05Tests(unittest.TestCase):
    def test_conflicts_retain_every_old_version(self):
        result = validate()
        self.assertEqual(result["statuses"],
                         {"RESOLVED": 4, "PARTIALLY_RESOLVED": 3, "UNRESOLVED": 5})
        self.assertGreater(result["visual_transcriptions"], 0)

    def test_exact_mann_kendall_and_slopes(self):
        self.assertEqual(analysis.kendall_exact([1, 3, 5]), (1, 1/3))
        self.assertEqual(analysis.kendall_exact([5, 3, 1]), (-1, 1/3))
        self.assertEqual(analysis.kendall_exact([2, 3, 1]), (-1/3, 1))
        with self.assertRaises(ValueError):
            analysis.kendall_exact([1, 1, 3])
        self.assertEqual(analysis.slopes([2020, 2021, 2023], [8, 10, 14]), (2, 2))

    def test_analysis_has_source_provenance_and_conservative_statistical_gates(self):
        series = {s.key:s for s in analysis.series_inventory()}
        t = series["thermal-total"]
        self.assertEqual(len(t.points), 10)
        self.assertEqual([p["label"] for p in t.points], [str(y) for y in range(2015, 2025)])
        self.assertEqual(t.points[-1]["value"], "244,681")
        self.assertEqual(t.points[-1]["original_unit"], "тыс. тонн")
        self.assertNotIn("2021", [p["label"] for p in series["fleet-confirmed"].points])
        self.assertEqual({p["value"] for p in series["fleet-2021-variants"].points}, {"293", "393"})
        self.assertEqual(analysis.summarize(series["bpt-discharge"])["nominal_p"], "")
        self.assertEqual(analysis.summarize(series["lake-4-1"])["sen_per_year"], "")
        self.assertNotEqual(analysis.summarize(t)["nominal_p"], "")
        cached = {}
        for study in series.values():
            for p in study.points:
                file = p["dataset"]
                if file not in cached:
                    with (analysis.ROOT/"datasets"/file).open(encoding="utf-8", newline="") as stream:
                        cached[file] = list(csv.DictReader(stream))
                original = cached[file][p["input_row"]-1]
                self.assertEqual(p["value"], original[p["value_field"]])
                self.assertEqual(p["source_id"], original["source_id"])
                self.assertEqual(p["source_sha256"], original["source_sha256"])
                if p["record_id"]:
                    self.assertEqual(p["record_id"], original["record_id"])

    def test_rebuild_and_bounds(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            analysis.build(output=root)
            for p in root.iterdir():
                self.assertEqual(p.read_bytes(), (analysis.ROOT/"datasets"/p.name).read_bytes(), p.name)
        findings = list(analysis.bounded_cell_checks(analysis.ROOT))
        self.assertEqual([(r["station"],r["depth"],r["substance"],r["value"]) for r in findings],
                         [("т.33","250 м","∑ГХЦГ","121,9")])
