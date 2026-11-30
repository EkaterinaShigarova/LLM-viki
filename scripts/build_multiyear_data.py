"""Build source-traceable views of the existing Baikal datasets using only the stdlib."""
import argparse
from collections import Counter, defaultdict
import csv
from decimal import Decimal
import hashlib
from itertools import pairwise
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = {
    "environmental_measurement": "multiyear_environmental_records.csv",
    "activity_statistic": "multiyear_activity_statistics.csv",
    "social_statistic": "multiyear_social_statistics.csv",
    "estimate": "multiyear_estimates.csv",
}
AUXILIARY = {"indicator_dictionary.csv", "region_dictionary.csv", "record_lineage.json",
             "unit_conversion_registry.json", "multiyear_dataset_registry.json",
             "multiyear_comparability.csv", "multiyear_conflicts.csv"}
NUMBER = re.compile(r"[+-]?\d+(?:[.,]\d+)?")
YEAR = re.compile(r"(?:19|20)\d{2}")
WINDOW = re.compile(r"((?:19|20)\d{2})\s*[–—-]\s*((?:19|20)\d{2})")
MISSING = {"", "-", "–", "—", "*", "н.д.", "н/д", "nan", "нет данных"}
STATUS = {"comparable", "partially_comparable", "not_comparable"}

# The schema is a data contract. Source-specific mappings are intentionally explicit.
PROFILES = {
    "observations.json": ("legacy", "existing_observations"),
    "source_facts.json": ("fact_cards", "reviewed_source_facts"),
    "air_emissions_2020_2024.csv": ("activity_statistic", "stationary_emissions"),
    "anthropogenic_pressure_2023_series.csv": ("activity_statistic", "sector_statistics"),
    "drinking_water_quality_2023.csv": ("social_statistic", "sanitary_surveillance"),
    "environmental_violations_2023.csv": ("social_statistic", "environmental_enforcement"),
    "fishery_2023.csv": ("fishery", "fishery_and_reproduction"),
    "fishery_catch_2024_source_tables.csv": ("activity_statistic", "fishery_and_reproduction"),
    "hunting_harvest_2023.csv": ("activity_statistic", "hunting_harvest"),
    "hunting_population_2023.csv": ("estimate", "hunting_population"),
    "omul_catch_limits.csv": ("omul", "omul_fishery"),
    "omul_larval_drift_periods.csv": ("estimate", "omul_larval_drift"),
    "selenga_kabansk_2023_2024.csv": ("kabansk", "river_water"),
    "selenga_tributary_maxima_2024.csv": ("environmental_measurement", "river_water"),
    "sediment_pau_bp_2025.csv": ("sediment", "sediment"),
    "hydrology_levels_2024.csv": ("levels", "hydrology"),
    "precipitation_snow2023_table_1_2_7_1.csv": ("deposition", "snow_deposition"),
    "radiation2023_messages.csv": ("radiation", "radiation"),
    "climate2023_temperature_messages.csv": ("environmental_measurement", "air_temperature"),
    "air2018_source_messages.json": ("air", "ambient_air"),
    "air2020_source_messages.csv": ("air", "ambient_air"),
    "air2023_source_messages.csv": ("air", "ambient_air"),
    "air2023_high_pollution_events.csv": ("events", "ambient_air"),
    "air2023_table_1_2_6_1.csv": ("ambient_table", "ambient_air"),
    "forest_resources_2024_source_tables.csv": ("forestry", "forestry"),
    "forest_fire_harvest_2013_2019.csv": ("activity_statistic", "forestry"),
    "anthropogenic_pressure_2023_tables.json": ("sector_grid", "sector_statistics"),
}
AIR_UNITS = {"доля указанной ПДК", "ПДК (как обозначено в источнике)"}
GROUPS = {
    "thermal-total": ("comparable", "The same BEC reporting scope and tabulated aggregate."),
    "fleet": ("comparable", "The same Russian Classification Society register and reported vessel classes."),
    "bpt-water-total": ("partially_comparable", "BPT totals from one table; continuity of respondents is not documented."),
    "bpt-water-regions": ("partially_comparable", "Same BPT regional subset; continuity of respondents is not documented."),
    "city-wastewater-volume": ("partially_comparable", "Same city, reported annual volume and water category; respondent continuity is undocumented."),
    "fish-landings": ("partially_comparable", "Published catch statistics; the 2017 omul restrictions change the series context."),
    "kabansk": ("partially_comparable", "Same named river site and printed statistic; sample sizes and annual aggregation are unspecified."),
    "tourism": ("partially_comparable", "Regional series; the source flags a statistical methodology change and some table/prose conflicts."),
    "bap-4.28": ("partially_comparable", "Same stations and units in one figure; table 4.9 differs for two 2025 means."),
}
LEGACY_ALIASES = {"Всего загрязняющих веществ": "валовые выбросы всех веществ"}


