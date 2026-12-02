"""Rebuild Sprint18 bounded audits and publication-aggregate comparisons, without new canonical observations."""
import argparse
import json
import re
from decimal import Decimal
from pathlib import Path
from scripts.build_sprint16 import ROOT,read_csv
from scripts.build_sprint13 import load,digest,write

def validate_record(r):
    units={('phyto','abundance'):'тыс. кл/л',('phyto','biomass'):'мг/м³',('zoo','abundance'):'тыс. экз/м³',('zoo','biomass'):'мг/м³',('benthos','abundance'):'экз/м²',('benthos','biomass'):'г/м²',('bacteria','abundance'):'кл/мл',('air','listed_cases'):'опубликованных случаев',('air','бенз(а)пирен'):'ПДКсредн.сут.'}
    if r['unit']!=units.get((r['group'],r['indicator'])):raise ValueError('Indicator/unit mismatch')
    expected='city_annual_listed_monthly_exceedance_count' if r['indicator']=='listed_cases' else 'city_maximum_monthly_mean' if r['group']=='air' else 'district_mean'
    if r['statistic']!=expected:raise ValueError('Statistical scope mismatch')
    if r['group']=='air' and r['station']!='not individually resolved':raise ValueError('Unverified station attribution')
    if r['group']!='air' and r['observation_period'] not in {str(r['observation_year'])+'-'+str(m).zfill(2) for m in [3,6,9]}:raise ValueError('Season missing or invalid')
    if not r['observation_period'].startswith(str(r['observation_year'])):raise ValueError('Year mismatch')
    if Decimal(r['value_numeric'])!=Decimal(r['value_original'].replace(',','.')):raise ValueError('Original precision changed')

def ratio_values(rs):
    if len(rs)!=2 or len({(r['group'],r['indicator'],r['unit'],r['statistic'],r['territory']) for r in rs})!=1:raise ValueError('Incompatible dimensions or aggregates')
    return Decimal(rs[1]['value_numeric'])/Decimal(rs[0]['value_numeric'])

