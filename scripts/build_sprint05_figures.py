"""Render sprint 5 figures from the analysis points and the source range table."""

from collections import defaultdict
import csv
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import fill

from build_sprint05_analysis import ROOT, number


def read(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def render(root=ROOT):
    folder = root / "docs" / "figures" / "sprint05"
    folder.mkdir(parents=True, exist_ok=True)
    grouped = defaultdict(list)
    for p in read(root / "datasets" / "sprint05_analysis_points.csv"):
        grouped[p["series_id"]].append(p)
    with TemporaryDirectory(prefix="baikal-sprint05-") as cache:
        os.environ.setdefault("MPLCONFIGDIR", cache)
        os.environ.setdefault("XDG_CACHE_HOME", cache)
        import matplotlib

        matplotlib.use("Agg")
        from matplotlib import pyplot as plt

        palette = ("#235f71", "#9a591e", "#485f97")

        def figure(title, ylabel):
            fig, ax = plt.subplots(figsize=(10.2, 4.9), layout="constrained")
            ax.set(title=title, ylabel=ylabel)
            ax.set_axisbelow(True)
            ax.grid(axis="y", alpha=0.23)
            return fig, ax

        def save(fig, ax, filename, footer):
            ax.set_xlabel(fill(footer, width=111), fontsize=9, labelpad=12)
            fig.savefig(folder / (filename + ".png"), dpi=135)
            plt.close(fig)

        fig, ax = figure("Выбросы предприятий БЭК в ЭЗАВ БПТ", "тыс. т/год")
        for key, name, color in (("thermal-total", "Все вещества", palette[0]),
                                 ("thermal-so2", "Диоксид серы", palette[1])):
            pts = grouped[key]
            ax.plot([int(p["label"]) for p in pts], [number(p["value"]) for p in pts],
                    marker="o", color=color, label=name)
        ax.set_xticks(list(range(2015, 2025)))
        ax.legend()
        save(fig, ax, "thermal-2015-2024",
             "Доклады 2021 PDF187, 2023 PDF198, 200 и 2024 PDF166. Швы проверены по повторным строкам. "
             "Диоксид серы входит в общую массу.")

        fig, ax = figure("Медианы суммы ПХБ в воде Байкала", "пг/л")
        order = ("т.33", "т.129", "т.139", "т.170", "т.185")
        width = 0.24
        for i, label in enumerate(("0–100 м", "250 м", "800–1400 м"), 1):
            pts = {p["label"]:number(p["value"]) for p in grouped[f"lake-4-{i}"]}
            ax.bar([j + (i-2)*width for j in range(5)], [pts[t] for t in order],
                   width=width, color=palette[i-1], label=label)
        ax.set_xticks(range(5), order)
        ax.legend()
        save(fig, ax, "pcb-depth", "Обзор 2025 PDF170, таблица 4.10. Сводка 2021–2025. "
             "Масштаб ×10 проверен по PDF168. Станции упорядочены по продольному разрезу.")

        fig, ax = figure("Сумма ПАУ в донных отложениях Байкала, 2025", "нг/г сухого осадка")
        sediment = [p for p in read(root/"datasets"/"sediment_pau_bp_2025.csv") if p["indicator"] == "Сумма ПАУ"]
        for i, p in enumerate(sediment):
            ax.vlines(i, number(p["minimum"]), number(p["maximum"]), color=palette[0],
                      lw=2, label="Минимум–максимум" if i == 0 else None)
            ax.scatter(i, number(p["mean"]), color=palette[1], s=55, zorder=4,
                       label="Среднее" if i == 0 else None)
        ax.set_xticks(range(len(sediment)), [fill(p["territory"].replace(" выпуска ", " "), 21) for p in sediment])
        ax.legend()
        save(fig, ax, "sediment-pau-ranges", "Обзор 2025 PDF162, рисунок 4.22. Вертикальные отрезки показывают "
             "напечатанный диапазон наблюдений. Сезоны и литотипы районов различаются.")

        fig, ax = figure("Сбросы и использование свежей воды в БПТ", "млн м³ в год")
        for i, (key, name) in enumerate((("bpt-discharge", "Сбросы в поверхностные воды"),
                                         ("bpt-fresh", "Использование свежей воды"))):
            pts = grouped[key]
            ax.plot([int(p["label"]) for p in pts], [number(p["value"]) for p in pts],
                    marker="o", label=name, color=palette[i])
        ax.set_xticks(list(range(2015, 2024)))
        ax.legend()
        save(fig, ax, "basin-water-accounting", "Доклад 2023 PDF245–246, таблица 1.3.11.1. Два отчётных итога. "
             "Постоянство состава респондентов требует подтверждения.")

        fig, ax = figure("Суда на классификационном учёте на озере Байкал", "ед.")
        pts = grouped["fleet-confirmed"]
        ax.bar([int(p["label"]) for p in pts], [number(p["value"]) for p in pts],
               color=palette[0], label="Согласованные итоги")
        variants = [number(p["value"]) for p in grouped["fleet-2021-variants"]]
        ax.scatter([2021]*len(variants), variants, marker="D", facecolors="none",
                   edgecolors=palette[1], s=48, label="Два итога за 2021")
        ax.set_xticks(list(range(2015, 2025)))
        ax.legend()
        save(fig, ax, "fleet-2021-discrepancy", "Доклад 2023 PDF228, таблица 1.3.7.1.1, "
             "и доклад 2024 PDF327. Реестр РКО. В 2021 рубрики дают 293 и 393 судна.")


if __name__ == "__main__":
    render()
