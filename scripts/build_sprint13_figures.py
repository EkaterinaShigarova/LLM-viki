"""Spatial comparison of published area aggregates; no fitted trend or pixel digitisation."""
import csv
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]


def build(root=ROOT, output=None):
    root=Path(root)
    output=Path(output or root/'docs/figures/sprint13')
    output.mkdir(parents=True,exist_ok=True)
    p=root/'datasets/sprint13_figure_points.csv'
    with p.open(encoding='utf-8') as stream:
        data=list(csv.DictReader(stream))
    objects=['Харанцинский','Сарайский']
    fig,ax=plt.subplots(figsize=(10,4.7),constrained_layout=True)
    for year,marker in [('2023','o'),('2024','D')]:
        rows=[r for r in data if r['observation_year']==year]
        ax.scatter([float(r['value_numeric'].replace(',','.')) for r in rows],
                   [objects.index(r['object']) for r in rows],label=year,marker=marker,s=65)
        for r in rows:
            ax.annotate(r['value_original'],(float(r['value_numeric'].replace(',','.')),objects.index(r['object'])),
                        xytext=(0,12 if year=='2023' else -18),textcoords='offset points',ha='center',fontsize=9)
    ax.set_yticks(range(2),objects)
    ax.set_ylim(-0.55,1.55)
    ax.set_xlim(0,0.058)
    ax.set_xlabel('Опубликованная площадь оползневых проявлений, км²')
    ax.set_ylabel('Именованный участок на Ольхоне')
    ax.set_title('Два участка, две годовые сводки: 2023–2024\nЧастичная сопоставимость; постоянство полигонов не установлено')
    ax.grid(axis='x',alpha=0.25)
    ax.legend(title='Год наблюдения')
    fig.savefig(output/'olkhon-published-areas.png',dpi=145,metadata={'Software':'LLM-viki; matplotlib'})
    plt.close(fig)
    info=dict(input_csv=str(p.relative_to(root)),input_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
              points=4,years=[2023,2024],unit='км²',source_pages=sorted({r['source_id']+':p'+r['physical_page'] for r in data}),
              limitations='Четыре опубликованных агрегата, не независимые замеры. Неизвестны полигоны/погрешности/даты повторных измерений. Линий, интерполяции и тестов тренда нет. Разность суммы не совпадает с опубликованным приростом; все версии сохранены.')
    (output/'metadata.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return info


if __name__=='__main__':
    print(build())