def build(root=ROOT, output=None, require_local=False):
    root = Path(root); output = Path(output or root/'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root/'config/sources.json')['sources']}
    audit = load(root/'datasets/sprint18_note_audit.json')['notes']
    prior = read_csv(root/'datasets/sprint17_review_queue.csv')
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
    write(output,'sprint18_note_audit.csv',audit)
    write(output,'sprint18_review_queue.csv',[r for r in prior if r['note_path'] not in reviewed])
    write(output,'sprint18_visual_inventory.csv',visuals)
    records=load(root/'datasets/sprint18_source_extracts.json')['records']
    if len({r['record_id'] for r in records})!=len(records):raise ValueError('Duplicate record IDs')
    for r in records:
        validate_record(r);s=sources[r['source_id']]
        if s['sha256']!=r['source_sha256'] or s['report_year']!=r['document_year'] or not 1<=r['physical_page']<=s['pages']:raise ValueError('Source version/page mismatch')
        context=re.sub(r'\s+',' ',r['exact_source_quote'])
        pattern=r'(?<![\d,.])'+r'[ \u00a0]*'.join(map(re.escape,r['value_original']))+r'(?!\d|[,.]\d)'
        if not re.search(pattern,context):raise ValueError('Value absent from quote: '+r['record_id'])
        if require_local and r['exact_source_quote']!=load(root/'data/processed'/r['source_sha256']/'pages'/f'{r["physical_page"]:04}.json')['text']:raise ValueError('Source quotation changed')
    write(output,'sprint18_publication_records.csv',records)
    by_id={r['record_id']:r for r in records};calc=[];comp=[]
    def compare(name,ids,status,reason):
        rs=[by_id['s18-'+k] for k in ids]
        comp.append(dict(comparison_id=name,input_record_ids=[r['record_id'] for r in rs],status=status,reason=reason,
            source_ids=[r['source_id'] for r in rs],source_sha256=[r['source_sha256'] for r in rs],pages=[r['physical_page'] for r in rs],
            years=[r['observation_year'] for r in rs],periods=[r['observation_period'] for r in rs],territories=[r['territory'] for r in rs],
            stations=[r['station'] for r in rs],depths=[r['depth'] for r in rs],groups=[r['group'] for r in rs],units=[r['unit'] for r in rs],statistics=[r['statistic'] for r in rs],methods=[r['method'] for r in rs],norms=[r['norm_reference'] for r in rs]))
    def ratio(name,ids,limit):
        rs=[by_id['s18-'+k] for k in ids]
        calc.append(dict(calculation_id=name,input_record_ids=[r['record_id'] for r in rs],formula='second / first',numerator=rs[1]['value_numeric'],denominator=rs[0]['value_numeric'],result=str(ratio_values(rs)),unit='1',limitations=limit))
    for group,month in [('phyto',6),('zoo',6),('zoo',9)]:
        for indicator in ['abundance','biomass']:
            ids=[f'north-{y}-{month}-{group}-{indicator}' for y in [2019,2020]];name=f'north2019-2020-{month}-{group}-{indicator}'
            reason='Same named110km2 district and calendar month/group/unit; full station membership, sampling and weights not matched. Published district averages only; no paired-sample inference or trend.'
            ratio(name,ids,reason);compare(name,ids,'partially comparable',reason)
    for indicator in ['abundance','biomass']:
        ids=[f'north-2020-{m}-zoo-{indicator}' for m in [6,9]];name='north2020-season-'+indicator
        reason='June and September district summaries; station identities/weights and biological composition can differ. Biomass503.22→257.20 contradicts prose increase; no erratum or individual mass inference.'
        ratio(name,ids,reason);compare(name,ids,'partially comparable',reason)
    for ver in ['table','prose']:
        ids=['north-2019-6-bacteria-'+ver,'north-2020-6-bacteria'];name='north-bacteria-sensitivity-'+ver
        reason='Alternative2019 means399(table) or254(prose);2020=1149. Arithmetic sensitivity of publication choice, not two independent ecological estimates.'
        ratio(name,ids,reason);compare(name,ids,'insufficient evidence',reason)
    for scope in ['control','background']:
        for ind in ['abundance','biomass']:
            ids=[f'kos-{y}-{scope}-{ind}' for y in [2019,2020]];name=f'kos2019-2020-{scope}-{ind}'
            reason='March, same Petersen0.025m2, but changed depths: control19–146→40–141m; background35–80→20–109m. Unpaired published means; no standardised treatment effect, no organism mass or whole-lake trend.'
            ratio(name,ids,reason);compare(name,ids,'partially comparable',reason)
    counts=[r for r in records if r['indicator']=='listed_cases']
    calc.append(dict(calculation_id='air2019-sum-listed-cases',input_record_ids=[r['record_id'] for r in counts],formula='2+5+5+8+8+4',numerator='',denominator='',result=str(sum(int(r['value_numeric']) for r in counts)),unit='опубликованных случаев',limitations='Sum of reported city case counts; no source station IDs or month calendar. Not unique station-month observations, days, short episodes or exceedance frequency. Arithmetic already mentioned in old note; clarified unit is the Sprint18 contribution.'))
    compare('air2019-monthly-versus-short',[r['record_id'][4:] for r in records if r['group']=='air'],'not comparable','Counts of reported monthly threshold cases and maxima of monthly means cannot become short-term episodes or be pooled as independent concentration observations; denominators/station IDs unknown.')
    # Compare existing published table cells, never duplicate them as new independent samples.
    publication_checks=[]
    def number_tokens(s):return re.findall(r'\d+(?:[,.]\d+)?',s)
    def key(r):
        period=r['period_printed'].lower();month=next((m for word,m in [('июнь','VI'),('сентябрь','IX')] if word in period),period)
        scope=r['scope'].replace('ё','е').replace('Площадь зоны загрязнения','Площадь зоны')
        indicator=r['indicator'].replace('Бактериопланктон','Гетеротрофы воды')
        return (indicator,scope,month)
    for prefix_name in ['kos','north']:
        left_name=f'{prefix_name}_hydrobiology_2018_2019.csv';right_name=f'{prefix_name}_hydrobiology_2019_2020.csv'
        left=[r for r in read_csv(root/'datasets'/left_name) if r.get('observation_year','2019' if '2019' in r['period_printed'] else '')=='2019']
        right=[r for r in read_csv(root/'datasets'/right_name) if r.get('observation_year','2019' if '2019' in r['period_printed'] else '')=='2019']
        lm={key(r):r for r in left};rm={key(r):r for r in right}
        if len(lm)!=len(left) or len(rm)!=len(right) or lm.keys()!=rm.keys():raise ValueError('Publication cell identity/period selection changed')
        for i,k in enumerate(sorted(lm),1):
            l,r=lm[k],rm[k];lv=l.get('raw_cell','');rv=r.get('value_printed',r.get('raw_cell',''))
            publication_checks.append(dict(comparison_id=f'{prefix_name}-2019-republished-{i}',original_dataset=left_name,republication_dataset=right_name,
                original_source_id=l['source_id'],republication_source_id=r['source_id'],original_sha256=l['source_sha256'],republication_sha256=r['source_sha256'],
                original_page=l['pdf_page'],republication_page=r['pdf_page'],indicator=k[0],scope=k[1],territory=l['territory'],
                original_period=l['period_printed'],republication_period=r['period_printed'],original_value=lv,republication_value=rv,
                original_unit=l['unit_printed'],republication_unit=r['unit_printed'],same_published_value=number_tokens(lv)==number_tokens(rv),same_printed_unit=l['unit_printed']==r['unit_printed'],
                limitation='104 matched publication cells including blanks; not104 independent measurements. Scientific key includes indicator, spatial scope and month. Header scale conflicts retained; no official correction inferred.'))
    write(output,'sprint18_republication_checks.csv',publication_checks)
    write(output,'sprint18_recalculations.csv',calc);write(output,'sprint18_comparability.csv',comp)
    claims=load(root/'datasets/scientific_review_claims.json')['claims'];chains=[]
    for r in audit:
        n=notes[r['note_path']];linked=[c for c in claims if c['article'] in n['articles'] and any(e['source_id']==n['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        chains.append(dict(note_path=n['path'],note_sha256=n['sha256'],source_id=n['source_id'],source_sha256=n['source_sha256'],checked_pages=r['checked_pages'],status=r['new_status'],scope=r['scope'],articles=n['articles'],matching_claim_ids=[c['id'] for c in linked],new_matching_claim_ids=[c['id'] for c in linked if c['id'].startswith('sprint18-')],limitation='Article/source/page match, not proof of all paragraphs or independent scientific peer review.'))
    write(output,'sprint18_evidence_chain.csv',chains)
    if require_local:
        import fitz
        for s in sources.values():
            path=root/'data/raw'/(s['sha256']+'.pdf')
            if digest(path)!=s['sha256'] or path.stat().st_size!=s['bytes']:raise ValueError('Original PDF changed')
            with fitz.open(path) as doc:
                if len(doc)!=s['pages']:raise ValueError('Page count changed')
    return dict(notes_checked=len(audit),notes_pending=len(prior)-len(audit),complete=sum(r['new_status']=='complete' for r in audit),publication_records=len(records),calculations=len(calc),comparisons=len(comp),republication_checks=len(publication_checks),unique_pages=len({(r['source_id'],p) for r in audit for p in r['checked_pages']}),tables=len(visuals))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--require-local',action='store_true');args=parser.parse_args();print(json.dumps(build(require_local=args.require_local),ensure_ascii=False,indent=2))
