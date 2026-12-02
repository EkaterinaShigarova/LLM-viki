"""Plot the sensitivity of publication aggregates without ecosystem trend lines."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parents[1]

def build(root=ROOT,output=None):
 root=Path(root);output=Path(output or root/'docs/figures/sprint20');output.mkdir(parents=True,exist_ok=True)
 plt.rcParams.update({'font.family':'DejaVu Sans','svg.hashsalt':'sprint20-publication-sensitivity'})
 with (root/'datasets/sprint20_recalculations.csv').open() as f:c={r['calculation_id']:r for r in csv.DictReader(f)}
 fig,axes=plt.subplots(1,2,figsize=(11,5))
 values=[float(c['fire-3-'+m+'-ratio']['result']) for m in ['count','area']]
 b=axes[0].bar(['Число пожаров','Пройденная площадь'],values,color=['#2878a0','#b06931']);axes[0].bar_label(b,labels=[f'{v:.3f}' for v in values],padding=4);axes[0].set_ylabel('Отношение 2019 / 2018, 1');axes[0].set_ylim(0,13);axes[0].set_title('БПТ: два разных пожарных показателя')
 vals=[float(c[k]['result']) for k in ['land-published-total-difference','land-roster-sensitivity']]
 b=axes[1].bar(['Опубликованные\nитоги','Без строки Муйского\nрайона 2019'],vals,color=['#2878a0','#b06931']);axes[1].bar_label(b,labels=[f'{v:.0f}' for v in vals],padding=4);axes[1].axhline(0,color='#555555',linewidth=.8);axes[1].set_ylabel('Разность 2019 − 2015, га');axes[1].set_ylim(-5600,4000);axes[1].set_title('Угодья: чувствительность к перечню')
 fig.text(.04,.025,'Источники:2019 PDF146–148;2015 PDF138;2019 PDF139. Муниципалитеты целиком.\nСправа — диагностическое исключение строки,не исправленный ряд постоянной территории.\nСлева — зарегистрированные пожары/площадь огня,не погибшие насаждения. Причины не установлены.',fontsize=9)
 fig.tight_layout(rect=(0,.19,1,1));p=output/'publication-sensitivity.svg';fig.savefig(p,metadata={'Date':None});plt.close(fig);p.write_text('\n'.join(l.rstrip() for l in p.read_text().splitlines())+'\n')

if __name__=='__main__':build()
