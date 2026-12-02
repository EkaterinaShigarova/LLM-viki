"""Plot the two published 2020 seasonal zoo aggregates; no continuous trend."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parents[1]

def build(root=ROOT,output=None):
    root=Path(root);output=Path(output or root/'docs/figures/sprint18');output.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','svg.hashsalt':'sprint18-published-season'})
    with (root/'datasets/sprint18_publication_records.csv').open() as stream:rows={r['record_id']:r for r in csv.DictReader(stream)}
    fig,axes=plt.subplots(1,2,figsize=(10,5))
    for ax,indicator,title,unit,color in zip(axes,['abundance','biomass'],['Численность зоопланктона','Биомасса зоопланктона'],['тыс. экз./м³','мг/м³'],['#2878a0','#b06931']):
        data=[rows[f's18-north-2020-{month}-zoo-{indicator}'] for month in [6,9]]
        vals=[float(r['value_numeric']) for r in data];bars=ax.bar(['Июнь','Сентябрь'],vals,color=color,width=.55)
        ax.bar_label(bars,labels=[r['value_original'] for r in data],padding=4);ax.set_ylim(0,max(vals)*1.2);ax.set_ylabel('Опубликованное районное среднее, '+unit);ax.set_title(title)
    fig.suptitle('Северный Байкал, 2020: направления двух сезонных показателей различаются')
    fig.text(.04,.025,'Источник: доклад2020 PDF42, таблица PDF40. Два агрегата, не первичные пробы.\nЧисленность: ×1,076; биомасса: ×0,511. Фраза источника об увеличении массы противоречит значениям.\nНет согласованных станционных весов, оценки значимости, тренда или массы отдельной особи.',fontsize=9)
    fig.tight_layout(rect=(0,.19,1,.95));p=output/'north2020-seasonal-zoo-aggregates.svg';fig.savefig(p,metadata={'Date':None});plt.close(fig)
    p.write_text('\n'.join(line.rstrip() for line in p.read_text().splitlines())+'\n')

if __name__=='__main__':build()
