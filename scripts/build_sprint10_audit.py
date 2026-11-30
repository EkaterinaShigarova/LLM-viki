"""Rebuild explicit coverage and inventory without inferring section completeness."""
import argparse
from collections import Counter
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
ROOT=Path(__file__).resolve().parents[1]
def read(path):
    return json.loads(path.read_text())
def csvrows(path):
    with path.open(newline='') as stream:return list(csv.DictReader(stream))
def save(path,rows):
    with path.open('w',newline='') as stream:
        writer=csv.DictWriter(stream,list(rows[0]),lineterminator='\n')
        writer.writeheader();writer.writerows(rows)
def build(root=ROOT,out=None,require_local=False):
    out=out or root/'datasets';out.mkdir(parents=True,exist_ok=True)
    sources=read(root/'config/sources.json')['sources']
    notes=read(root/'datasets/knowledge_notes.json')['notes']
    claims=read(root/'datasets/scientific_review_claims.json')['claims']
    issues=read(root/'datasets/scientific_review.json')['issues']
    matrix=[];pdf_checks=[];local_pages=0
    for source in sources:
        sid=source['id'];h=source['sha256'];pages=source['pages']
        if require_local:
            import pymupdf
            p=root/'data/raw'/f'{h}.pdf'
            with p.open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==h
            with pymupdf.open(p) as pdf:assert len(pdf)==pages and p.stat().st_size==source['bytes']
            pdf_checks.append(sid)
        group=[n for n in notes if n['source_id']==sid]
        existing=[r for r in csvrows(root/'datasets/coverage_matrix.csv') if r['source_id']==sid]
        specs=[('page',str(p),p,p) for p in range(1,pages+1)]
        specs += [('section',r['heading'],int(r['start_page']),int(r['candidate_end_page'])) for r in existing]
        for kind,label,start,end in specs:
            matched=[n for n in group if set(n['pages']) & set(range(start,end+1))]
            exact=[n for n in matched if n.get('reviewed_section',{}).get('start_page')==start
                   and n['reviewed_section']['end_page']==end and kind=='section'
                   and label.startswith(n['reviewed_section']['number']+'.')]
            refs=[c for c in claims if any(e['source_id']==sid and start<=e['page']<=end for e in c['evidence'])]
            related=[i['id'] for i in issues if any(e['source_id']==sid and start<=e['page']<=end for e in i.get('evidence',[]))]
            table_count=image_count=graphic_count=cache_count=0
            for p in range(start,end+1):
                cache=root/'data/processed'/h/'pages'/f'{p:04}.json'
                if cache.exists():
                    data=read(cache);cache_count+=1
                    table_count+=len(data.get('tables',[]));image_count+=len(data.get('images',[]))
                    graphic_count+=len(data.get('graphics',[]))
            if kind=='page':local_pages+=cache_count
            articles=sorted({a for n in matched for a in n['articles']})
            status='complete' if exact else 'partial' if matched else 'indexed_only' if kind=='section' else 'not_covered'
            if kind=='section' and source.get('wiki_page_ranges') and not any(a<=start<=b for a,b in source['wiki_page_ranges']):
                status='not_applicable'
            matrix.append(dict(source_id=sid,year=source['report_year'],document_pages=pages,row_kind=kind,
                heading=label,start_page=start,end_page=end,status=status,
                notes=' | '.join(n['path'] for n in (exact or matched)),
                articles=' | '.join(articles),claim_ids=' | '.join(c['id'] for c in refs),
                local_checkpoint_pages=cache_count,local_table_records=table_count,
                local_graphic_records=graphic_count,local_image_records=image_count,
                issue_ids=' | '.join(related),boundary_basis='explicit reviewed_section' if exact else 'physical page' if kind=='page' else 'historical detected heading',
                limitation='Общая страница частична. Машинная таблица или графика требует содержательной проверки. Графики и таблицы в кэше могут отсутствовать при наличии в PDF.'))
    save(out/'sprint10_coverage_matrix.csv',matrix)
    datasets={}
    for p in sorted((root/'datasets').iterdir()):
        if p.name=='multiyear_dataset_registry.json' or p.name.startswith('sprint10_') or p.suffix not in ('.csv','.json'):continue
        data=csvrows(p) if p.suffix=='.csv' else read(p)
        datasets[p.name]=dict(format=p.suffix[1:],rows=len(data) if isinstance(data,list) else None,
                            sha256=hashlib.sha256(p.read_bytes()).hexdigest())
    domains=[];priorities=[]
    combined=[]
    for filename in ['multiyear_environmental_records.csv','multiyear_activity_statistics.csv','multiyear_social_statistics.csv','multiyear_estimates.csv']:
        combined+=csvrows(root/'datasets'/filename)
    for index,(title,patterns,files) in enumerate(read(root/'config/sprint10_domains.json'),1):
        arts={'syntheses/'+a+'.md' for a in patterns.split('|')}
        ns=[n for n in notes if arts & set(n['articles'])]
        cs=[c for c in claims if c['article'] in arts]
        rows=[r for r in combined if re.search(files,r['dataset_id'],re.I)]
        years=sorted({n['report_year'] for n in ns})
        domains.append(dict(domain_id=index,domain=title,documents=len({n['source_id'] for n in ns}),
            report_years=';'.join(map(str,years)),notes=len(ns),articles=';'.join(sorted(arts)),
            selected_claims=len(cs),canonical_records=len(rows),candidate_datasets=';'.join(p for p in datasets if re.search(files,p,re.I)),
            evidence_type='Агрегаты докладов; первичные протоколы не установлены инвентаризацией.',
            verification='Сверка зарегистрированных выдержек агентом; требуется предметная рецензия.',
            gaps='Нужны границы неохваченных разделов, методы, станции и индивидуальные данные.',
            mapping_rule='Ручной словарь статей; наборы и канонические записи найдены по явному шаблону имени. Связь не удостоверяет полный охват темы.'))
        severity=3 if len(years)<4 else 2
        priorities.append(dict(rank=0,domain=title,ecological_significance=3,gap_severity=severity,
            source_availability=2,verifiable_result=2,score=3+severity+2+2,
            category='критически необходимые' if severity==3 else 'важные',
            action='Установить границы неохваченных разделов и проверить методы/станции для '+title,
            basis='Шкала 1–3, сумма четырёх критериев; экспертная приоритизация агента, не природоохранный рейтинг.'))
    for title in ['Получить оригиналы 10 зеркальных докладов','Получить журналы проб и паспорта станций','Связать акты КОС с эксплуатационными пробами']:
        priorities.append(dict(rank=0,domain=title,ecological_significance=3,gap_severity=3,source_availability=1,verifiable_result=3,score=10,
            category='зависящие от получения внешних документов',action=title,basis='Доступ зависит от ведомств; отсутствие первичных данных сохраняется.'))
    priorities.append(dict(rank=0,domain='Исторические вспомогательные страницы',ecological_significance=1,gap_severity=1,source_availability=3,verifiable_result=2,score=7,category='дополнительные',action='Уточнить приложения, библиографию и вспомогательные указатели.',basis='Сначала содержательные разделы.'))
    priorities.sort(key=lambda r:-r['score'])
    for i,r in enumerate(priorities,1):r['rank']=i
    save(out/'sprint10_domain_coverage.csv',domains);save(out/'sprint10_research_priorities.csv',priorities)
    level=[]
    for row in csvrows(root/'datasets/hydrology_levels_2024.csv'):
        if row['row_kind']!='annual_extrema' or not row['observation_year'].isdigit() or int(row['observation_year'])<2015:continue
        a=Decimal(row['max_m_literal'].replace(',','.'));b=Decimal(row['min_m_literal'].replace(',','.'))
        level.append(dict(year=row['observation_year'],source_id=row['source_id'],sha256=row['sha256'],physical_page=row['pdf_page'],
            max_m=str(a),min_m=str(b),range_cm=str((a-b)*100),printed_range_cm=row['printed_difference_cm'],
            formula='100 * (max_m - min_m)',unit='см',height_system=row['height_system'],
            scope='Годовые крайние среднесуточные отметки всего озера; не среднегодовой уровень.',
            limitation='Один ретроспективный выпуск. Спорные печатные размахи сохранены отдельно. Не объясняет климатическую причинность.'))
    save(out/'sprint10_level_ranges.csv',level)
    paths=list((root/'wiki/syntheses').glob('*.md'))
    stats=dict(documents=len(sources),physical_pages=sum(s['pages'] for s in sources),notes=len(notes),
        unique_note_pages=len({(n['source_id'],p) for n in notes for p in n['pages']}),
        articles=len(paths),domains=len(domains),canonical_records=len(combined),
        selected_claims=len(claims),claim_evidence_references=sum(len(c['evidence']) for c in claims),
        unique_claim_pages=len({(e['source_id'],e['page']) for c in claims for e in c['evidence']}),
        open_issues=sum(i['status'] not in ['resolved_in_wiki','resolved'] for i in issues),
        local_archives=len(list((root/'data/wiki_updates/versions').glob('*.md'))),
        local_checkpoints=local_pages,figures=len(list((root/'docs/figures').rglob('*.png'))),
        csv_files=sum(p.suffix=='.csv' for p in (root/'datasets').iterdir() if not p.name.startswith('sprint10_')),
        section_statuses=dict(Counter(r['status'] for r in matrix if r['row_kind']=='section')),
        untouched_pages=sum(r['status']=='not_covered' for r in matrix if r['row_kind']=='page'),
        verified_pdfs=len(pdf_checks),datasets=datasets)
    (out/'sprint10_inventory.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n')
    return stats
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path);p.add_argument('--require-local',action='store_true')
    a=p.parse_args();s=build(out=a.out,require_local=a.require_local);print(json.dumps({k:v for k,v in s.items() if k!='datasets'},ensure_ascii=False))
