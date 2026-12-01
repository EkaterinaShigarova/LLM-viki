"""Plot published snow-survey means, without interpolation or fitted trends."""
import csv
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]


def build(root=ROOT, output=None):
    root = Path(root)
    output = Path(output or root / "docs/figures/sprint11")
    output.mkdir(parents=True, exist_ok=True)
    data = root / "datasets/sprint11_snow_series.csv"
    with data.open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    fig, axes = plt.subplots(2, 2, figsize=(11, 8), constrained_layout=True)
    indicators = ["Взвешенные вещества", "Сульфаты", "Соединения марганца", "Соединения железа"]
    territories = [("Район г. Байкальска", "Байкальск"),
                   ("Участок с. Кабанск – г. Байкальск", "Кабанск–Байкальск"),
                   ("Район п. Култук – г. Слюдянка", "Култук–Слюдянка")]
    for ax, indicator in zip(axes.flat, indicators):
        for index, (area, label) in enumerate(territories):
            subset = [r for r in rows if r["indicator"] == indicator and r["territory"] == area]
            ax.scatter([int(r["observation_year"]) + (index-1)*0.06 for r in subset],
                       [float(r["value_original"].replace(",", ".")) for r in subset], label=label)
        ax.set_title(indicator)
        ax.set_xticks([2022, 2023, 2024])
        ax.set_xlabel("Год зимней снеговой съёмки\n(смещение точек по X: ±0,06 для читаемости)")
        ax.set_ylabel("кг/км²·сутки" if indicator in indicators[:2] else "г/км²·сутки")
        ax.grid(alpha=0.25)
    axes[0, 0].legend(fontsize=8)
    fig.suptitle("Суточная плотность выпадений по снежному покрову ЦЭЗ БПТ\n"
                 "Опубликованные средние; состав проб и длительности накопления раскрыты неполно", fontsize=12)
    filename = "snow-deposition-2022-2024.png"
    fig.savefig(output / filename, dpi=145, metadata={"Software": "LLM-viki; matplotlib"})
    plt.close(fig)
    meta = dict(figure=filename, input_dataset="datasets/"+data.name,
                input_sha256=hashlib.sha256(data.read_bytes()).hexdigest(),
                period="Зимние снеговые съёмки 2022–2024; не три полных календарных года осаждения",
                source_references=sorted({f'{r["source_id"]}:p{r["physical_page"]}' for r in rows}),
                comparability_status="partially comparable",
                limitations="Число и состав проб, координаты, индивидуальный водный запас и длительность накопления неизвестны. "
                            "Точки без интерполяции, доверительных интервалов и линии тренда; смещение по X только для читаемости.")
    (output / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return filename


if __name__ == "__main__":
    print(build())
