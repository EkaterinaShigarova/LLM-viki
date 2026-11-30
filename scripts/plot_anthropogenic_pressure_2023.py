"""Render selected published aggregates from the chapter 1.3 source CSV."""
import csv
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def render():
    source = ROOT / "datasets" / "anthropogenic_pressure_2023_series.csv"
    output = ROOT / "docs" / "figures"
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="baikal-mpl-") as config:
        os.environ.setdefault("MPLCONFIGDIR", config)
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        with source.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        panels = (
            ("thermal-total", "Валовые выбросы предприятий БЭК в ЭЗАВ", "тыс. т", "Выбросы, табл. 1.3.1.2.1 · PDF198"),
            ("fish-landings", "Учтённый вылов рыбы в озере Байкал", "т", "Табл. 1.3.5.1 · PDF222. С октября 2017 изменён режим промысла омуля."),
            ("fleet", "Классификационный учёт судов на Байкале", "судов", "Табл. 1.3.7.1.1 · PDF228. Реестр ГИМС не включён."),
        )
        for key, title, unit, caption in panels:
            series = [r for r in rows if r["series"] == key]
            years = [int(r["observation_year"]) for r in series]
            values = [float(r["value_as_printed"].replace(",", ".")) for r in series]
            fig, ax = plt.subplots(figsize=(8.2, 3.7), layout="constrained")
            colors = ["#969e9e" if key == "fish-landings" and year <= 2017 else "#216869" for year in years]
            ax.bar(years, values, width=0.66, color=colors)
            ax.set(title=title, ylabel=unit, xticks=years)
            ax.grid(axis="y", alpha=0.22)
            ax.set_axisbelow(True)
            ax.set_xlabel(caption, fontsize=8, labelpad=9)
            fig.savefig(output / f"baikal-2023-{key}.png", dpi=150)
            plt.close(fig)


if __name__ == "__main__":
    render()
