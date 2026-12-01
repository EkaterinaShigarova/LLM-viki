"""Published aggregates only: no interpolation, fitted trend, or causal attribution."""
import csv
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    with path.open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream))


def build(root=ROOT, output=None):
    root = Path(root)
    output = Path(output or root / 'docs/figures/sprint12')
    output.mkdir(parents=True, exist_ok=True)
    radiation_input = root / 'datasets/sprint12_radiation_plot_points.csv'
    data = load(radiation_input)
    fig, axes = plt.subplots(2, 1, figsize=(10, 7), constrained_layout=True)
    for ax, name in zip(axes, sorted({r['series'] for r in data})):
        group = [r for r in data if r['series'] == name]
        ax.scatter([int(r['observation_year']) for r in group], [float(r['value_numeric'].replace(',', '.')) for r in group])
        ax.set_title(name)
        ax.set_ylabel(group[0]['unit_for_display'])
        ax.set_xlabel('Год опубликованного наблюдения')
        ax.set_xticks(range(2015, 2025))
        ax.grid(alpha=0.25)
        if 'гамма' in name:
            ax.axvline(2021.5, color='gray', linestyle=':', linewidth=1)
            ax.text(2021.6, ax.get_ylim()[1], 'С 2022: 20 пунктов\nранее 18', va='top', fontsize=9)
    fig.suptitle('Радиационные сводки: разные величины в отдельных панелях\nЧастичная сопоставимость; без оценки тренда', fontsize=12)
    fig.savefig(output / 'radiation-published-means.png', dpi=145, metadata={'Software': 'LLM-viki; matplotlib'})
    plt.close(fig)
    water_input = root / 'datasets/sprint12_groundwater_plot_points.csv'
    water = load(water_input)
    fig, ax = plt.subplots(figsize=(10, 5), constrained_layout=True)
    for index, name in enumerate(sorted({r['indicator'] for r in water})):
        group = [r for r in water if r['indicator'] == name]
        ax.scatter([int(r['observation_year'])+(index-1)*0.07 for r in group],
                   [float(r['value_original'].replace(',', '.')) for r in group], label=name)
    ax.set_xticks(range(2015, 2023))
    ax.set_ylabel('тыс. м³/сут')
    ax.set_xlabel('Год (смещение точек по X: ±0,07 для читаемости)')
    ax.set_title('Подземные воды иркутской ЦЭЗ БПТ: опубликованная ретроспектива\nИсточник: доклад 2022, PDF 101; состав водозаборов не прослежен')
    ax.grid(alpha=0.25)
    ax.legend(fontsize=9)
    fig.savefig(output / 'groundwater-accounting-2015-2022.png', dpi=145, metadata={'Software': 'LLM-viki; matplotlib'})
    plt.close(fig)
    metadata = dict(
        inputs={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (radiation_input, water_input)},
        figures=['radiation-published-means.png', 'groundwater-accounting-2015-2022.png'],
        source_references=sorted({f'{r["source_id"]}:p{r["physical_page"]}' for r in [*data, *water]}),
        limitations='Точки без линий/интерполяции и теста тренда. Разные физические величины разделены. '
                    'Дозовая сеть Иркутской части меняется в 2022; Хилок 2019 имеет противоречивое словесное сравнение. '
                    'Водохозяйственные расходы не являются концентрациями/экологическим эффектом; потери включают сброс без использования.')
    (output / 'metadata.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return metadata['figures']


if __name__ == '__main__':
    print(build())
