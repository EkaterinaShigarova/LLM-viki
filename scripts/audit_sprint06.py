"""Independently reproduce the quantitative checks in sprint 6."""
import argparse
import csv
from decimal import Decimal
from itertools import combinations
import math
from pathlib import Path
from statistics import correlation, median

ROOT = Path(__file__).resolve().parents[1]


def exact_kendall(values):
    """Use coefficients of the inversion-count generating function.

    For n distinct observations, the coefficient of q^k in
    product(1-q^j, j=1..n)/(1-q)^n counts permutations with k inversions.
    """
    n = len(values)
    if len(set(values)) != n or n < 2:
        raise ValueError("Need at least two observations and no ties")
    limit = n * (n - 1) // 2
    numerator = [1] + [0] * limit
    for j in range(1, n + 1):
        for k in range(limit, j - 1, -1):
            numerator[k] -= numerator[k - j]
    distribution = [sum(numerator[i] * math.comb(k - i + n - 1, n - 1)
                        for i in range(k + 1)) for k in range(limit + 1)]
    if sum(distribution) != math.factorial(n):
        raise ValueError("Incorrect permutation distribution")
    inversions = sum(a > b for a, b in combinations(values, 2))
    score = limit - 2 * inversions
    tail = sum(v for k, v in enumerate(distribution) if abs(limit - 2*k) >= abs(score))
    return score / limit, tail / math.factorial(n)


def geo(first, second):
    def radians(dms):
        degrees, minutes, seconds = dms
        if not 0 <= minutes < 60 or not 0 <= seconds < 60:
            raise ValueError(f"Invalid sexagesimal coordinate: {dms}")
        return math.radians(degrees + minutes / 60 + seconds / 3600)
    a, b = map(radians, first)
    c, d = map(radians, second)
    h = math.sin((c-a)/2)**2 + math.cos(a)*math.cos(c)*math.sin((d-b)/2)**2
    distance = 6371.0088 * 2 * math.asin(math.sqrt(h))
    bearing = math.degrees(math.atan2(math.sin(d-b)*math.cos(c),
                           math.cos(a)*math.sin(c)-math.sin(a)*math.cos(c)*math.cos(d-b))) % 360
    return distance, bearing