def first(row, *keys):
    for key in keys:
        value = row.get(key)
        if value is not None and str(value).strip():
            return str(value)
    return ""


def compact(value):
    return " ".join(value.split())


def decimal(value):
    literal = value.strip().replace("−", "-").replace("\u00a0", "").replace(" ", "")
    return Decimal(literal.replace(",", ".")) if NUMBER.fullmatch(literal) else None


def stable_id(prefix, value):
    payload = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return prefix + hashlib.sha256(payload.encode()).hexdigest()[:24]


def load(path):
    with path.open(encoding="utf-8-sig") as stream:
        if path.suffix == ".json":
            return json.load(stream)
        reader = csv.DictReader(stream, strict=True)
        fields = reader.fieldnames
        if not fields or len(fields) != len(set(fields)):
            raise ValueError(f"Invalid CSV header: {path}")
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError(f"Ragged CSV: {path}")
        return rows


def write_csv(path, rows, fields):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def objects(value):
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from objects(item)
    elif isinstance(value, list):
        for item in value:
            yield from objects(item)


def audit(inputs, sources):
    registry = {}
    for filename, data in inputs.items():
        rows = data if isinstance(data, list) else None
        all_objects = rows if rows is not None else list(objects(data))
        fields = Counter()
        years, units, locations, indicators, kinds = set(), set(), set(), set(), set()
        valid, bad = 0, 0
        for row in all_objects:
            if not isinstance(row, dict):
                continue
            fields.update(row.keys())
            for key, item in row.items():
                if not isinstance(item, (int, str, float)) or isinstance(item, bool) or item == "":
                    continue
                key = key.lower()
                if key in {"observation_year", "year", "observation_year_previous", "observation_year_current",
                           "period_start", "period_end", "observation_period", "sampling_period", "order_year"}:
                    years.update(YEAR.findall(str(item)))
                if key.startswith("unit") or key == "unit_as_printed":
                    units.add(compact(str(item)))
                if key in {"location", "locality_as_stated", "territory", "territory_printed", "region", "station",
                           "municipality", "territory_as_stated", "city_or_group", "river", "area_literal"}:
                    locations.add(compact(str(item)))
                if key in {"indicator", "indicator_literal", "metric", "quantity_kind", "substance", "pollutant",
                           "pollutant_as_stated", "species", "row_stub"}:
                    indicators.add(compact(str(item)))
                if key in {"message_kind", "record_kind", "kind", "statistic", "confidence", "data_type", "category"}:
                    kinds.add(compact(str(item)))
            sid = first(row, "source_id")
            page = first(row, "physical_page", "pdf_page", "page")
            if sid and page.isdigit():
                source = sources.get(sid)
                dg = first(row, "source_sha256", "sha256")
                if source and 1 <= int(page) <= source["pages"] and (not dg or dg == source["sha256"]):
                    valid += 1
                else:
                    bad += 1
        row_hashes = Counter(stable_id("", row) for row in rows or [])
        if filename.endswith("_cells.csv"):
            kind = "original_table_grid"
        elif "comparability" in filename:
            kind = "comparability_decisions"
        elif filename in PROFILES or filename.startswith("soz_") and filename.endswith(".csv"):
            kind = "typed_source_records"
        elif filename.endswith(".csv"):
            kind = "source_export_or_coverage"
        else:
            kind = "research_registry_or_nested_source_export"
        registry[filename] = {
            "kind": kind, "rows": len(rows) if rows is not None else None,
            "top_level_collections": {k: len(v) for k, v in data.items() if isinstance(v, (list, dict))}
            if isinstance(data, dict) else {},
            "nested_objects": len(all_objects) if rows is None else None,
            "columns_or_keys": dict(sorted(fields.items())),
            "observation_year_labels_found": sorted(years),
            "units": sorted(units), "locations": sorted(locations),
            "indicators_or_row_labels": sorted(indicators), "record_kinds": sorted(kinds),
            "bounded_source_page_references": valid, "invalid_source_page_references": bad,
            "exact_duplicate_rows_within_file": sum(n-1 for n in row_hashes.values()),
            "comparison_policy": "Use explicit comparability decisions for a defined series. Inventory membership grants no comparability.",
        }
    relations = {
        "observations.csv": ["observations.json"],
        "anthropogenic_pressure_2023_tables.json": sorted(k for k in inputs if k.endswith("_2023_cells.csv")),
        "anthropogenic_pressure_2023_series.csv": ["anthropogenic_pressure_2023_tables.json"],
        "drinking_water_quality_2023.csv": ["drinking_water_quality_2023_cells.csv"],
        "environmental_violations_2023.csv": ["environmental_violations_2023_cells.csv"],
        "hunting_harvest_2023.csv": ["hunting_resources_2023_cells.csv"],
        "hunting_population_2023.csv": ["hunting_resources_2023_cells.csv"],
        "air2023_table_1_2_6_1.json": ["air2023_table_1_2_6_1.csv"],
        "precipitation_snow2023_table_1_2_7_1.json": ["precipitation_snow2023_table_1_2_7_1.csv"],
    }
    for name, peer in relations.items():
        if name in registry:
            registry[name]["overlapping_representations"] = [p for p in peer if p in registry]
    return registry


