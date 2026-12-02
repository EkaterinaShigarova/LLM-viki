"""Reproduce checked publication versions and audit decisions, without changing canonical observations."""
import argparse
from collections import defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
from scripts.build_sprint13 import write, load, digest, decimal

ROOT=Path(__file__).resolve().parents[1]

def number(cell):
    value=re.sub(r'^(?:max|min)\s*','',cell or '').strip()
    return decimal(value)

def build(root=ROOT,output=None,require_local=False):
    root=Path(root);output=Path(output or root/'datasets');output.mkdir(parents=True,exist_ok=True)
    sources={s['id']:s for s in load(root/'config/sources.json')['sources']}
    source_input=load(root/'datasets/sprint14_source_tables.json')
    tables=source_input['tables']
    prose=source_input['prose_values']
    for r in prose:
        if r['source_sha256']!=sources[r['source_id']]['sha256'] or decimal(r['value_numeric'])!=decimal(r['value_original'].replace(' ','')):raise ValueError('Prose value/version mismatch')
        if require_local:
            p=load(root/'data/processed'/r['source_sha256']/'pages'/f'{r["physical_page"]:04}.json')
            if r['exact_source_quote'] not in p['text']:raise ValueError('Prose excerpt absent')
            if not re.search(r'(?<![\d,.])'+re.escape(r['value_original'].replace(' ',''))+r'(?![\d,.])',re.sub(r'\s+','',p['text'])):raise ValueError('Prose number absent')
    write(output,'sprint14_prose_records.csv',prose)
    audit=load(root/'datasets/sprint14_note_audit.json')['notes']
    prior=load(root/'datasets/sprint13_note_audit.json')['notes']
    cohort={r['note_path'] for r in prior if r['verification_status']=='pending_source_review'}
    if len({r['note_path'] for r in audit})!=len(audit) or not {r['note_path'] for r in audit}<=cohort:
        raise ValueError('Audit duplicates or reviews outside the pending source cohort')
    if len({t['table_id'] for t in tables})!=len(tables):raise ValueError('Duplicate table ID')
    if require_local:
        import fitz
        for s in sources.values():
            p=root/'data/raw'/(s['sha256']+'.pdf')
            if digest(p)!=s['sha256'] or p.stat().st_size!=s['bytes']:raise ValueError('Original PDF changed')
            with fitz.open(p) as doc:
                if len(doc)!=s['pages']:raise ValueError('Original page count changed')
    rows=[];hydro=[];deposition=[]
    for t in tables:
        s=sources[t['source_id']]
        if t['source_sha256']!=s['sha256'] or t['document_year']!=s['report_year']:raise ValueError('Table version/year mismatch')
        if require_local:
            p=load(root/'data/processed'/s['sha256']/'pages'/f'{t["physical_page"]:04}.json')
            if t['exact_page_context']!=p['text']:raise ValueError('Table page context differs from source')
            if 'native_unsorted_context' in t:
                with fitz.open(root/'data/raw'/(s['sha256']+'.pdf')) as pdf:
                    if pdf[t['physical_page']-1].get_text(sort=False)!=t['native_unsorted_context']:raise ValueError('Native PDF row context differs')
                for annual in t['annual_rows']:
                    block=annual.get('exact_native_row_block','')
                    if not block or block not in t['native_unsorted_context']:raise ValueError('Annual row block missing from PDF')
                    context=' '.join(t['native_unsorted_context'].split())
                    if str(annual['year'])+' год '+' '.join(block.split()) not in context:raise ValueError('Annual block assigned to another year')
                    # Reject swapped extrema/ranges even when both numbers occur on the page.
                    cursor=0
                    for key in ['monthly_range','monthly_upper','daily_range','daily_upper','monthly_lower','daily_lower']:
                        value=annual[key]
                        match=re.search(r'(?<![\d,.])'+re.escape(value)+r'(?![\d,.])',block[cursor:])
                        if not match:raise ValueError('Annual column ordering differs from source row')
                        cursor+=match.end()
            if t['source_grid_index'] is not None:
                grid=p['tables'][t['source_grid_index']]['rows']
                h=hashlib.sha256(json.dumps(grid,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
                if h!=t['source_grid_sha256']:raise ValueError('Machine grid version changed')
                if t['layout_status'] in {'native_grid_visually_checked','raw_grid_plus_verified_annual_rows'} and t['rows']!=grid:raise ValueError('Checked source grid changed')
            # Manual reconstruction is explicitly registered and supported by exact printed tokens.
            if t['layout_status']!='native_grid_visually_checked':
                for row in t['rows'][1:]:
                    for cell in row:
                        if not cell:continue
                        for v in re.findall(r'(?<!\d)\d+,\d+(?!\d)',cell):
                            if not re.search(r'(?<![\d,.])'+re.escape(v)+r'(?![\d,.])',p['text']):
                                raise ValueError(f'Manual grid contains a number absent from its original page: {t["table_id"]} {v}')
        for k,r in enumerate(t['rows']):
            rows.append(dict(table_id=t['table_id'],source_id=t['source_id'],source_sha256=t['source_sha256'],document_year=t['document_year'],physical_page=t['physical_page'],table_or_figure=t['table_or_figure'],row_index=k,cells_original=r,scope=t['scope'],layout_status=t['layout_status'],footnotes=t['footnotes']))
        if t['table_or_figure']=='1.1.1.1.1':
            for r in t['annual_rows']:
                year=r['year']
                for block in ['monthly','daily']:
                    for field,key in [('published_range','range'),('upper','upper'),('lower','lower')]:
                        value=r[block+'_'+key]
                        v=number(value)
                        if v is None:raise ValueError('Unparseable published hydrology value')
                        if require_local:
                            context=r.get('exact_native_row_block',t['native_unsorted_context'])
                            if value not in context:raise ValueError('Annual value missing from its source row block')
                        period=r[block+'_'+key+'_period'] if field!='published_range' else str(year)
                        # Remove PDF layout padding at line ends only; exact row blocks remain in source JSON.
                        period='\n'.join(line.rstrip() for line in period.splitlines())
                        hydro.append(dict(record_id=f"{t['table_id']}-{year}-{block}-{field}",source_id=t['source_id'],source_sha256=t['source_sha256'],document_year=t['document_year'],observation_year=year,physical_page=t['physical_page'],table_or_figure=t['table_or_figure'],row_index=f'annual:{year}',column_index=block+'_'+key,territory='озеро Байкал',statistic=block+'_'+field,value_original=value,value_numeric=str(v),unit='см' if field=='published_range' else 'м ТО',period_original=period,limitations='Publication version, not independent samples. Monthly extrema/daily extrema and printed differences remain separate. Historical errors retained.'))
        if t['layout_status']=='exact_printed_figure_grid_visually_transcribed':
            if require_local:
                context=' '.join(t['exact_page_context'].split())
                for row in t['rows'][1:]:
                    if ' '.join(row[1:]) not in context:raise ValueError('Printed figure row/year alignment differs from source')
            for k,row in enumerate(t['rows'][1:],1):
                for j,value in enumerate(row[1:],1):
                    v=decimal(value)
                    if v is None:raise ValueError('Deposition grid missing/invalid numeric value')
                    deposition.append(dict(record_id=f"{t['table_id']}-r{k}-c{j}",source_id=t['source_id'],source_sha256=t['source_sha256'],document_year=2025,observation_year=2016+j,physical_page=t['physical_page'],table_or_figure=t['table_or_figure'],station=t['scope'].split('station=')[1].split(';')[0],indicator_original=row[0],value_original=value,value_numeric=str(v),unit='т/(км²·год)',statistic='published_annual_areal_deposition',row_index=k,column_index=j,limitations='Exact printed figure grid, not digitised curve. No sampling frequency, uncertainty or complete annual aggregation method. Sulfate/N are nested in mineral matter; do not double count.'))
    for data in [hydro,deposition]:
        if len({r['record_id'] for r in data})!=len(data):raise ValueError('Duplicate numeric publication record ID')
    write(output,'sprint14_table_rows.csv',rows)
    write(output,'sprint14_hydrology_versions.csv',hydro)
    write(output,'sprint14_atmospheric_deposition.csv',deposition)
    calculations=[];comparisons=[]
    def calc(cid,ids,formula,result,unit,limit):
        calculations.append(dict(calculation_id=cid,input_record_ids=ids,formula=formula,result=str(result),unit=unit,limitations=limit))
    hlookup={(r['document_year'],r['observation_year'],r['statistic']):r for r in hydro}
    for doc,year in sorted({(r['document_year'],r['observation_year']) for r in hydro}):
        for block in ['monthly','daily']:
            upper,lower,published=[hlookup[doc,year,block+'_'+field] for field in ['upper','lower','published_range']]
            actual=(Decimal(upper['value_numeric'])-Decimal(lower['value_numeric']))*100
            calc(f'hydro-{doc}-{year}-{block}',[r['record_id'] for r in [upper,lower,published]],'(upper_m - lower_m) * 100 - published_range_cm',actual-Decimal(published['value_numeric']),'см','Zero means arithmetic consistency only, not measurement validation. Nonzero does not identify which printed value is wrong.')
    versions=defaultdict(list)
    for r in hydro:versions[r['observation_year'],r['statistic']].append(r)
    def comp(cid,left,right,status,reason):
        comparisons.append(dict(comparison_id=cid,left_record_id=left['record_id'],right_record_id=right['record_id'],left_source_id=left['source_id'],right_source_id=right['source_id'],left_sha256=left['source_sha256'],right_sha256=right['source_sha256'],left_pdf_page=left['physical_page'],right_pdf_page=right['physical_page'],left_document_year=left['document_year'],right_document_year=right['document_year'],left_observation_year=left['observation_year'],right_observation_year=right['observation_year'],left_value_original=left['value_original'],right_value_original=right['value_original'],left_unit=left['unit'],right_unit=right['unit'],left_statistic=left['statistic'],right_statistic=right['statistic'],status=status,reason=reason))
    for (year,stat),rs in sorted(versions.items()):
        rs.sort(key=lambda r:r['document_year'])
        for left,right in zip(rs,rs[1:]):
            if left['value_numeric']!=right['value_numeric']:
                comp(f'hydro-republication-{left["document_year"]}-{right["document_year"]}-{year}-{stat}',left,right,'partially comparable','Same labelled observation year/statistic/units in repeated publication. Different printed values retained; no documented erratum or primary series. This is version comparison, not environmental change.')
    dep={(r['station'],r['observation_year'],r['indicator_original']):r for r in deposition}
    for station in sorted({r['station'] for r in deposition}):
        for indicator in sorted({r['indicator_original'] for r in deposition}):
            left,right=dep[station,2024,indicator],dep[station,2025,indicator]
            comp(f'deposition-{station}-{indicator}',left,right,'partially comparable','Same named station, annual statistic and printed unit within one retrospective grid. Sampling and year aggregation methods not fully specified; no lake-wide inference.')
            calc(f'deposition-delta-{station}-{indicator}',[left['record_id'],right['record_id']],'2025 - 2024',Decimal(right['value_numeric'])-Decimal(left['value_numeric']),right['unit'],'Difference of published aggregates, not a causal effect or established trend.')
        for year in range(2017,2026):
            rs=[dep[station,year,key] for key in ['Сумма минеральных веществ','Органические вещества','Труднорастворимые вещества','Сумма мин.,орг. и ТРВ']]
            result=sum(Decimal(r['value_numeric']) for r in rs[:3])-Decimal(rs[3]['value_numeric'])
            calc(f'deposition-closure-{station}-{year}',[r['record_id'] for r in rs],'mineral + organic + sparingly_soluble - published_total',result,rs[0]['unit'],'Rounding differences preserved; sulfate/mineral N are not added a second time.')
    ship=next(t for t in tables if t['table_or_figure']=='1.3.7.1.2')
    for j in range(1,11):
        for name,indices in [('all_water',[1,3,5]),('oily_water',[2,4,6])]:
            vs=[Decimal(ship['rows'][i][j].replace(' ','').replace(',','.')) for i in indices]
            calc(f'ship-closure-{2012+j}-{name}',[f'{ship["table_id"]}:r{i}:c{j}' for i in indices],'own_fleet + other_fleet - published_total',vs[0]+vs[1]-vs[2],'т воды','Nested oily-water category is not mass of oil. Printed category threshold15% retained; no guessed correction.')
    areas={r['indicator']:r for r in prose if r['statistic']=='published_area'}
    ordered=[areas[k] for k in ['all_hunting_land','assigned_hunting_land','public_hunting_land']]
    calc('hunting-area-unallocated',[r['record_id'] for r in ordered],'all - assigned - public',Decimal(ordered[0]['value_numeric'])-Decimal(ordered[1]['value_numeric'])-Decimal(ordered[2]['value_numeric']),'тыс. га','Difference does not prove which category or printed value is incomplete; no inferred allocation.')
    fleet=next(t for t in tables if t['table_or_figure']=='1.3.7.1.1')
    parts=[Decimal(v) for v in fleet['rows'][3][9].splitlines()]
    calc('fleet2021-character-total',[fleet['table_id']+':r3:c9'],'passenger + activity - published_total',parts[0]+parts[1]-parts[2],'судов','Confirms previously registered293/393 conflict; does not resolve it.')
    write(output,'sprint14_arithmetic_checks.csv',calculations)
    write(output,'sprint14_comparability.csv',comparisons)
    for r in audit:
        if r['new_status'] not in {'partial','complete'} or not r['checked_pages'] or not r['scope']:
            raise ValueError('Audit needs explicit reading/scope')
        if r['source_sha256']!=sources[r['source_id']]['sha256']:raise ValueError('Audit source hash')
        if require_local:
            for e in r['evidence']:
                p=load(root/'data/processed'/r['source_sha256']/'pages'/f'{e["page"]:04}.json')
                if not e['quote'] or e['quote'] not in p['text']:raise ValueError('Audit excerpt missing')
    write(output,'sprint14_note_audit.csv',audit)
    write(output,'sprint14_visual_inventory.csv',[dict(source_id=r['source_id'],source_sha256=r['source_sha256'],document_year=r['document_year'],note_path=r['note_path'],**v) for r in audit for v in r['visual_elements']])
    reviewed={r['note_path'] for r in audit}
    pending=[r for r in prior if r['note_path'] in cohort-reviewed]
    registered={n['path']:n for n in load(root/'datasets/knowledge_notes.json')['notes']}
    write(output,'sprint14_review_queue.csv',[dict(note_path=r['note_path'],source_id=r['source_id'],document_year=r['document_year'],registered_pages=registered[r['note_path']]['pages'],next_step='Original reading, visual table/figure check and justified scope decision; no automatic completion.') for r in pending])
    import csv
    def read_csv(path):
        with path.open() as stream:return list(csv.DictReader(stream))
    coverage=read_csv(root/'datasets/sprint13_section_coverage.csv')
    by_note={r['note_path']:r for r in audit}
    for r in coverage:
        matched=[by_note[name] for name in r['notes'].split(';') if name in by_note and by_note[name]['new_status']=='complete']
        if r['coverage_status']=='complete' and matched:
            r['checked_tables']=matched[0]['checked_tables'];r['checked_figures']=matched[0]['checked_figures']
            r['limitation']+=' Sprint14 text scope: '+matched[0]['scope']
    write(output,'sprint14_section_coverage.csv',coverage)
    claims=load(root/'datasets/scientific_review_claims.json')['claims']
    chains=[]
    for r in audit:
        n=registered[r['note_path']]
        linked=[c for c in claims if c['article'] in n['articles'] and any(e['source_id']==r['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        table_ids=[t['table_id'] for t in tables if t['source_id']==r['source_id'] and t['physical_page'] in r['checked_pages']]
        chains.append(dict(note_path=r['note_path'],note_sha256=n['sha256'],source_id=r['source_id'],source_sha256=r['source_sha256'],checked_pages=r['checked_pages'],structured_table_ids=table_ids,structured_data_status='publication_table_or_figure_grid' if table_ids else 'qualitative_or_selected_prose; no fictitious measurements extracted',claim_ids=[c['id'] for c in linked],articles=n['articles'],source_chain_limit='Shared source pages locate evidence; each claim retains its own excerpt and scope. No claim of exhaustive atomisation.'))
    write(output,'sprint14_evidence_chain.csv',chains)
    canonical=[]
    for name in ['multiyear_environmental_records.csv','multiyear_activity_statistics.csv','multiyear_estimates.csv','multiyear_social_statistics.csv']:
        canonical.extend(read_csv(root/'datasets'/name))
    domains=[
        ('Уровень и водный баланс','hydrolog|water.balance|уровень|приток','Monthly/daily extrema, observed inflow and climatological balance are distinct. Nine original sections checked; canonical records unchanged.'),
        ('Речной сток','river|tributar|речной|сток рек','Discharge and chemical export need matching catchment, dates and units.'),
        ('Качество воды','water|hydrochemi|гидрохим|качество вод','Concentration, load, control-cross-section samples and campaigns are separate. 2024/2025 phenol disagreement remains.'),
        ('Подземные воды','groundwater|подземн','Station/aquifer/depth and seasonal level statistic are required; no new whole-series source review.'),
        ('Атмосферные загрязнители','air|атмосфер|воздух','Emission mass and ambient concentration are different populations and units.'),
        ('Радиация','radiation|радиац','Gamma dose, aerosol activity and deposition activity remain separate; networks differ.'),
        ('Снег и выпадения','snow|precipitation|deposition|снеж|выпаден','270 retrospective annual station cells transcribed separately; snow daily loads are not annual deposition or canonical duplicate samples.'),
        ('Климат','climate|temperature|климат|температур','Regional/seasonal/annual anomalies need a known common base; 2022 selected page checked.'),
        ('Донные отложения','sediment|донн|грунтов','Sediment mg/kg, pore-water mg/L and surface water cannot form one numerical series.'),
        ('Рыбные ресурсы','fish|omul|рыб|омул','Catch, limits, abundance estimates and recruitment are different statistics.'),
        ('Лесные пожары','forest.fire|пожар','Boundary, registered fire area and detection methods must agree.'),
        ('Выбросы промышленности','emission|выброс','Enterprise emission inventories cannot quantify ambient exposure without transport conditions.'),
        ('Сточные воды','wastewater|discharge|сброс|сточн','2021 table and change of statistical categories checked; volumes and pollutant masses remain separate.'),
        ('Туризм','tourism|tourist|турис|посетител','Visitors, accommodations, trips and programme participants have different denominators.'),
        ('Природоохранные мероприятия','governance|measures|funding|природоохран|финанс','Plan, funding, commissioning, operation and measured ecological effect are distinct stages.')]
    inventory=[]
    for title,pattern,limit in domains:
        rs=[r for r in canonical if re.search(pattern,' '.join(r.get(k,'') for k in ['dataset_id','indicator_original','sector']),re.I)]
        inventory.append(dict(domain=title,canonical_rows_matching_explicit_search=len(rs),observation_years=sorted({r['observation_year'] for r in rs if r.get('observation_year')}),dataset_ids=sorted({r['dataset_id'] for r in rs}),search_pattern=pattern,verification_level='registry_inventory; new source reading only for the explicitly audited20notes',comparability_limit=limit,scope_warning='Overlapping keyword inventory, not mutually exclusive domain totals or a claim that unmatched years are absent from the Wiki.'))
    write(output,'sprint14_series_inventory.csv',inventory)
    return dict(notes_checked=len(audit),notes_pending=len(pending),table_fragments_and_figure_grids=len(tables),table_rows=len(rows),hydrology_publication_values=len(hydro),deposition_values=len(deposition),arithmetic_checks=len(calculations),comparisons=len(comparisons))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--require-local',action='store_true');args=parser.parse_args()
    print(json.dumps(build(require_local=args.require_local),ensure_ascii=False,indent=2))
