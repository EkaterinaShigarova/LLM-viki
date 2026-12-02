"""Plot exact printed station totals; no lake-wide averaging or fitted trend."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
ROOT=Path(__file__).resolve().parents[1]

def build(root=ROOT,output=None):
    root=Path(root);output=Path(output or root/'docs/figures/sprint14');output.mkdir(parents=True,exist_ok=True)
    source=root/'datasets/sprint14_atmospheric_deposition.csv'
    with source.open() as stream:rows=[r for r in csv.DictReader(stream) if r['indicator_original']=='Сумма мин.,орг. и ТРВ']
    stations=sorted({r['station'] for r in rows})
    fig,ax=plt.subplots(figsize=(10,5.4),layout='constrained')
    for station in stations:
        group=sorted([r for r in rows if r['station']==station],key=lambda r:int(r['observation_year']))
        years=[int(r['observation_year']) for r in group]
        if years!=list(range(2017,2026)):raise ValueError('Do not silently connect missing years')
        ax.plot(years,[float(r['value_numeric']) for r in group],marker='o',label=station,linewidth=1.3,markersize=4)
    ax.set(xlabel='Год наблюдений',ylabel='Опубликованная сумма выпадений, т/(км²·год)',title='Пять станций Байкала: атмосферные выпадения, 2017–2025')
    ax.set_xticks(range(2017,2026));ax.set_ylim(bottom=0);ax.grid(alpha=.25);ax.legend(ncol=2,fontsize=9)
    fig.text(.01,-.055,'Источник: обзор Росгидромета за 2025, PDF157–158, точные сетки рис.4.12–4.16.\nСтанционные агрегаты; без площадного осреднения на озеро, интерполяции пропусков и теста тренда.',fontsize=8)
    path=output/'station-deposition-2017-2025.png';fig.savefig(path,dpi=160,bbox_inches='tight',metadata={'Software':'LLM-viki Sprint14; matplotlib'});plt.close(fig)
    metadata={'input_csv':'datasets/sprint14_atmospheric_deposition.csv','input_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'selected_indicator':'Сумма мин.,орг. и ТРВ','points':len(rows),'unit':'т/(км²·год)','observation_years':[2017,2025],'document_year':2025,'source_pdf_pages':[157,158],'method':'Plot exact printed annual totals for each named station. No imputed years, curve digitisation, spatial averaging or fitted trend.','limitations':'One retrospective publication; original sampling frequency, uncertainties, station representativity and full aggregation method are unspecified.','figure_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    (output/'metadata.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n')
    return metadata
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output');args=p.parse_args();print(json.dumps(build(output=args.output),ensure_ascii=False,indent=2))