def request(value_key, **overrides):
    """Declare one scalar projection and its exact input column."""
    return (value_key, overrides)


def projections(profile, row):
    obs = first(row, "observation_year", "year", "observation_period")
    unit = first(row, "unit", "unit_printed", "unit_as_printed", "unit_override")
    statistic = first(row, "statistic", "statistic_as_stated", "value_kind")
    indicator = first(row, "indicator", "pollutant", "pollutant_as_stated", "substance", "species", "metric", "indicator_literal", "group", "category")
    area = first(row, "region", "territory", "territory_printed", "locality_as_stated", "location",
                 "territory_as_stated", "city_or_group", "river", "area_literal", "region_as_stated")
    kind = profile
    key = next((k for k in ("raw_value", "value_as_printed", "value_printed", "value_literal", "value", "raw_cell", "mean_printed")
                if first(row, k)), "value")
    if not indicator and "climate_norm_period" in row:
        indicator = "Температура воздуха · " + statistic
    options = dict(observation=obs, unit=unit, statistic=statistic, indicator=indicator, area=area, kind=kind)
    if profile == "legacy":
        kind = ("estimate" if "расчётная" in indicator else
                "activity_statistic" if "годовой вынос" not in indicator and
                (unit == "тыс. тонн" or "добыча" in indicator) else "environmental_measurement")
        if "годовой вынос" in indicator or "годовой объём" in indicator:
            kind = "estimate"
        options.update(kind=kind, statistic=first(row, "method"))
    elif profile == "fishery":
        options["kind"] = "estimate" if "оценки" in statistic else "activity_statistic"
        options["indicator"] = f"{indicator} — {statistic}"
    elif profile == "omul":
        return [request("quota", **dict(options, kind="activity_statistic", indicator="Омуль — утверждённый лимит", statistic="лимит")),
                request("registered_catch", **dict(options, kind="activity_statistic", indicator="Омуль — учтённый вылов", statistic="учтённый вылов"))]
    elif profile == "kabansk":
        return [request(f"{stat}_{period}", **dict(options, kind="environmental_measurement",
                    observation=first(row, f"observation_year_{period}"), statistic=stat))
                for period in ("previous", "current") for stat in ("min", "max", "mean")]
    elif profile == "deposition":
        return [request(f"value_{year}", **dict(options, kind="environmental_measurement", observation=str(year),
                     statistic="удельное выпадение по таблице")) for year in (2022, 2023)]
    elif profile == "sediment":
        return [request(stat, **dict(options, kind="environmental_measurement", statistic=stat))
                for stat in ("minimum", "maximum", "mean")]
    elif profile == "levels":
        return [request("max_m_literal", **dict(options, kind="environmental_measurement", unit="м",
                          statistic="максимум · " + statistic, indicator="Уровень воды ТО")),
                request("min_m_literal", **dict(options, kind="environmental_measurement", unit="м",
                          statistic="минимум · " + statistic, indicator="Уровень воды ТО"))]
    elif profile == "events":
        return [request("concentration_mg_m3", **dict(options, kind="environmental_measurement", unit="мг/м³",
                          statistic="концентрация эпизода", observation=first(row, "date_as_printed")))]
    elif profile == "ambient_table":
        if not unit:
            return []
        return [request("annual_mean_absolute", **dict(options, kind="environmental_measurement", statistic="годовое среднее", observation="2023"))]
    elif profile == "air":
        options["kind"] = "estimate" if row.get("record_kind") in {"norm_multiple", "comparison_factor"} or unit in AIR_UNITS else "environmental_measurement"
        if not unit and row.get("record_kind") == "norm_multiple":
            options["unit"] = "кратность норматива"
    elif profile == "radiation":
        options["kind"] = "social_statistic" if any(x in statistic for x in ("число", "численность")) else "environmental_measurement"
    elif profile == "forestry":
        options["kind"] = "estimate" if "расчёт" in indicator.casefold() else "activity_statistic"
    elif profile == "fact_cards":
        options["kind"] = row["_kind"]
    elif profile == "hydrobio":
        options["kind"] = "environmental_measurement"
        options["area"] = area or first(row, "_site")
        if organism := first(row, "group"):
            options["indicator"] = f"{organism} · {indicator}" if organism != indicator else indicator
        for mean_field in ("mean_printed", "raw_mean_cell"):
            if first(row, mean_field):
                return [request(mean_field, **dict(options, statistic="среднее по ячейке"))]
        if first(row, "scope") == "Площадь зоны загрязнения":
            options.update(kind="estimate", indicator=f"Площадь зоны загрязнения · {indicator}",
                           statistic="оценка площади по критерию таблицы")
    elif profile == "soz":
        options["kind"] = ("estimate" if row.get("confidence") == "approximate_plot_reading"
                           or statistic in {"R²", "approx_share_reported", "author_estimated_winter_load",
                                            "min_reported_change_factor", "max_reported_change_factor",
                                            "max_reported_decrease_factor", "min_reported_event_multiple",
                                            "max_reported_event_multiple"} else "environmental_measurement")
    return [request(key, **options)]


