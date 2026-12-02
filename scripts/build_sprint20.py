"""Rebuild Sprint20 bounded audits and publication arithmetic without altering canonical data."""
import argparse,json,re
from decimal import Decimal
from pathlib import Path
from scripts.build_sprint16 import ROOT,read_csv
from scripts.build_sprint13 import load,digest,write

def validate_record(r):
 if Decimal(r['value_numeric'])!=Decimal(r['value_original'].replace(',','.')):raise ValueError('Printed value changed')
 allowed={'fire_count':('шт.','annual_registered_count'),'burned_area':('тыс. га','annual_area_passed_by_fire'),'care_cutting_share':('%','published_pie_share')}
 if r['indicator'] in allowed and (r['unit'],r['statistic'])!=allowed[r['indicator']]:raise ValueError('Metric/unit/statistic mismatch')
 if r['indicator'].startswith('agricultural_land_') and (r['unit'],r['statistic'])!=('га','administrative_area'):raise ValueError('Land classification changed')
 if 'sturgeon' in r['indicator'] and r['indicator'].endswith('plan') and r['statistic']!='planned_juvenile_release':raise ValueError('Plan converted into actual release')
 if 'independent' not in r['record_role']:raise ValueError('Publication role missing')
 if r['observation_year']<r['document_year'] and not r['publication_version'].startswith('retrospective_'):raise ValueError('Retrospective publication treated as current observation')

def ratio_values(rs):
 if len(rs)!=2 or len({(r['indicator'],r['unit'],r['statistic'],r['territory']) for r in rs})!=1:raise ValueError('Incompatible metric/unit/statistic/territory')
 return Decimal(rs[1]['value_numeric'])/Decimal(rs[0]['value_numeric'])