def recalculate(root=ROOT):
    datasets = root / "datasets"
    def read(name):
        with (datasets / name).open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    rows = []
    def add(case, metric, inputs, formula, value, unit, source, limitation):
        rows.append(dict(case_id=case, metric=metric, inputs=inputs, formula=formula, result=value,
                         unit=unit, origin=source, limitation=limitation))

    def percent(case, metric, a, b, use_final, source, limitation):
        a, b = Decimal(a), Decimal(b)
        result = (100*(b-a)/(b if use_final else a)).quantize(Decimal("0.000001"))
        add(case, metric, f"{a}|{b}", "100*(b-a)/b" if use_final else "100*(b-a)/a",
            result, "%", source, limitation)

    percent("tourism-irkt", "Изменение общего числа туристов", "1700.6", "1553.3", False,
            "D23 PDF234, 1.3.8.1", "Одноимённая строка таблицы")
    for year, domestic, foreign in ((2022,"1678","22.6"),(2023,"1498.3","55.0")):
        add("tourism-irkt", f"Сумма двух категорий за {year}", f"{domestic}|{foreign}", "domestic+foreign",
            Decimal(domestic)+Decimal(foreign), "тыс. чел.", "D23 PDF234, 1.3.8.1", "Арифметика таблицы")
    add("tourism-irkt", "База, которая дала бы +13 %", "1553.3|13", "1553.3/1.13",
        round(1553.3/1.13,6), "тыс. чел.", "D23 PDF235", "Условная база при ровно 13 %, не опубликованное значение")
    add("bap-ust", "Разность рисунка и таблицы", "9.2|7.2", "9.2-7.2", "2.0", "нг/м³",
        "R25 PDF166,168", "Два опубликованных агрегата, метод агрегации неизвестен")
    add("hch-range", "Расстояние среднего от минимума", "142.7|121.9", "min-mean", "20.8", "пг/л",
        "R25 PDF170", "Пг/дм³ эквивалентен пг/л")
    add("hch-range", "Минимальная доля нулей при условной подстановке", "142.7|121.9",
        "100*(1-mean/min)", round(100*(1-121.9/142.7),6), "%", "R25 PDF170",
        "Только если все прочие значения ≥142,7 и веса равны; не свидетельство подстановки")
    for final in (False, True):
        percent("discharge-mass", "Изменение массы", "57.11", "64.63", final,
                "D23 PDF245,251", "Знаменатель авторов не установлен")
        percent("fleet-rate", "Изменение флота за 2022–2023", "337", "401", final,
                "D23 PDF228,230", "Знаменатель авторов не установлен")
    add("discharge-mass", "Контроль аддитивности двух опубликованных строк", "42.11|39.53|64.63",
        "42.11+39.53", Decimal("42.11") + Decimal("39.53"), "т", "D23 PDF245",
        "Сумма нитрата и сульфата больше печатного общего итога. Корректный периметр неизвестен")
    percent("fleet-rate", "Сопоставление с темпом в докладе 2024", "401", "477", False,
            "D24 PDF327", "Отдельный год, не подтверждает формулу 2023")
    for group, parts in (("принадлежность",(41,97,155)),("тип",(11,115,3,5,6,153)),
                         ("характер плавания",(105,288))):
        add("fleet-rate", "Итог 2021: "+group, "|".join(map(str,parts)), "sum(parts)", sum(parts),
            "ед.", "D23 PDF228, 1.3.7.1.1", "Три опубликованные рубрики, тождество совокупностей не установлено")

    for year, zero, target, source in [
        (2024, ((51,30,5.3),(104,14,33.4)), ((51,34,28.9),(104,16,17.3)), "R24 PDF171, 4.15"),
        (2025, ((51,30,16),(104,14,40)), ((51,31,14),(104,15,6)), "R25 PDF171, 4.11"),
    ]:
        distance, bearing = geo(zero, target)
        for metric, formula, result, unit in [
            ("Дистанция т.0→231", "haversine R=6371.0088 km", distance, "км"),
            ("Начальный азимут т.0→231", "atan2 initial bearing clockwise from north", bearing, "градус"),
        ]:
            add("kos-location", f"{metric}, {year}", repr((zero,target)), formula, round(result,6),
                unit, source, "Буквальное чтение DMS. Не определяет истинное положение 231 или 239")

    points = read("sprint05_analysis_points.csv")
    def series(key):
        return {int(p["label"]):float(p["value"].replace(",", ".")) for p in points if p["series_id"] == key}

    expected = {r["series_id"]:r for r in read("sprint05_analysis_results.csv")}
    for key in ("thermal-total","thermal-so2","thermal-solid","thermal-nox","thermal-other",
                "slyudyanka-so2","bpt-discharge","bpt-fresh","fleet-confirmed","landings-2018-22"):
        values = series(key)
        inputs = "|".join(f"{i}:{values[i]}" for i in sorted(values))
        for field, years in (("sen_per_year",sorted(values)),("sen_without_ends",sorted(values)[1:-1])):
            slope = median((values[b]-values[a])/(b-a) for a,b in combinations(years,2))
            if abs(slope-float(expected[key][field])) > 0.00000051:
                raise AssertionError((key,field,slope))
            add("sprint05", f"{key}: {field}", inputs, "median((yb-ya)/(b-a))"+(" omit endpoints" if field.endswith("ends") else ""),
                round(slope,6), expected[key]["unit"]+"/год", "sprint05_analysis_points.csv", "Описательный наклон")
    values = list(series("thermal-total").values())
    tau, p = exact_kendall(values)
    for result, field, formula in [(tau,"kendall_tau","(pairs-2*inversions)/pairs"),
                                  (p,"nominal_p","sum(absolute tail of exact q-factorial)/n!")]:
        assert abs(result-float(expected["thermal-total"][field])) < 0.00000051
        add("sprint05", field, repr(values), formula, round(result,8), "1",
            "sprint05_analysis_points.csv, thermal-total", "Перестановочная обменность предполагается")
    x,y = [list(series(key).values()) for key in ("bpt-fresh","bpt-discharge")]
    expected_pair = read("sprint05_paired_statistics.csv")[0]
    for a,b,key in [(x,y,"pearson_r_levels"),
                    ([v-u for u,v in zip(x,x[1:])],[v-u for u,v in zip(y,y[1:])],"pearson_r_changes")]:
        r = correlation(a,b)
        assert abs(r-float(expected_pair[key])) < 0.00000051
        add("sprint05", key, repr((a,b)), "Pearson correlation via statistics.correlation", round(r,6), "1",
            "sprint05_analysis_points.csv, bpt-fresh and bpt-discharge", "Общая отчётность, причинность не устанавливается")
    if 2021 in series("fleet-confirmed") or sorted(p["value"] for p in points
                                                  if p["series_id"]=="fleet-2021-variants") != ["293","393"]:
        raise AssertionError("Fleet conflict handling diverged")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"datasets/sprint06_recalculations.csv")
    args = parser.parse_args()
    rows = recalculate()
    with args.output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} independent calculations")


if __name__ == "__main__":
    main()
