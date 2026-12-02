"""Separate published aggregate contrasts from enumerated station-month events."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parents[1]

def build(root=ROOT,output=None):
    root=Path(root);output=Path(output or root/'docs/figures/sprint17');output.mkdir(parents=True,exist_ok=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','svg.hashsalt':'sprint17-bounded-comparisons'})
    def save(fig,name):
        path=output/name;fig.savefig(path,metadata={'Date':None});plt.close(fig)
        path.write_text('\n'.join(line.rstrip() for line in path.read_text().splitlines())+'\n')
    with (root/'datasets/sprint17_recalculations.csv').open() as stream:calc={r['calculation_id']:r for r in csv.DictReader(stream)}
    fig,ax=plt.subplots(figsize=(9,5))
    for offset,indicator,label,colour in [(-.18,'abundance','Численность','#2878a0'),(.18,'biomass','Биомасса','#b06931')]:
        vals=[float(calc['selenga2019-2020-'+g+'-'+indicator]['result']) for g in ['phyto','zoo','benthos']]
        bars=ax.bar([i+offset for i in range(3)],vals,width=.34,label=label,color=colour);ax.bar_label(bars,labels=[f'{v:.3f}' for v in vals],padding=4)
    ax.axhline(1,color='#555555',linestyle='--',linewidth=.8);ax.set_xticks(range(3),['Фитопланктон','Зоопланктон','Зообентос']);ax.set_ylim(0,3)
    ax.set_ylabel('Среднее2020 / среднее2019, безразмерное отношение');ax.set_title('Селенгинское мелководье: сентябрьские опубликованные агрегаты');ax.legend()
    fig.text(.05,.025,'Источники:2019 PDF44–45;2020 PDF43–44. Для фитопланктона2020 — таблица.\nНе унифицированы станции/веса/методы. Не тренд, значимость или масса отдельного организма.',fontsize=9)
    fig.tight_layout(rect=(0,.13,1,1));save(fig,'selenga-published-aggregate-contrasts.svg')
    with (root/'datasets/sprint17_bap_month_inventory.csv').open() as stream:months=list(csv.DictReader(stream))
    fig,ax=plt.subplots(figsize=(9,5));bars=ax.bar([r['month'] for r in months],[int(r['listed_station_month_exceedances']) for r in months],color='#7b4d80');ax.bar_label(bars,padding=3)
    ax.set_ylim(0,6);ax.set_xlabel('Календарный месяц2024, только месяцы опубликованного списка');ax.set_ylabel('Число перечисленных станционно-месячных случаев')
    ax.set_title('БЭЗ:14 опубликованных превышений месячным бенз(а)пиреном10ПДКс.с.')
    fig.text(.05,.025,'Источник: доклад2024 PDF145; Улан-Удэ,Селенгинск,Петровск-Забайкальский.\nЭто не все пробы и не пять коротких эпизодовВЗ. Нет знаменателя для оценки сезонного риска.',fontsize=9)
    fig.tight_layout(rect=(0,.13,1,1));save(fig,'listed-bap-exceedance-calendar.svg')

if __name__=='__main__':build()
