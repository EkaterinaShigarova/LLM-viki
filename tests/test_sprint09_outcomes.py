import csv
from pathlib import Path
import tempfile
import unittest

from scripts.build_sprint09_outcomes import GROUPS, ROOT, build


class Sprint09Outcomes(unittest.TestCase):
    def test_rebuild_keeps_stage_and_measurement_scopes(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            build(ROOT, folder)
            for name in [*GROUPS.values(), "sector_changes", "source_inventory"]:
                filename = f"sprint09_{name}.csv"
                self.assertEqual((folder / filename).read_bytes(),
                                 (ROOT / "datasets" / filename).read_bytes(), filename)
            with (folder / "sprint09_object_timeline.csv").open(encoding="utf-8") as stream:
                timeline = list(csv.DictReader(stream))
            for obj in ("khilok", "zhipkhegen", "tarbagatay"):
                stages = {row["stage"] for row in timeline if row["object_id"] == obj}
                self.assertIn("commissioning_planned", stages)
                self.assertNotIn("commissioning_reported", stages)
            with (folder / "sprint09_sector_changes.csv").open(encoding="utf-8") as stream:
                rows = list(csv.DictReader(stream))
            cod = next(row for row in rows if row["object_id"] == "irkutsk-housing-sector"
                       and row["indicator"] == "ХПК")
            self.assertEqual((cod["unit"], cod["percent_change"]), ("т/год", "345.91"))
