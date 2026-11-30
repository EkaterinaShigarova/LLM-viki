"""Render selected Baikal aggregates as discrete bars, without interpolation."""
from collections import defaultdict
import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]

PANELS = (
    ("thermal", "thermal-total", "Все загрязняющие вещества",
     "Валовые выбросы БЭК · ЭЗАВ", "тыс. т", "Доклад 2023, PDF198. Один опубликованный ряд БЭК."),
    ("catch", "fish-landings", "Весь учтённый вылов",
     "Учтённый вылов · озеро Байкал", "т", "Доклад 2023, PDF222. Серым отмечены годы до и во время смены режима промысла."),
    ("fleet", "fleet", "Суда на классификационном учёте",
     "Классификационный учёт судов · озеро Байкал", "ед.", "Доклад 2023, PDF228. Данные РКО, отдельно от ГИМС."),
    ("water", "kabansk", "Растворённый кислород",
     "Средний растворённый кислород · Селенга ниже Кабанска", "мг/дм³", "Доклад 2024, PDF88. Неизвестны число проб и веса годового среднего."),
    ("bap", "bap-4.28", "атмосферный воздух · Бенз(а)пирен",
     "Бенз(а)пирен · три станции побережья", "нг/м³", "Обзор 2025, PDF168, рис. 4.28. Таблица 4.9 даёт другие средние для двух станций."),
    ("discharge", "bpt-water-total", "СБРОСЫ (в поверхностные водные объекты)",
     "Объём сбросов в поверхностные водные объекты · БПТ", "млн м³",
     "Доклад 2023, PDF245. Отчётный итог БПТ. Постоянство состава респондентов требует сверки."),
    ("tourism", "tourism", "Единовременная вместимость",
     "Вместимость средств размещения · два субъекта РФ", "тыс. чел.", "Доклад 2023, PDF235. Охват целых субъектов. Возможны изменения статистической методики."),
)


def render(root=ROOT):
    output = root / "docs" / "figures" / "multiyear"
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="baikal-matplotlib-") as cache:
        os.environ.setdefault("MPLCONFIGDIR", cache)
        os.environ.setdefault("XDG_CACHE_HOME", cache)
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import pyplot as plt

        rows = []
        for filename in ("multiyear_activity_statistics.csv", "multiyear_environmental_records.csv"):
            with (root / "datasets" / filename).open(encoding="utf-8", newline="") as stream:
                rows.extend(csv.DictReader(stream))

        for slug, group, indicator, title, unit, caption in PANELS:
            series = defaultdict(dict)
            for row in rows:
                if (row["comparability_group"] != group or row["indicator_canonical"] != indicator
                        or not row["observation_year"] or row["qualifier"]
                        or (slug == "water" and row["statistic"] != "mean")):
                    continue
                name = row["station"] or row["region"]
                year = int(row["observation_year"])
                if year in series[name]:
                    raise ValueError(f"Ambiguous plotted point: {slug}, {name}, {year}")
                series[name][year] = float(row["value_original"].replace(",", "."))
            if not series:
                raise ValueError(f"No source series for {slug}")
            years = range(min(min(s) for s in series.values()), max(max(s) for s in series.values()) + 1)
            fig, ax = plt.subplots(figsize=(9, 4.1), layout="constrained")
            width = 0.72 / len(series)
            for i, (name, points) in enumerate(sorted(series.items())):
                offset = width * (i - (len(series) - 1) / 2)
                palette = ("#216869", "#935316", "#485f97")
                colors = ["#909891" if slug == "catch" and year <= 2017 else palette[i % 3] for year in points]
                ax.bar([y + offset for y in points], points.values(), width=width * 0.93,
                       color=colors, label=name)
            ax.set(title=title, ylabel=unit, xticks=list(years))
            ax.set_xlabel(caption, fontsize=8, labelpad=9)
            ax.grid(axis="y", alpha=0.24)
            ax.set_axisbelow(True)
            if len(series) > 1:
                ax.legend(loc="best", fontsize=8)
            fig.savefig(output / f"{slug}.png", dpi=150)
            plt.close(fig)


if __name__ == "__main__":
    render()