def build(root=ROOT, output=None, require_local=False):
    root = Path(root); output = Path(output or root/'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root/'config/sources.json')['sources']}
    audit = load(root/'datasets/sprint20_note_audit.json')['notes']
    prior = read_csv(root/'datasets/sprint19_review_queue.csv')
    reviewed = {r['note_path'] for r in audit}
    if len(reviewed) != len(audit) or not reviewed <= {r['note_path'] for r in prior}:
        raise ValueError('Duplicate review or outside pending cohort')
    notes = {n['path']: n for n in load(root/'datasets/knowledge_notes.json')['notes']}
    visuals = []
    for r in audit:
        if r['new_status'] not in {'partial', 'complete'} or not r['scope']:
            raise ValueError('Explicit bounded decision required')
        if r['source_sha256'] != sources[r['source_id']]['sha256']:
            raise ValueError('Audit source version mismatch')
        if r['new_status'] == 'complete':
            b = notes[r['note_path']].get('reviewed_section', {})
            if (b.get('start_page') != min(r['checked_pages']) or b.get('end_page') != max(r['checked_pages'])
                    or not b.get('start_marker') or not b.get('end_marker')):
                raise ValueError('Complete requires original text boundaries')
            if require_local:
                import fitz
                with fitz.open(root/'data/raw'/(r['source_sha256']+'.pdf')) as pdf:
                    for field, page in [('start_marker',b['start_page']),('end_marker',b['end_page'])]:
                        if ' '.join(b[field].split()) not in ' '.join(pdf[page-1].get_text(sort=False).split()):
                            raise ValueError('Boundary absent from PDF')
        elements = r['visual_elements']
        if (sum(v['kind']=='table' for v in elements) != r['checked_tables']
                or sum(v['kind']=='figure' for v in elements) != r['checked_figures']):
            raise ValueError('Visual counts differ from explicit inventory')
        visuals.extend(dict(note_path=r['note_path'],source_id=r['source_id'], **v) for v in elements)
        if require_local:
            for e in r['evidence']:
                page = load(root/'data/processed'/r['source_sha256']/'pages'/f'{e["page"]:04}.json')
                if not e['quote'] or e['quote'] not in page['text']:
                    raise ValueError('Audit quotation absent from cached original')
    write(output,'sprint20_note_audit.csv',audit)
    write(output,'sprint20_review_queue.csv',[r for r in prior if r['note_path'] not in reviewed])
    write(output,'sprint20_visual_inventory.csv',visuals)
    records=load(root/'datasets/sprint20_source_extracts.json')['records']
    if len({r['record_id'] for r in records})!=len(records):raise ValueError('Duplicate record IDs')
    for r in records:
        validate_record(r);s=sources[r['source_id']]
        if s['sha256']!=r['source_sha256'] or s['report_year']!=r['document_year'] or not 1<=r['physical_page']<=s['pages']:raise ValueError('Source version/page mismatch')
        context=re.sub(r'\s+',' ',r['exact_source_quote'])
        pattern=r'(?<![\d,.])'+r'[ \u00a0]*'.join(map(re.escape,r['value_original']))+r'(?!\d|[,.]\d)'
        if not re.search(pattern,context):raise ValueError('Value absent from quote: '+r['record_id'])
        if require_local and r['exact_source_quote']!=load(root/'data/processed'/r['source_sha256']/'pages'/f'{r["physical_page"]:04}.json')['text']:raise ValueError('Source quotation changed')
    write(output,'sprint20_publication_records.csv',records)
    by_id={r['record_id']:r for r in records};calc=[];comp=[]
    def inputs(ids):return [by_id['s20-'+k] for k in ids]
    def compare(name,ids,status,reason):
        rs=inputs(ids);comp.append(dict(comparison_id=name,input_record_ids=[r['record_id'] for r in rs],status=status,reason=reason,source_ids=[r['source_id'] for r in rs],source_sha256=[r['source_sha256'] for r in rs],pages=[r['physical_page'] for r in rs],years=[r['observation_year'] for r in rs],territories=[r['territory'] for r in rs],stations=[r['station'] for r in rs],indicators=[r['indicator'] for r in rs],units=[r['unit'] for r in rs],statistics=[r['statistic'] for r in rs],norms=[r['norm'] for r in rs],methods=[r['method'] for r in rs]))
    def calculation(name,ids,formula,result,unit,limit):
        rs=inputs(ids);calc.append(dict(calculation_id=name,input_record_ids=[r['record_id'] for r in rs],input_values=[r['value_original'] for r in rs],formula=formula,result=str(result),unit=unit,limitations=limit))
    limit='Retrospective2018 and current2019 in the same2019 publication;2018 revised. Registered count and area passed by fire are separate aggregates,not dead stands or independent individual fires. Detection and boundaries not independently fixed.'
    for j in range(4):
        ratios={}
        for metric in ['count','area']:
            ids=[f'fire-{y}-{j}-{metric}' for y in [2018,2019]];ratios[metric]=ratio_values(inputs(ids));calculation(f'fire-{j}-{metric}-ratio',ids,'2019 / 2018',ratios[metric],'1',limit);compare(f'fire-{j}-{metric}',ids,'partially comparable',limit)
        ids=[f'fire-{y}-{j}-{m}' for y in [2018,2019] for m in ['area','count']]
        calculation(f'fire-{j}-area-per-registered-fire-ratio',ids,'(area2019/count2019)/(area2018/count2018)',ratios['area']/ratios['count'],'1',limit+' Ratio of aggregates,not median individual fire size or causal mechanism.')
    for y in [2018,2019]:
        for metric in ['count','area']:
            ids=[f'fire-{y}-{j}-{metric}' for j in range(4)];vs=[Decimal(r['value_numeric']) for r in inputs(ids)]
            calculation(f'fire-{y}-{metric}-sum-residual',ids,'sum(three regional subtotals)-published total',sum(vs[:3])-vs[3],inputs(ids)[0]['unit'],limit)
            for j in range(3):
                ids=[f'fire-{y}-{j}-{metric}',f'fire-{y}-3-{metric}'];v=inputs(ids);calculation(f'fire-{y}-{metric}-share-{j}',ids,'100*regional/total',100*Decimal(v[0]['value_numeric'])/Decimal(v[1]['value_numeric']),'%',limit)
    for y in [2015,2019]:
        for tag,names in [('regions',['irkutsk','buryatia','zabaikal']),('types',['arable','fallow','perennial','hay','pasture'])]:
            ids=[f'land-{y}-{n}' for n in names+['total']];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation(f'land-{y}-{tag}-sum-residual',ids,'sum(components)-published total',sum(vs[:-1])-vs[-1],'га','Arithmetic closure does not establish accuracy of cadastral boundaries or environmental state.')
    ids=['land-2015-total','land-2019-total'];vs=inputs(ids);diff=Decimal(vs[1]['value_numeric'])-Decimal(vs[0]['value_numeric']);calculation('land-published-total-difference',ids,'2019total-2015total',diff,'га','Different municipal roster; not a fixed-territory physical change.');compare('land2015-2019-roster',ids,'not comparable','Muysky row7070ha appears only2019; territorial history unavailable. Categories,agricultural land use and forest cover are different classifications.')
    calculation('land-roster-sensitivity',ids+['land2019-muysky'],'2019total-Muysky2019-2015total',diff-Decimal(by_id['s20-land2019-muysky']['value_numeric']),'га','Counterfactual roster sensitivity only; not a corrected constant-boundary series. Other municipal boundary changes are unknown.')
    ids=['forest-share-'+k for k in ['thinning','reconstruction','young']];calculation('forest2019-pie-sum',ids,'57+33+12',sum(Decimal(r['value_numeric']) for r in inputs(ids)),'%','Published figure sums to102%; no rescaling of source shares without original records.')
    ids=['fish-egg2015','fish-egg2016'];vs=inputs(ids);calculation('fish-eggs-change',ids,'100*(63.6/60.4-1)',100*(Decimal(vs[1]['value_numeric'])/Decimal(vs[0]['value_numeric'])-1),'%','Incubated eggs,not larvae released,survival or wild stock. Different annual cohorts.');compare('fish-eggs-annual',ids,'partially comparable','Same printed incubation stage and unit; cohort methods and completeness unavailable.')
    ids=['fish-sturgeon-total','fish-sturgeon-assignment'];vs=inputs(ids);calculation('fish-release-subset-residual',ids,'1044-1029',Decimal(vs[0]['value_numeric'])-Decimal(vs[1]['value_numeric']),'тыс. шт.','Difference total versus included assignment-related subset,not additional independent release;3g attached only to1029 subset.')
    compare('fish-eggs-versus-larvae',['fish-egg2016','fish-larvae'],'not comparable','Eggs incubated in autumn and larval release in same calendar year do not identify a common cohort. No survival ratio.')
    compare('fish-plan-versus-actual',['fish-sturgeon-plan','fish-sturgeon-assignment'],'insufficient evidence','0.9million initial plan versus1029thousand assignment-related release; revisions/acts unknown. No official performance percentage.')
    write(output,'sprint20_recalculations.csv',calc);write(output,'sprint20_comparability.csv',comp)
    air=load(root/'datasets/sprint20_air_comparability.json')['comparisons']
    if len({r['comparison_id'] for r in air})!=len(air):raise ValueError('Duplicate air comparison')
    for c in air:
        if c['status'] not in {'partially comparable','not comparable','insufficient evidence','directly comparable'}:raise ValueError('Unknown comparability status')
        for e in c['evidence']:
            s=sources[e['source_id']]
            if s['sha256']!=e['sha256']:raise ValueError('Air source version mismatch')
            if require_local and e['quote']!=load(root/'data/processed'/e['sha256']/'pages'/f'{e["page"]:04}.json')['text']:raise ValueError('Air evidence changed')
    write(output,'sprint20_air_comparability.csv',air)
    claims=load(root/'datasets/scientific_review_claims.json')['claims'];chains=[]
    for r in audit:
        n=notes[r['note_path']];linked=[c for c in claims if c['article'] in n['articles'] and any(e['source_id']==n['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        chains.append(dict(note_path=n['path'],note_sha256=n['sha256'],source_id=n['source_id'],source_sha256=n['source_sha256'],checked_pages=r['checked_pages'],status=r['new_status'],scope=r['scope'],articles=n['articles'],matching_claim_ids=[c['id'] for c in linked],new_matching_claim_ids=[c['id'] for c in linked if c['id'].startswith('sprint20-')],limitation='Article/source/page match, not proof of all paragraphs or independent scientific peer review.'))
    write(output,'sprint20_evidence_chain.csv',chains)
    if require_local:
        import fitz
        for s in sources.values():
            path=root/'data/raw'/(s['sha256']+'.pdf')
            if digest(path)!=s['sha256'] or path.stat().st_size!=s['bytes']:raise ValueError('Original PDF changed')
            with fitz.open(path) as doc:
                if len(doc)!=s['pages']:raise ValueError('Page count changed')
    return dict(notes_checked=len(audit),notes_pending=len(prior)-len(audit),complete=sum(r['new_status']=='complete' for r in audit),publication_records=len(records),calculations=len(calc),comparisons=len(comp),unique_pages=len({(r['source_id'],p) for r in audit for p in r['checked_pages']}),tables=sum(v["kind"]=="table" for v in visuals),figures=sum(v["kind"]=="figure" for v in visuals),air_comparisons=len(air))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--require-local',action='store_true');args=parser.parse_args();print(json.dumps(build(require_local=args.require_local),ensure_ascii=False,indent=2))
