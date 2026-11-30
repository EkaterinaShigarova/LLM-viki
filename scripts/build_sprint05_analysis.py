"""Reproduce the sprint 5 comparisons and statistical summaries from registered inputs."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
import json
from math import sqrt
from pathlib import Path
import re
from statistics import mean, median, stdev
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENT = "multiyear_environmental_records.csv"
ACTIVITY = "multiyear_activity_statistics.csv"
ESTIMATES = "multiyear_estimates.csv"
CELLS = "sprint05_source_cells.csv"


@dataclass
class Series:
    key: str
    indicator: str
    coverage: str
    mode: str
    limitation: str
    points: list
    fit: str = ""


def number(lexeme):
    return float(lexeme.replace(",", ".").replace(" ", ""))


def series_inventory(root=ROOT):
    @lru_cache
    def load(filename):
        with (root / "datasets" / filename).open(encoding="utf-8", newline="") as stream:
            return list(enumerate(csv.DictReader(stream), 1))

    def select(filename, predicate, value="value_original", label="observation_year",
               unit="unit_original", **equals):
        points = []
        for i, row in load(filename):
            if not all(row.get(k) == v for k, v in equals.items()) or not predicate(row):
                continue
            points.append(dict(
                label=row[label], value=row[value], unit=row[unit], dataset=filename,
                original_value=row.get("value_original", row[value]),
                original_unit=row.get("unit_original", row[unit]),
                period=row.get("observation_year") or row.get("period")
                or f"{row['period_start']}–{row['period_end']}",
                input_row=i, value_field=value, record_id=row.get("record_id", ""),
                source_id=row["source_id"], source_sha256=row["source_sha256"],
                physical_page=row.get("physical_page") or row["pdf_page"],
                locus=row.get("table_or_figure") or row.get("locus") or row.get("figure") or row.get("table_number", ""),
            ))
        return points

    def all_rows(_):
        return True

    def raw(metric, label="period", **filters):
        return select(CELLS, all_rows, value="value", label=label, unit="unit", metric=metric, **filters)

    series = []

    def add(key, indicator, coverage, mode, limitation, points, fit=""):
        points.sort(key=lambda p: p["label"])
        if (len(points) < 2 or len({p["label"] for p in points}) != len(points)
                or len({p["unit"] for p in points}) != 1):
            raise ValueError(f"Insufficient or heterogeneous observations for {key}")
        series.append(Series(key, indicator, coverage, mode, limitation, points, fit))

    # Thermal overlap: the 2021 values are in the newly transcribed physical table.
    # 2022–2023 are repeated in the 2024 source and the 2023 facility table.
    with (root / "datasets/anthropogenic_pressure_2023_tables.json").open() as stream:
        thermal_grid = next(t["grid"] for t in json.load(stream)["tables"] if t["fragment"] == "200-1")
    thermal_metrics = {
        "total": "Валовые выбросы", "solid": "Твёрдые вещества", "so2": "Диоксид серы",
        "nox": "Оксиды азота", "other": "Прочие вещества",
    }
    for col, (group, indicator) in enumerate(thermal_metrics.items(), 6):
        points = raw(indicator)
        old = [row for row in thermal_grid if row[1] in {"2021", "2022", "2023"}]
        recent = select(ACTIVITY, all_rows, comparability_group=f"legacy:2024-report-table-1.3.1.5-{group}")
        by_year = {p["label"]: p["value"] for p in [*points, *recent]}
        if any(row[col] != by_year[row[1]] for row in old):
            raise ValueError(f"Unconfirmed overlap at a source join: {group}")
        for p in recent:
            if p["unit"] != "тыс. тонн":
                raise ValueError("Unexpected 2024 thermal units")
            p["unit"] = "тыс. т"
        add(f"thermal-{group}", indicator, "Предприятия БЭК в ЭЗАВ БПТ", "time",
            "Совпадают три опорных года на стыках. Метод инвентаризации и автономность годовых значений не установлены.",
            points + recent, "exploratory" if group == "total" else "descriptive")

    kabansk = sorted({row["indicator_canonical"] for _, row in load(ENVIRONMENT)
                      if row["comparability_group"] == "kabansk"})
    for index, indicator in enumerate(kabansk, 1):
        add(f"kabansk-{index:02d}", indicator, "Селенга, 0,5 км ниже с. Кабанск", "time",
            "Два годовых средних. Повторности и алгоритм осреднения не указаны.",
            select(ENVIRONMENT, all_rows, comparability_group="kabansk",
                   indicator_canonical=indicator, statistic="mean"))

    river_groups = defaultdict(list)
    for _, row in load(ESTIMATES):
        if row["comparability_group"].startswith("legacy:rosgidromet2025-table4.7-"):
            river_groups[(row["indicator_canonical"], row["region"])].append(row["record_id"])
    for index, ((indicator, river), record_ids) in enumerate(sorted(river_groups.items()), 1):
        add(f"river47-{index:02d}", indicator, river, "time",
            "Два годовых агрегата одного створа. Масса выноса и концентрация имеют разный смысл.",
            select(ESTIMATES, lambda r: r["record_id"] in record_ids))
    for index, indicator in enumerate(sorted({row["metric"] for _, row in load(CELLS)
                                             if row["locus"].startswith("4.6")}), 1):
        add(f"selenga46-{index:02d}", indicator, "Селенга, замыкающий створ у Кабанска", "time",
            "Три годовых значения. Среднее 2020–2022 исключено из годового ряда.",
            raw(indicator))

    for index, analyte in enumerate(("ГХБ", "∑ГХЦГ", "∑(ДДТ+ДДЕ+ДДД)", "∑ПХБ"), 1):
        for h, depth in enumerate(("0–100 м", "250 м", "800–1400 м"), 1):
            normalized = analyte == "∑ПХБ"
            points = select(ENVIRONMENT, lambda r: json.loads(r["scope"]).get("depth") == depth,
                            value="value_normalized" if normalized else "value_original",
                            unit="unit_normalized" if normalized else "unit_original", label="station",
                            dataset_id="soz_2025_water.csv", indicator_canonical=f"вода · {analyte}",
                            statistic="median")
            add(f"lake-{index}-{h}", f"Медиана {analyte}", f"Пять станций Байкала, {depth}", "space",
                "Агрегат 2021–2025. Число проб на станцию неизвестно. Сравнение относится к данной глубине.", points)

    for key, analyte in (("sed-pau", "Сумма ПАУ"), ("sed-bap", "Бенз(а)пирен")):
        add(key, f"Среднее · {analyte}", "Четыре района Байкала, 2025", "space",
            "Та же программа. Сезоны, число проб, глубины и литотипы различаются. Сравниваются опубликованные агрегаты.",
            select(ENVIRONMENT, all_rows, dataset_id="sediment_pau_bp_2025.csv",
                   indicator_canonical=analyte, statistic="mean", label="region"))
    add("sed-pcb-kos", "∑ПХБ в осадке", "КОС Байкальска, 4 донные пробы, 2025", "space",
        "Профиль станции и глубины совместно меняются. Месяц отбора неоднозначен. Точка 231 без донного значения.",
        select(ENVIRONMENT, lambda r: bool(r["station"]), dataset_id="soz_2025_sediments.csv",
               indicator_canonical="донные отложения · ∑ПХБ", label="station"))
    add("shallows-bacterio", "Численность бактериопланктона", "Селенгинское мелководье, сентябрь", "time",
        "Две авторские оценки. Нет первичных распределений и подтверждения постоянного состава проб.", raw("Бактериопланктон, численность"))
    add("cos-air-bap", "Среднее бенз(а)пирена, таблица 4.9", "Три прибрежные станции, 2025", "space",
        "Программа 20 проб на станцию. Таблица расходится с рисунком. Среднее и медиану хранить отдельно.",
        select(ENVIRONMENT, all_rows, dataset_id="soz_2025_air.csv", label="station",
               statistic="mean", indicator_canonical="атмосферный воздух · Бенз(а)пирен*)"))
    add("bez-air-bap", "Среднее бенз(а)пирена, 1.2.6.1", "Три пункта БЭЗ с указанным средним, 2023", "space",
        "Селенгинск включает Брянск. Выбранные пункты имеют одинаковые единицы, но не представляют среднее по БЭЗ.",
        select(ENVIRONMENT, lambda r: "пирен" in r["indicator_canonical"].lower(),
               dataset_id="air2023_table_1_2_6_1.csv", label="region"))
    add("slyudyanka-so2", "Диоксид серы при сжигании топлива", "Слюдянский муниципальный район", "time",
        "Пять годовых статистик формы выбросов. Это масса района, а не концентрация или состав воздуха в городе.",
        select(ACTIVITY, lambda r: r["region"].startswith("Слюдянский"),
               sector="stationary_emissions", indicator_canonical="Диоксид серы · Сжигание топлива"),
        "descriptive")

    for key, prefix in (("bpt-discharge", "СБРОСЫ"), ("bpt-fresh", "ВОДОПОТРЕБЛЕНИЕ")):
        add(key, prefix, "БПТ, итог 1.3.11.1", "time",
            "Сопоставим отчётный итог одной таблицы. Постоянство состава респондентов и автокорреляция неизвестны.",
            select(ACTIVITY, lambda r: r["indicator_canonical"].startswith(prefix),
                   comparability_group="bpt-water-total"), "descriptive")
    add("city-waste", "Сточная вода с загрязняющими веществами", "Пять крупных городов БПТ, 2023", "space",
        "Городские объёмы публикуются отдельно от классов загрязнения. Доля среди пяти городов не доля во всей БПТ.",
        select(ACTIVITY, lambda r: bool(r["municipality"]), label="municipality",
               observation_year="2023", comparability_group="city-wastewater-volume"))
    for suffix, region in (("irk", "Иркутская область"), ("bur", "Республика Бурятия")):
        add(f"tourism-{suffix}", "Единовременная вместимость", region, "time",
            "Административные границы. Оговорка источника о смене методики, данных по экологической нагрузке нет.",
            select(ACTIVITY, all_rows, indicator_canonical="Единовременная вместимость",
                   comparability_group="tourism", region=region))
    fixed_fleet = select(ACTIVITY, lambda r: r["observation_year"] != "2021", comparability_group="fleet")
    add("fleet-confirmed", "Суда классификационного учёта", "Озеро Байкал, реестр РКО", "time",
        "2021 исключён: 293 и 393 по разным блокам PDF228. Учёт ГИМС отдельно. 2024 подтверждает 401 за 2023.",
        fixed_fleet + raw("Суда на классификационном учёте", period="2024"), "descriptive")
    add("fleet-2021-variants", "Итог классификационного учёта в двух рубриках", "Озеро Байкал, 2021", "categories",
        "Рубрики учёта публикации. Пространственных различий этот ряд не представляет.",
        select(ACTIVITY, all_rows, label="dataset_id", observation_year="2021", comparability_group="fleet")
        + raw("Суда на классификационном учёте", label="locus", period="2021"))
    ship = select(ACTIVITY, all_rows, indicator_canonical="received_water_mass")
    add("ship-reception", "Масса принятых судовых вод", "СКПО «Самотлор», порт Байкал", "time",
        "2015, 2022–2024. Охват сдающих судов и правила категорий требуют проверки. Масса приёма не масса сброса.",
        ship + raw("Приём вод «Самотлором»"))
    landings = select(ACTIVITY, all_rows, comparability_group="fish-landings")
    add("landings-bookends", "Учтённый вылов всех видов", "Озеро Байкал", "time",
        "Показан отчётный ряд с разрывом режима 2017. 2024 взят из прозы, охват не подтверждён. Нет вывода о запасах.",
        landings + raw("Учтённый вылов всех видов"))
    add("landings-2018-22", "Учтённый вылов всех видов", "Озеро Байкал", "time",
        "Пять лет после промышленного ограничения 2017 и до изменения любительского режима 2023.",
        [point for point in landings if "2018" <= point["label"] <= "2022"], "descriptive")
    add("waste-v", "Образованные отходы V класса", "Административные границы трёх субъектов, 2024", "space",
        "Годовой объём образования в полных субъектах. Масса не относится только к БПТ и не описывает его класс I–IV.",
        raw("Образованные отходы V класса", label="region"))
    return series


def correlation(x, y):
    avg_x, avg_y = mean(x), mean(y)
    dx = [v - avg_x for v in x]
    dy = [v - avg_y for v in y]
    den = sqrt(sum(v*v for v in dx) * sum(v*v for v in dy))
    return sum(a*b for a,b in zip(dx,dy)) / den if den else None


def kendall_exact(y):
    """Exact two-sided permutation p for a tie-free sample."""
    if len(set(y)) != len(y):
        raise ValueError("Exact tie-free test cannot analyse ties")
    n = len(y)
    inversions = sum(a > b for a,b in combinations(y, 2))
    pairs = n * (n - 1) // 2
    counts = [1]
    for size in range(2, n+1):
        counts = [sum(counts[max(0, k-size+1):k+1]) for k in range(len(counts) + size - 1)]
    score = pairs - 2 * inversions
    p = sum(v for i,v in enumerate(counts) if abs(pairs-2*i) >= abs(score)) / sum(counts)
    return score/pairs, p


def slopes(x, y):
    """Return pairwise median slope and ordinary least-squares slope."""
    avg_x, avg_y = mean(x), mean(y)
    sen = median((b-a)/(j-i) for (i,a),(j,b) in combinations(zip(x,y),2))
    ols = sum((i-avg_x)*(v-avg_y) for i,v in zip(x,y)) / sum((i-avg_x)**2 for i in x)
    return sen, ols


def summarize(series):
    values = [number(p["value"]) for p in series.points]
    labels = [p["label"] for p in series.points]
    lo, hi = values.index(min(values)), values.index(max(values))
    result = dict(
        series_id=series.key, indicator=series.indicator, coverage=series.coverage, n=len(values),
        unit=series.points[0]["unit"], mode=series.mode, range_start=labels[0] if series.mode=="time" else "",
        range_end=labels[-1] if series.mode=="time" else "", minimum=values[lo], min_label=labels[lo],
        maximum=values[hi], max_label=labels[hi], delta="", delta_pct="", range_ratio="",
        cv_pct="", sen_per_year="", ols_per_year="", r_time="", kendall_tau="", nominal_p="",
        sen_without_ends="", residual_flags="", restriction=series.limitation,
    )
    if series.mode != "time":
        if values[lo] > 0 and series.key != "fleet-2021-variants":
            result["range_ratio"] = round(values[hi]/values[lo], 6)
        return result
    result["delta"] = round(values[-1]-values[0], 8)
    if values[0]:
        result["delta_pct"] = round(100*(values[-1]-values[0])/values[0], 6)
    if not series.fit:
        return result
    if len(values) < 5:
        raise ValueError(f"Too few points for the fitted series {series.key}")
    dates = [int(y) for y in labels]
    sen, ols = slopes(dates, values)
    result["sen_per_year"] = round(sen, 6)
    result["cv_pct"] = round(100*stdev(values)/mean(values), 6)
    result["sen_without_ends"] = round(slopes(dates[1:-1], values[1:-1])[0], 6)
    if series.fit == "exploratory":
        tau, p = kendall_exact(values)
        result.update(ols_per_year=round(ols, 6), kendall_tau=round(tau, 6),
                      nominal_p=round(p, 8), r_time=round(correlation(dates, values), 6))
        fitted = [mean(values) + ols*(t-mean(dates)) for t in dates]
        residuals = [y-yhat for y,yhat in zip(values, fitted)]
        center = median(residuals)
        mad = median(abs(y-center) for y in residuals)
        if mad:
            flags = [yr for yr,r in zip(labels,residuals) if abs(0.67448975*(r-center)/mad) > 3.5]
            result["residual_flags"] = "|".join(flags) or "none at 3.5"
    return result


def paired_wastewater(series):
    by_id = {s.key:s for s in series}
    x = by_id["bpt-fresh"].points
    y = by_id["bpt-discharge"].points
    if [p["label"] for p in x] != [p["label"] for p in y]:
        raise ValueError("Water-use and discharge years do not align")
    a, b = ([number(p["value"]) for p in points] for points in (x,y))
    da, db = ([v-u for u,v in zip(vals, vals[1:])] for vals in (a,b))
    return {"series_x": "bpt-fresh", "series_y": "bpt-discharge", "n_levels": len(a),
            "n_differences": len(da), "first_year": x[0]["label"], "last_year": x[-1]["label"],
            "coverage": "БПТ, таблица 1.3.11.1", "units": "млн м³",
            "pearson_r_levels": round(correlation(a,b),6), "pearson_r_changes": round(correlation(da,db),6),
            "limitations": "Две формы водохозяйственного учёта. Описательная корреляция без причинной интерпретации и p."}


def depth_contrasts(series):
    grouped = defaultdict(list)
    for s in series:
        if s.key.startswith("lake-"):
            grouped[s.indicator].append({p["label"]: p for p in s.points})
    for indicator, (surface, middle, bottom) in grouped.items():
        for station, upper in surface.items():
            intermediate, lower = middle[station], bottom[station]
            a, b, c = (number(p["value"]) for p in (upper, intermediate, lower))
            yield dict(indicator=indicator, station=station, period=upper["period"], unit=upper["unit"],
                       surface_0_100_m=upper["value"], horizon_250_m=intermediate["value"],
                       bottom_800_1400_m=lower["value"], deep_minus_surface=round(c-a, 8),
                       deepest_vs_surface=round(c/a, 6) if a else "",
                       surface_record_id=upper["record_id"], mid_record_id=intermediate["record_id"],
                       bottom_record_id=lower["record_id"],
                       source_id=upper["source_id"], source_sha256=upper["source_sha256"],
                       physical_page=upper["physical_page"],
                       limitation="Разность опубликованных медиан горизонтов. Данные по парности проб отсутствуют.")


def bounded_cell_checks(root):
    """Flag means and medians outside explicitly printed uncensored extrema."""
    grouped = defaultdict(dict)
    with (root/"datasets"/"soz_2025_water.csv").open(encoding="utf-8", newline="") as handle:
        for r in csv.DictReader(handle):
            if not r["qualifier"]:
                grouped[r["station"],r["depth"],r["substance"]][r["statistic"]] = r
    for (station, depth, substance), entries in grouped.items():
        if not {"min", "max"} <= entries.keys():
            continue
        lo = number(entries["min"]["value"])
        hi = number(entries["max"]["value"])
        for statistic in ("mean", "median"):
            r = entries.get(statistic)
            if r and not lo <= number(r["value"]) <= hi:
                yield dict(station=station, depth=depth, substance=substance, observation_period=r["observation_year"],
                           printed_min=entries["min"]["value"], printed_max=entries["max"]["value"],
                           statistic=statistic, value=r["value"], unit=r["unit"],
                           source_id=r["source_id"], source_sha256=r["source_sha256"],
                           physical_page=r["physical_page"], original_cell=r["source_cell"],
                           decision="Исходная ячейка сохранена. Для исправления нужны исходные пробы или издательское уточнение.")


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def verify_source_cells(root=ROOT):
    """Look up every added numeric token in the local native-text PDF page."""
    import fitz

    @lru_cache
    def source_text(sha, page):
        with fitz.open(root/"data/raw"/f"{sha}.pdf") as pdf:
            return pdf[page - 1].get_text(sort=True)

    with (root/"datasets"/CELLS).open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        text = source_text(row["source_sha256"], int(row["physical_page"]))
        if not re.search(r"(?<![\d,])" + re.escape(row["value"]) + r"(?![\d,])", text):
            raise ValueError(f"Numeric token not found on original page: {row}")
    return len(rows)


def build(root=ROOT, output=None):
    output = output or root / "datasets"
    output.mkdir(parents=True, exist_ok=True)
    series = series_inventory(root)
    points = [dict(series_id=s.key, **p) for s in series for p in s.points]
    sources = {s["id"]:s for s in json.loads((root/"config/sources.json").read_text())["sources"]}
    for p in points:
        src = sources[p["source_id"]]
        if p["source_sha256"] != src["sha256"] or not 1 <= int(p["physical_page"]) <= src["pages"]:
            raise ValueError(f"Invalid source reference: {p}")
    write_csv(output/"sprint05_analysis_points.csv", points)
    write_csv(output/"sprint05_analysis_results.csv", [summarize(s) for s in series])
    write_csv(output/"sprint05_paired_statistics.csv", [paired_wastewater(series)])
    write_csv(output/"sprint05_depth_contrasts.csv", list(depth_contrasts(series)))
    write_csv(output/"sprint05_bounded_cell_checks.csv", list(bounded_cell_checks(root)))
    print(f"{len(series)} comparisons, {len(points)} source points, modes: {dict(Counter(s.mode for s in series))}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--require-local", action="store_true", help="also check newly extracted cells in original PDFs")
    args = parser.parse_args()
    if args.require_local:
        print(f"{verify_source_cells()} added numeric tokens located in the original PDFs")
    build(output=args.output)


if __name__ == "__main__":
    main()
