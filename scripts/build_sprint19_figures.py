"""Plot compatible-in-scope publication comparisons without a continuous trend."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parents[1]

def build(root=ROOT,output=None):
 root=Path(root);output=Path(output or root/'docs/figures/sprint19');output.mkdir(parents=True,exist_ok=True)
 plt.rcParams.update({'font.family':'DejaVu Sans','svg.hashsalt':'sprint19-malo-publication-ratios'})
 with (root/'datasets/sprint19_recalculations.csv').open() as f:c={r['calculation_id']:r for r in csv.DictReader(f)}
 fig,axes=plt.subplots(1,2,figsize=(11,5))
 for ax,g,label in zip(axes,['phyto','zoo'],['Фитопланктон','Общий зоопланктон']):
  for offset,ind,name,color in [(-.18,'abundance','Численность','#2878a0'),(.18,'biomass','Биомасса','#b06931')]:
   vs=[float(c[f'malo{a}-{b}-september-{g}-{ind}']['result']) for a,b in [(2021,2022),(2022,2023)]]
   bars=ax.bar([i+offset for i in range(2)],vs,width=.34,label=name,color=color);ax.bar_label(bars,labels=[f'{v:.3f}' for v in vs],padding=4)
  ax.axhline(1,color='#555555',linestyle='--',linewidth=.8);ax.set_xticks([0,1],['2022 / 2021','2023 / 2022']);ax.set_ylim(0,5);ax.set_title(label);ax.set_ylabel('Отношение опубликованных сентябрьских средних, 1');ax.legend()
 fig.suptitle('Малое Море: разные направления опубликованных агрегатов')
 fig.text(.04,.025,'Источники:2021 PDF54;2023 PDF56/58 (2022 —ретроспектива). Три названные станции.\nНе унифицированы полные координаты,горизонты,веса и протоколы. Не тренд,значимость или масса особи.',fontsize=9)
 fig.tight_layout(rect=(0,.14,1,.95));p=output/'malo-september-publication-contrasts.svg';fig.savefig(p,metadata={'Date':None});plt.close(fig);p.write_text('\n'.join(l.rstrip() for l in p.read_text().splitlines())+'\n')

if __name__=='__main__':build()
