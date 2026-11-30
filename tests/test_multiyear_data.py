from collections import Counter
from decimal import Decimal
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from baikal.updates import archive_article
from scripts.build_multiyear_data import (
    AUXILIARY, MISSING, OUTPUTS, ROOT, STATUS, build, build_records, convert,
    decimal, load, stable_id,
)


class MultiYearDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.datasets = ROOT / "datasets"
        cls.sources = {s["id"]: s for s in load(ROOT / "config/sources.json")["sources"]}
        cls.rules = load(ROOT / "config/multiyear_unit_rules.json")
        cls.schema = load(ROOT / "config/multiyear_data_schema.json")
        cls.partitions = {kind: load(cls.datasets / path) for kind, path in OUTPUTS.items()}
        cls.rows = [row for partition in cls.partitions.values() for row in partition]
        cls.by_id = {row["record_id"]: row for row in cls.rows}
        cls.lineage = load(cls.datasets / "record_lineage.json")["records"]

    def test_identity_and_partition(self):
        self.assertEqual(len(self.by_id), len(self.rows))
        self.assertEqual(self.by_id.keys(), self.lineage.keys())
        for kind, rows in self.partitions.items():
            self.assertTrue(rows, kind)
            for row in rows:
                self.assertEqual(set(row), set(self.schema["fields"]))
                self.assertRegex(row["record_id"], r"^bkl-[0-9a-f]{24}$")
                self.assertEqual(row["data_type"], kind)
                if row["confidence"] == "approximate_plot_reading":
                    self.assertEqual(kind, "estimate")
        self.assertEqual(stable_id("test-", {"a": 1, "b": "4"}),
                         stable_id("test-", {"b": "4", "a": 1}))
        self.assertNotEqual(stable_id("test-", ["5"]), stable_id("test-", ["6"]))

    def test_source_identity_and_physical_page(self):
        wiki_pages = {sid: (ROOT / "wiki/sources" / (sid + ".md")).read_text()
                      for sid in self.sources}
        for row in self.rows:
            source = self.sources[row["source_id"]]
            self.assertEqual(row["source_sha256"], source["sha256"], row["record_id"])
            self.assertEqual(int(row["report_year"]), source["report_year"])
            self.assertTrue(1 <= int(row["physical_page"]) <= source["pages"])
            page_id = f'page-{row["physical_page"]}'
            self.assertIn(f'id="{page_id}"', wiki_pages[source["id"]])
            self.assertEqual(row["source_link"], f'wiki/sources/{source["id"]}.md#{page_id}')
            if row["observation_year"]:
                self.assertTrue(2015 <= int(row["observation_year"]) <= 2025)
                self.assertFalse(row["period_start"] or row["period_end"])
            else:
                self.assertTrue(2015 <= int(row["period_start"]) <= int(row["period_end"]) <= 2025)

    def test_lineage_resolves_every_original_number(self):
        inputs = {}
        for record_id, links in self.lineage.items():
            for link in links:
                dataset = link["dataset"]
                if dataset not in inputs:
                    inputs[dataset] = load(self.datasets / dataset)
                cell = inputs[dataset]
                if dataset.endswith(".csv"):
                    cell = cell[int(link["locator"]) - 1]
                else:
                    for token in link["locator"].strip("/").split("/"):
                        cell = (cell[int(token)] if isinstance(cell, list)
                                else cell[token.replace("~1", "/").replace("~0", "~")])
                if link["column"]:
                    cell = cell[link["column"]]
                self.assertEqual(str(cell), link["source_value"], link)
            self.assertEqual(links[0]["source_value"], self.by_id[record_id]["value_original"])

    def test_original_units_and_normalization(self):
        conversions = Counter()
        for row in self.rows:
            self.assertTrue(row["unit_original"])
            self.assertTrue(row["indicator_original"])
            self.assertNotIn(row["value_original"].strip().casefold(), MISSING)
            if row["value_normalized"]:
                self.assertFalse(row["qualifier"])
                value = decimal(row["value_original"])
                self.assertIsNotNone(value)
                factor = Decimal(row["conversion_factor"])
                self.assertEqual(decimal(row["value_normalized"]), value * factor)
                self.assertTrue(row["conversion_formula"] and row["conversion_basis"])
                if row["unit_original"] == "пг/дм³ × 0,1":
                    self.assertEqual((row["physical_page"], row["table_or_figure"]), ("170", "4.10"))
                    self.assertEqual(factor, Decimal(10))
                else:
                    rule = self.rules[row["unit_original"]]
                    self.assertEqual((row["unit_normalized"], row["conversion_factor"]),
                                     (rule["target"], rule["factor"]))
                conversions[row["unit_original"]] += 1
        self.assertGreater(conversions["пг/дм³ × 0,1"], 0)
        for value in ("", "—", "<0,1", "7–8"):
            self.assertEqual(convert(value, "мг/дм³", self.rules), ("", "", ""))
        self.assertEqual(convert("0", "мг/дм³", self.rules), ("0", "мг/л", "1"))
        self.assertEqual(convert("1,2300", "мг/дм³", self.rules), ("1.2300", "мг/л", "1"))

    def test_duplicate_detection_and_missing_value_admission(self):
        selected = next(row for row in load(self.datasets / "anthropogenic_pressure_2023_series.csv")
                        if row["observation_year"] == "2021")
        key = "anthropogenic_pressure_2023_series.csv"
        same = dict(selected)
        missing = dict(selected, value_as_printed="—")
        source_inputs = {key: [selected, same, missing]}
        records, links, excluded = build_records(source_inputs, self.sources, self.rules, self.schema, ROOT)
        self.assertEqual(len(records), 1)
        self.assertEqual(len(next(iter(links.values()))), 2)
        self.assertEqual(excluded[key]["missing_or_non_scalar"], 1)
        independent, _, _ = build_records({key: [same]}, self.sources, self.rules, self.schema, ROOT)
        self.assertEqual(records.keys(), independent.keys())

    def test_comparability_and_conflicts(self):
        comparisons = load(self.datasets / "multiyear_comparability.csv")
        self.assertEqual({r["status"] for r in comparisons}, STATUS)
        self.assertEqual(len({r["comparison_id"] for r in comparisons}), len(comparisons))
        for pair in comparisons:
            self.assertTrue(pair["reason"])
            for side in ("left", "right"):
                source = self.sources[pair[f"{side}_source_id"]]
                self.assertEqual(source["sha256"], pair[f"{side}_sha256"])
                self.assertTrue(1 <= int(pair[f"{side}_page"]) <= source["pages"])
            if not pair["left_record_id"]:
                self.assertIn(pair["decision_origin"], {"soz_cross_year_comparability.csv",
                                                        "anthropogenic_pressure_2023_comparability.csv"})
                continue
            left, right = (self.by_id[pair[f"{side}_record_id"]] for side in ("left", "right"))
            self.assertLess(int(left["observation_year"]), int(right["observation_year"]))
            for attr in ("indicator_canonical", "unit_original", "region", "municipality",
                         "station", "statistic"):
                self.assertEqual(left[attr], right[attr])
            for criterion in ("definition", "unit", "territory", "stations_or_objects", "method",
                              "period", "statistic", "sample", "calculation", "normative_change"):
                self.assertTrue(pair[criterion])
        for conflict in load(self.datasets / "multiyear_conflicts.csv"):
            for side in ("left", "right"):
                self.assertLessEqual(int(conflict[f"{side}_page"]),
                                     self.sources[conflict[f"{side}_source_id"]]["pages"])
            self.assertTrue(conflict["next_step"])

    def test_discharge_projection_preserves_nested_scopes_and_known_repeats(self):
        rows = self.partitions["activity_statistic"]
        totals = {r["observation_year"]: r for r in rows if r["comparability_group"] == "bpt-water-total"
                  and r["physical_page"] == "245"}
        self.assertEqual(set(totals), {str(y) for y in range(2015, 2024)})
        self.assertEqual(totals["2015"]["value_original"], "885,02")
        self.assertEqual(totals["2023"]["value_original"], "1155,70")
        self.assertFalse(any(r["comparability_group"].startswith("discharge-") for r in rows))
        basin_columns = [r for r in rows if r["physical_page"] == "245"
                         and r["observation_year"] == "2023" and r["sector"] == "water_use_and_discharge"]
        self.assertEqual(len(basin_columns), 12)
        self.assertEqual({r["printed_page"] for r in basin_columns}, {"243"})

    def test_rebuild_matches_committed_artifacts(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)
            build(ROOT, output)
            outputs = AUXILIARY | set(OUTPUTS.values())
            self.assertEqual({file.name for file in output.iterdir()}, outputs)
            for name in outputs:
                with self.subTest(artifact=name):
                    self.assertEqual((output / name).read_bytes(), (self.datasets / name).read_bytes())

    def test_article_archive_retains_complete_previous_version_and_human_bytes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            article = "syntheses/example.md"
            path = root / "wiki" / article
            path.parent.mkdir(parents=True)
            human = "<!-- HUMAN NOTES -->\r\nСохраняем два пробела  \r\n".encode()
            prior = b"# Research\r\n\r\nPrior evidence.\r\n\r\n" + human
            path.write_bytes(prior)
            archived = archive_article(root, article)
            self.assertEqual(archive_article(root, article), archived)
            path.write_bytes(b"# Research\n\nNew evidence.\n\n" + human)
            self.assertEqual((root / archived["path"]).read_bytes(), prior)
            self.assertEqual(archived["sha256"], hashlib.sha256(prior).hexdigest())
            self.assertTrue(path.read_bytes().endswith(human))
