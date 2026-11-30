import csv
from pathlib import Path
import tempfile
import unittest

from scripts.build_environmental_governance import OUTPUTS, ROOT, build


class EnvironmentalGovernance(unittest.TestCase):
    def test_rebuild_matches_and_derivations_preserve_reporting_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            build(ROOT, folder, None)
            for filename in OUTPUTS.values():
                self.assertEqual((folder / filename).read_bytes(),
                                 (ROOT / "datasets" / filename).read_bytes(), filename)
            with (folder / OUTPUTS["rates"]).open(encoding="utf-8") as stream:
                rates = list(csv.DictReader(stream))
            self.assertEqual({int(row["year"]) for row in rates}, set(range(2015, 2025)))
            hit_rate = next(row for row in rates if row["year"] == "2024"
                            and row["indicator"] == "Доля проверок с правонарушениями")
            self.assertEqual((hit_rate["numerator"], hit_rate["denominator"], hit_rate["value"]),
                             ("78", "96", "81.25"))
            with (folder / OUTPUTS["enforcement"]).open(encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            oopt = [row for row in rows if row["category"] == "Федеральный надзор ООПТ"
                    and row["indicator"] == "Возмещённый ущерб"]
            self.assertEqual({row["territory"] for row in oopt},
                             {"ЦЭЗ БПТ", "Республика Бурятия", "Забайкальский край"})
