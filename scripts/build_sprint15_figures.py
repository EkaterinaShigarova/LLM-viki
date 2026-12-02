"""Plot selected within-year contrasts, without interpolating the missing years."""
import csv
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]


def build(root=ROOT, output=None):
    root = Path(root)
    output = Path(output or root / 'docs/figures/sprint15')
    output.mkdir(parents=True, exist_ok=True)
    with (root / 'datasets/sprint15_seasonal_contrasts.csv').open() as stream:
        rows = list(csv.DictReader(stream))
    plt.rcParams.update({'font.family': 'DejaVu Sans', 'svg.hashsalt': 'sprint15-checked-seasonal-pairs'})
    fig, axis = plt.subplots(figsize=(9, 5.2))
    years = sorted({int(r['document_year']) for r in rows})
    for offset, indicator, label, colour in [(-.18, 'abundance', 'Численность', '#2878a0'),
                                              (.18, 'biomass', 'Биомасса', '#c07a29')]:
        values = [float(next(r['ratio_august_to_june'] for r in rows
                             if int(r['document_year']) == y and r['indicator'] == indicator)) for y in years]
        bars = axis.bar([i + offset for i in range(len(years))], values, width=.33, label=label, color=colour)
        axis.bar_label(bars, labels=[f'{v:.3f}' for v in values], padding=3)
    axis.axhline(1, color='#555555', linestyle='--', linewidth=1)
    axis.set_xticks(range(len(years)), [str(y) for y in years])
    axis.set_xlabel('Выбранный год публикационной пары (промежутки лет не интерполированы)')
    axis.set_ylabel('Среднее августа / среднее июня, безразмерное отношение')
    axis.set_title('Фитопланктон у КОС Байкальска: сезонные контрасты числа и массы')
    axis.legend()
    axis.set_ylim(0, 2.8)
    axis.spines[['right', 'top']].set_visible(False)
    fig.text(.07, .025,
             'Источники: доклады2017 PDF31;2020 PDF37;2024 PDF40. Общеполигонные средние.\n'
             'Станционные веса и неопределённости не раскрыты; это не многолетний тренд и не эффект КОС.', fontsize=9)
    fig.tight_layout(rect=(0, .13, 1, 1))
    fig.savefig(output / 'phytoplankton-seasonal-contrasts.svg', metadata={'Date': None})
    plt.close(fig)


if __name__ == '__main__':
    build()
