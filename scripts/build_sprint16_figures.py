"""Plot separate seasonal aggregate pairs; do not connect stations or years."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parents[1]

def build(root=ROOT,output=None):
    root=Path(root);output=Path(output or root/'docs/figures/sprint16');output.mkdir(parents=True,exist_ok=True)
    with (root/'datasets/sprint16_seasonal_contrasts.csv').open() as stream:rows=list(csv.DictReader(stream))
    groups=[(2022,'north','phyto','Север: фитопланктон'),(2022,'north','zoo','Север: зоопланктон'),
            (2022,'smallsea','phyto','Малое море: фитопланктон'),(2022,'smallsea','zoo','Малое море: зоопланктон'),
            (2017,'north','zoo','Север: зоопланктон'),(2022,'kos','epischura','КОС: эпишура')]
    plt.rcParams.update({'font.family':'DejaVu Sans','svg.hashsalt':'sprint16-seasonal-aggregates'})
    fig,axes=plt.subplots(2,3,figsize=(12,7))
    for ax,(year,area,group,title) in zip(axes.flat,groups):
        selected=[next(r for r in rows if int(r['document_year'])==year and r['territory']==area and r['group']==group and r['indicator']==i) for i in ['abundance','biomass']]
        vals=[float(r['ratio']) for r in selected];bars=ax.bar([0,1],vals,color=['#2878a0','#b06931'],width=.6)
        ax.bar_label(bars,labels=[f'{v:.3f}' for v in vals],padding=4)
        ax.axhline(1,color='#555555',linestyle='--',linewidth=.8)
        ax.set_xticks([0,1],['Численность','Биомасса']);ax.set_ylim(0,max(1.2,max(vals)*1.25))
        period='август / июнь' if area=='kos' else 'сентябрь / июнь'
        ax.set_title(f'{title}\n{year}: {period}',fontsize=10)
        ax.set_ylabel('Отношение средних, безразмерное');ax.spines[['right','top']].set_visible(False)
    fig.suptitle('Сезонные контрасты численности и биомассы: раздельные опубликованные пары')
    fig.text(.05,.025,'Источники: доклад2017 PDF34; доклад2022 PDF45,47,51. Для эпишуры — текст, остальных — таблицы.\n'
             'Районные средние: веса станций и ошибки неизвестны. Разные панели имеют разные шкалы.\n'
             'Это описательные отношения сезонных съёмок, не межгодовой тренд, значимость или масса отдельного организма.',fontsize=9)
    fig.tight_layout(rect=(0,.14,1,.95))
    path=output/'hydrobiology-seasonal-contrasts.svg'
    fig.savefig(path,metadata={'Date':None});plt.close(fig)
    # Matplotlib emits trailing spaces in path data; canonicalise without changing geometry.
    path.write_text('\n'.join(line.rstrip() for line in path.read_text().splitlines())+'\n')

if __name__=='__main__':build()