def classification(filename):
    if filename in PROFILES:
        return PROFILES[filename]
    if re.fullmatch(r"soz_(?:2025_(?:air|water|sediments|soil|phytoplankton|graph_series)|historical_values)\.csv", filename):
        return "soz", "toxicants"
    if re.search(r"_hydrobiology_\d{4}", filename):
        return "hydrobio", "hydrobiology"
    if filename.startswith(("agricultural_land_", "land_categories_", "forest_land_categories_")):
        return "activity_statistic", "land_use"
    return None


def wastewater_cells(table):
    """Read the explicit territory and metric axes of tables 1.3.11.1–3."""
    fragment = table["fragment"]
    grid = table["grid"]
    if fragment in {"245-1", "246-1"}:
        regions = ("Иркутская область", "Иркутская область", "Республика Бурятия",
                   "Республика Бурятия", "Забайкальский край", "Всего по субъектам",
                   "Иркутская область", "Иркутская область", "Республика Бурятия",
                   "Республика Бурятия", "Забайкальский край", "БПТ")
        indicator, unit = grid[4][0].rsplit(", ", 1)
        for ri, row in enumerate(grid[5:], 5):
            for ci, region in enumerate(regions, 1):
                yield ri, ci, {
                    "indicator": indicator, "unit": unit, "observation_year": row[0],
                    "region": region, "scope": "БПТ" if ci >= 7 else "Субъект Российской Федерации",
                    "category": ("БЦБК, в том числе" if ci in {2, 8} else
                                 "Гусиноозерское, в том числе" if ci in {4, 10} else "итог"),
                    "series": ("bpt-water-total" if ci == 12 else
                               "bpt-water-regions" if ci in {7, 9, 11} else ""),
                }
    elif fragment == "246-2":
        regions = {"ИО": "Иркутская область", "РБ": "Республика Бурятия", "": "Пять городов по таблице"}
        for ri, row in enumerate(grid[3:], 3):
            for ci in range(3, len(row)):
                yield ri, ci, {
                    "indicator": "Объём сточных вод, содержащих загрязняющие вещества",
                    "unit": "млн м³", "observation_year": grid[1][ci], "region": regions[row[1]],
                    "municipality": row[0] if row[1] else "", "zone": row[2],
                    "series": "city-wastewater-volume",
                }
    elif fragment in {"246-3", "247-1"}:
        city = ""
        for ri, row in enumerate(grid[1:], 1):
            city = row[0] or city
            # Volume in column 2 repeats the city series in table 1.3.11.2.
            for ci in range(3, len(row)):
                yield ri, ci, {"indicator": grid[0][ci], "unit": "тонны",
                               "observation_year": row[1], "region": "Крупные города БПТ",
                               "municipality": city, "category": "масса вещества в сбросе"}


def sector_grid(data):
    """Project only independently identified table rows, not every numeric cell."""
    for table_index, table in enumerate(data["tables"]):
        fragment = table["fragment"]
        grid = table["grid"]
        for ri, ci, fields in wastewater_cells(table):
            value = grid[ri][ci]
            yield (f"/tables/{table_index}/grid/{ri}/{ci}",
                   {**fields, "value": value, "exact_source_quote": value,
                    "printed_page": int(table["physical_page"]) - 2, "table": table["table"],
                    "statistic": "опубликованный годовой агрегат", **data["source"],
                    "physical_page": table["physical_page"]},
                   "activity_statistic", "water_use_and_discharge")
        if fragment in {"234-1", "235-1"}:
            for ri, row in enumerate(grid[2:], 2):
                for ci in range(2, len(row)):
                    yield (f"/tables/{table_index}/grid/{ri}/{ci}",
                           {"indicator": row[0], "unit": row[1], "value": row[ci],
                            "observation_year": grid[1][ci], "statistic": "опубликованный годовой показатель",
                            "region": "Иркутская область" if ci < 10 else "Республика Бурятия",
                            "series": "tourism", "category": "региональный охват", **data["source"],
                            "physical_page": table["physical_page"], "table": table["table"],
                            "exact_source_quote": row[ci]},
                           "activity_statistic", "tourism")
        if fragment == "240-1":
            regions = ["Республика Бурятия", "Иркутская область", "Забайкальский край"]
            for ri, row in enumerate(grid[2:], 2):
                for ci in range(2, 10):
                    yield (f"/tables/{table_index}/grid/{ri}/{ci}",
                           {"indicator": "Численность населения", "unit": "тыс. чел.", "value": row[ci],
                            "observation_year": row[1], "statistic": "опубликованная численность",
                            "region": regions[(ci-2)//2] if ci<8 else ["Байкальский регион","БПТ в целом"][ci-8],
                            "category": grid[1][ci], **data["source"], "physical_page": table["physical_page"],
                            "table": table["table"], "exact_source_quote": row[ci]},
                           "social_statistic", "population")


def source_rows(filename, data, profile, sector):
    if profile == "sector_grid":
        yield from sector_grid(data)
        return
    if profile == "fact_cards":
        evidence = {r["id"]: r for r in data["evidence"]}
        for index, fact in enumerate(data["facts"]):
            period = fact.get("observation_period") or {}
            years = period.get("years", [])
            if not fact.get("unit_lexeme") or not fact.get("value_lexeme") or len(years) != 1:
                continue
            src = evidence[fact["support"]["evidence_id"]]
            kind = ("estimate" if "estimate" in fact["indicator"] else "activity_statistic"
                    if fact["indicator"] in {"received_water_mass", "received_oily_water_mass",
                                            "total_vehicle_stock", "passenger_car_ownership"}
                    else "environmental_measurement")
            yield f"/facts/{index}", {**src, **fact, "observation_year": years[0],
                  "unit": fact["unit_lexeme"], "raw_value": fact["value_lexeme"],
                  "quote": fact["support"]["quote"], "_kind": kind, "month": period.get("month")}, profile, sector
        return
    prefix = ""
    if isinstance(data, dict):
        data = data["messages"]
        prefix = "/messages"
    for index, row in enumerate(data, 1):
        if profile == "hydrobio":
            row = {**row, "_site": filename.split("_hydrobiology_")[0]}
        yield f"{prefix}/{index-1}" if filename.endswith(".json") else str(index), row, profile, sector


def convert(value, unit, rules):
    number = decimal(value)
    conversion = rules.get(unit)
    if not conversion or number is None:
        return "", "", ""
    scaled = number * Decimal(conversion["factor"])
    return format(scaled, "f"), conversion["target"], conversion["factor"]


def normalize_number(value):
    number = decimal(value)
    return value if number is None else format(number.normalize(), "f")


def dates(row, observation):
    text = observation or first(row, "observation_period", "sampling_period", "period_printed")
    start, end = first(row, "period_start"), first(row, "period_end")
    match = WINDOW.search(text)
    if match:
        start, end = match.groups()
    if start or end:
        if not (YEAR.fullmatch(start) and YEAR.fullmatch(end) and
                2015 <= int(start) <= int(end) <= 2025):
            return None
        return "", start, end
    years = YEAR.findall(text)
    if len(years) == 1 and 2015 <= int(years[0]) <= 2025:
        return years[0], "", ""
    return None


def build_records(inputs, sources, rules, schema, root):
    records = {}
    lineage = defaultdict(list)
    exclusions = defaultdict(Counter)
    wiki_pages = {sid: set(re.findall(r'id="page-(\d+)"', (root / "wiki" / "sources" / f"{sid}.md").read_text(encoding="utf-8"))) for sid in sources}
    for filename, data in inputs.items():
        cls = classification(filename)
        if not cls:
            continue
        for locator, row, profile, sector in source_rows(filename, data, *cls):
            if filename == "anthropogenic_pressure_2023_series.csv" and first(row, "series").startswith("discharge-"):
                exclusions[filename]["covered_by_full_source_grid"] += 1
                continue
            sid = first(row, "source_id")
            src = sources.get(sid)
            page = first(row, "physical_page", "pdf_page", "page")
            supplied_hash = first(row, "source_sha256", "sha256")
            if (not src or not page.isdigit() or not 1 <= int(page) <= src["pages"]
                    or supplied_hash != src["sha256"]
                    or first(row, "report_year") not in {"", str(src["report_year"])}):
                exclusions[filename]["source_identity_or_page"] += 1
                continue
            if page not in wiki_pages[sid]:
                exclusions[filename]["physical_page_link_missing"] += 1
                continue
            for key, p in projections(profile, row):
                v = first(row, key)
                number = decimal(v.lstrip("<>≤≥"))
                if v.casefold().strip() in MISSING or number is None:
                    exclusions[filename]["missing_or_non_scalar"] += 1
                    continue
                interval = dates(row, p["observation"])
                if interval is None:
                    exclusions[filename]["unresolved_or_out_of_scope_period"] += 1
                    continue
                if not p["unit"] or not p["indicator"] or not p["area"] or p["kind"] not in OUTPUTS:
                    exclusions[filename]["unresolved_meaning_unit_or_location"] += 1
                    continue
                if "purpose_unresolved" in p["statistic"]:
                    exclusions[filename]["unresolved_measure_definition"] += 1
                    continue
                year, start, end = interval
                indicator = compact(p["indicator"])
                original = p["indicator"]
                if sector == "toxicants":
                    matrix = first(row, "environmental_medium")
                    indicator = f"{matrix} · {indicator}" if matrix else indicator
                if sector == "stationary_emissions":
                    indicator = f"{indicator} · {first(row, 'process')}"
                if not p["statistic"]:
                    p["statistic"] = {
                        "stationary_emissions": "опубликованная годовая масса",
                        "land_use": "учётная площадь на отчётную дату",
                        "forestry": "опубликованное значение по категории лесного учёта",
                    }.get(sector, "")
                indicator = LEGACY_ALIASES.get(indicator, indicator)
                unit = p["unit"]
                qualifier = first(row, "qualifier", "value_qualifier") or (v[0] if v[0] in "<>≤≥" else "")
                confidence = first(row, "confidence", "review_status", "verification_status", "status") or "source_export"
                approx = confidence == "approximate_plot_reading" or qualifier in {"≈", "приблизительно"}
                kind = "estimate" if approx else p["kind"]
                group = first(row, "series")
                if profile == "kabansk":
                    group = "kabansk"
                if filename == "soz_2025_graph_series.csv" and row.get("figure_or_table") == "4.28":
                    group = "bap-4.28"
                if profile == "legacy" and row.get("comparability_approved") is True:
                    group = "legacy:" + row["comparability_group"]
                scope = {k: compact(str(row[k])) for k in (
                    "scope", "category", "selection", "depth", "depth_kind", "sampling_point", "period_printed",
                    "season_printed", "season_roman", "month", "dates", "date_as_printed", "reference_date",
                    "norm_as_stated", "matrix", "zone", "value_kind", "article_koap", "formula",
                    "start_time_as_printed", "end_time_as_printed", "source_cell", "group", "congener",
                    "forestry", "single_value_status")
                    if row.get(k)}
                # A value reused within the same same-page source locator is deduplicated only
                # if its documented observation dimensions and statistic agree exactly.
                table = first(row, "table_or_figure", "figure_or_table", "table", "source_table", "figure", "table_number")
                obs_period = first(row, "observation_period", "sampling_period", "period", "period_printed")
                method = first(row, "analytic_method", "sampling_method", "method")
                station = first(row, "station", "station_as_stated")
                muni = first(row, "municipality")
                r = dict(dataset_id=filename, source_id=sid, source_sha256=src["sha256"],
                         report_year=str(src["report_year"]), observation_year=year,
                         period_start=start, period_end=end, physical_page=page,
                         printed_page=first(row, "printed_page"), table_or_figure=table,
                         region=compact(p["area"]), municipality=muni, station=station,
                         sector=sector, indicator_original=original, indicator_canonical=indicator,
                         value_original=v, unit_original=unit, statistic=p["statistic"],
                         data_type=kind, qualifier=qualifier, confidence=confidence,
                         comparability_group=group,
                         notes=first(row, "limitations", "limitation", "comparability_note", "source_issue",
                                     "context_and_limitations", "qualification"),
                         method=method, observation_period=obs_period,
                         scope=json.dumps(scope, ensure_ascii=False, sort_keys=True),
                         source_link=f"wiki/sources/{sid}.md#page-{page}")
                quote = first(row, "exact_source_quote", "quote", "source_cell", "raw_cell", "raw_range_cell")
                r["exact_source_quote"] = quote
                r["evidence_kind"] = "retained_transcription" if quote else "source_export_field"
                r["value_normalized"], r["unit_normalized"], r["conversion_factor"] = (
                    convert(v, unit, rules) if not qualifier else ("", "", ""))
                r["conversion_formula"] = (
                    rules[unit]["formula"] if r["conversion_factor"] else "")
                r["conversion_basis"] = (
                    rules[unit]["basis"] if r["conversion_factor"] else "")
                if (filename == "soz_2025_water.csv" and page == "170" and table == "4.10"
                        and original == "∑ПХБ" and unit == "пг/дм³ × 0,1" and not qualifier):
                    rule = rules["4.10:pcb"]
                    scaled = number * Decimal(rule["factor"])
                    published = decimal(first(row, "normalized_value"))
                    if scaled != published:
                        raise ValueError("PCB scale diverges from verified source-specific conversion")
                    r.update(value_normalized=format(scaled, "f"), unit_normalized=rule["target"],
                             conversion_factor=rule["factor"], conversion_formula=rule["formula"],
                             conversion_basis=rule["basis"])
                coordinate = {k: str(row[k]) for k in ("cache_table", "cache_row", "cache_column",
                              "row_in_part", "part_index", "row_index") if row.get(k)}
                identity = {k: value for k, value in r.items() if k not in {
                    "dataset_id", "notes", "confidence", "comparability_group", "value_original",
                    "exact_source_quote", "evidence_kind", "source_link", "conversion_factor",
                    "conversion_formula", "conversion_basis", "unit_normalized", "value_normalized"}}
                identity["number"] = normalize_number(v)
                identity["coordinate"] = coordinate
                if profile == "sector_grid" or cls[0] == "sector_grid":
                    identity["coordinate"] = locator
                rec_id = stable_id("bkl-", identity)
                r["record_id"] = rec_id
                if set(r) != set(schema["fields"]):
                    raise ValueError(f"Record schema mismatch: {set(r) ^ set(schema['fields'])}")
                source_column = ("" if cls[0] == "sector_grid" else
                                 "value_lexeme" if profile == "fact_cards" else key)
                lineage[rec_id].append({"dataset": filename, "locator": locator, "column": source_column,
                                        "table_coordinates": coordinate,
                                        "source_value": v})
                records.setdefault(rec_id, r)
    return records, lineage, exclusions


def pair_row(left, right, group, decision, reasons):
    unit_same = left["unit_original"] == right["unit_original"]
    location_same = (left["region"], left["municipality"], left["station"]) == (
        right["region"], right["municipality"], right["station"])
    return {
        "comparison_id": stable_id("cmp-", [left["record_id"], right["record_id"], group]),
        "left_record_id": left["record_id"], "right_record_id": right["record_id"],
        "left_source_id": left["source_id"], "left_sha256": left["source_sha256"], "left_page": left["physical_page"],
        "right_source_id": right["source_id"], "right_sha256": right["source_sha256"], "right_page": right["physical_page"],
        "group": group, "status": decision, "reason": reasons,
        "definition": "same canonical indicator" if left["indicator_canonical"] == right["indicator_canonical"] else "different",
        "unit": "same printed unit" if unit_same else "different printed unit",
        "territory": "same published label" if location_same else "different published label",
        "stations_or_objects": left["station"] or left["municipality"] or "same published label; roster not independently verified",
        "method": left["method"] or "not independently established",
        "period": f"{left['observation_year']} / {right['observation_year']}",
        "statistic": "same label" if left["statistic"] == right["statistic"] else "different label",
        "sample": "primary sample roster not available in export",
        "calculation": "original published aggregates, no re-estimation",
        "normative_change": "no normative equivalence inferred",
        "decision_origin": "pair within curated source series",
        "input_row": "",
    }


def comparisons(inputs, records):
    groups = defaultdict(list)
    for r in records.values():
        group = r["comparability_group"]
        if (group in GROUPS or group.startswith("legacy:")) and r["observation_year"] and not r["qualifier"]:
            scope = json.loads(r["scope"])
            scope.pop("source_cell", None)
            dimensions = (group, r["indicator_canonical"], r["region"], r["municipality"], r["station"],
                          r["statistic"], r["unit_original"], r["table_or_figure"],
                          json.dumps(scope, sort_keys=True), r["method"])
            groups[dimensions].append(r)
    result = []
    for dim, items in groups.items():
        group = dim[0]
        if len({r["observation_year"] for r in items}) != len(items):
            continue
        status, reason = GROUPS.get(group, (
            "comparable", "The series was approved in the existing observations register. "
            "This comparison concerns the published aggregate.",
        ))
        for a, b in pairwise(sorted(items, key=lambda r: r["observation_year"])):
            result.append(pair_row(a, b, group, status, reason))
    for name in ("soz_cross_year_comparability.csv", "anthropogenic_pressure_2023_comparability.csv"):
        for index, row in enumerate(inputs[name], 1):
            status = first(row, "status", "comparability_status")
            if status not in STATUS:
                raise ValueError(f"Invalid comparability decision in {name}")
            result.append(dict.fromkeys(result[0], "") | {
                "comparison_id": stable_id("cmp-", [name, row]), "group": first(row, "comparison_id", "comparison"),
                "left_source_id": first(row, "left_source_id", "source_id"),
                "left_sha256": first(row, "left_source_sha256", "source_sha256"),
                "left_page": first(row, "left_physical_page", "first_page"),
                "right_source_id": first(row, "right_source_id", "comparison_source_id"),
                "right_sha256": first(row, "right_source_sha256", "comparison_source_sha256"),
                "right_page": first(row, "right_physical_page", "last_page"),
                "definition": first(row, "substance"), "territory": first(row, "location"),
                "unit": first(row, "unit_statistic"),
                "status": status, "reason": row["reason"], "decision_origin": name,
                "input_row": str(index),
            })
    return sorted(result, key=lambda x: x["comparison_id"])


def build(root=ROOT, output=None):
    output = output or root / "datasets"
    output.mkdir(parents=True, exist_ok=True)
    config = root / "config"
    schema = load(config / "multiyear_data_schema.json")
    rules = load(config / "multiyear_unit_rules.json")
    sources = {s["id"]: s for s in load(config / "sources.json")["sources"]}
    inputs = {p.name: load(p) for p in sorted((root / "datasets").iterdir())
              if p.suffix in {".csv", ".json"} and p.name not in {*OUTPUTS.values(), *AUXILIARY}}
    registry = audit(inputs, sources)
    records, lineage, exclusions = build_records(inputs, sources, rules, schema, root)
    values = sorted(records.values(), key=lambda x: (x["sector"], x["indicator_canonical"], x["region"],
                                                    x["observation_year"], x["record_id"]))
    ids = defaultdict(set)
    areas = defaultdict(set)
    for r in values:
        ids[r["indicator_canonical"]].add((r["indicator_original"], r["sector"], r["unit_original"]))
        areas[r["region"]].add((r["station"], r["municipality"]))
    indicators = [{"indicator_canonical": k, "printed_aliases": " | ".join(sorted({v[0] for v in vv})),
                   "sectors": " | ".join(sorted({v[1] for v in vv})),
                   "printed_units": " | ".join(sorted({v[2] for v in vv})),
                   "definition_policy": "Preserve matrix, statistic, unit and scope in record."}
                  for k, vv in sorted(ids.items())]
    regions = [{"region_id": stable_id("reg-", k), "source_location_label": k,
                "station_labels": " | ".join(sorted({v[0] for v in vv if v[0]})),
                "municipality_labels": " | ".join(sorted({v[1] for v in vv if v[1]}))}
               for k, vv in sorted(areas.items())]
    pairs = comparisons(inputs, records)
    for kind, name in OUTPUTS.items():
        write_csv(output / name, (r for r in values if r["data_type"] == kind), schema["fields"])
    write_csv(output / "indicator_dictionary.csv", indicators, list(indicators[0]))
    write_csv(output / "region_dictionary.csv", regions, list(regions[0]))
    write_csv(output / "multiyear_comparability.csv", pairs, list(pairs[0]))
    conflicts = load(config / "multiyear_conflict_cases.json")
    write_csv(output / "multiyear_conflicts.csv", conflicts, list(conflicts[0]))
    write_json(output / "unit_conversion_registry.json", rules)
    write_json(output / "record_lineage.json", {"records": lineage, "csv_locator": "1-based data row, excluding header",
               "json_locator": "zero-based JSON pointer", "identity": "SHA256 of source identity, semantic coordinates and original scalar"})
    input_counts = Counter(v["dataset_id"] for v in values)
    for name, r in registry.items():
        r["canonical_records"] = input_counts[name]
        r["input_sha256"] = hashlib.sha256((root / "datasets" / name).read_bytes()).hexdigest()
        r["projection"] = classification(name) or None
        r["projection_exclusions"] = dict(exclusions[name])
    write_json(output / "multiyear_dataset_registry.json", {
        "inputs": registry,
        "overlapping_representations": [
            {"sources": ["observations.csv", "observations.json"],
             "policy": "Only observations.json feeds the combined views."},
            {"sources": ["anthropogenic_pressure_2023_tables.json", "*_2023_cells.csv"],
             "policy": "CSV grids repeat JSON fragments. Only selected JSON aggregates feed the combined views."},
            {"sources": ["anthropogenic_pressure_2023_series.csv", "anthropogenic_pressure_2023_tables.json"],
             "policy": "The full grid replaces the smaller discharge export. Other series are projected once."},
            {"sources": ["2023 report, tables 1.3.11.2 and 1.3.11.3"],
             "policy": "City wastewater volumes use the full series in 1.3.11.2. Pollutant masses come from 1.3.11.3."},
            {"sources": ["anthropogenic_pressure_2023_series.csv", "2021 report PDF187", "2023 report PDF198"],
             "policy": "The repeated 2021 BEC aggregate is a single plotted year; both documents are cited."},
        ],
        "counts": {
            "source_files": len(inputs), "csv_inputs": sum(n.endswith(".csv") for n in inputs),
            "json_inputs": sum(n.endswith(".json") for n in inputs),
            "records_by_type": dict(Counter(r["data_type"] for r in values)),
            "indicators": len(indicators), "location_labels": len(regions),
            "observation_years": sorted({r["observation_year"] for r in values if r["observation_year"]}),
            "period_records": sum(bool(r["period_start"]) for r in values),
            "exact_duplicate_input_rows": sum(r["exact_duplicate_rows_within_file"] for r in registry.values()),
            "conservative_deduplication": sum(len(r) - 1 for r in lineage.values()),
            "comparisons": dict(Counter(r["status"] for r in pairs)),
            "conflicts": dict(Counter(r["resolution_status"] for r in conflicts)),
        },
    })


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "datasets")
    args = parser.parse_args()
    build(output=args.output)


if __name__ == "__main__":
    main()
