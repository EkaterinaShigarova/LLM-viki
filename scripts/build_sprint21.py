"""Rebuild Sprint21 source audits and bounded administrative comparisons."""
import argparse,json,re
from decimal import Decimal
from pathlib import Path
from scripts.build_sprint16 import ROOT,read_csv
from scripts.build_sprint13 import load,digest,write

def validate_record(r):
 if Decimal(r['value_numeric'])!=Decimal(r['value_original'].replace(',','.')):raise ValueError('Printed value changed')
 if r['observation_year']>r['document_year'] and not r['statistic'].startswith('planned_'):raise ValueError('Future plan converted to observation')
 if r['observation_year']<r['document_year'] and not r['publication_version'].startswith('retrospective_'):raise ValueError('Retrospective year lost')
 if r['indicator']=='bod_load' and (r['unit'],r['statistic'])!=('т/год','annual_reported_load'):raise ValueError('Load converted to concentration')
 if r['indicator']=='respondents' and r['unit']!='объектов':raise ValueError('Respondents converted to samples')
 if r['record_role'] not in {'published_aggregate','newly_structured_prose_statement','planned_prose_statement'}:raise ValueError('Unknown record role')

def ratio_values(rs):
 if len(rs)!=2 or len({(r['indicator'],r['unit'],r['statistic'],r['territory']) for r in rs})!=1:raise ValueError('Incompatible metric/unit/statistic/territory')
 return Decimal(rs[1]['value_numeric'])/Decimal(rs[0]['value_numeric'])

def percent_change(old,new):
 if old==0:return None
 return 100*(new/old-1)

def build(root=ROOT, output=None, require_local=False):
    root = Path(root); output = Path(output or root/'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root/'config/sources.json')['sources']}
    audit = load(root/'datasets/sprint21_note_audit.json')['notes']
    prior = read_csv(root/'datasets/sprint20_review_queue.csv')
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
    write(output,'sprint21_note_audit.csv',audit)
    write(output,'sprint21_review_queue.csv',[r for r in prior if r['note_path'] not in reviewed])
    write(output,'sprint21_visual_inventory.csv',visuals)
    records=load(root/'datasets/sprint21_source_extracts.json')['records']
    if len({r['record_id'] for r in records})!=len(records):raise ValueError('Duplicate record IDs')
    for r in records:
        validate_record(r);s=sources[r['source_id']]
        if s['sha256']!=r['source_sha256'] or s['report_year']!=r['document_year'] or not 1<=r['physical_page']<=s['pages']:raise ValueError('Source version/page mismatch')
        context=re.sub(r'\s+',' ',r['exact_source_quote'])
        pattern=r'(?<![\d,.])'+r'[ \u00a0]*'.join(map(re.escape,r['value_original']))+r'(?!\d|[,.]\d)'
        if not re.search(pattern,context):raise ValueError('Value absent from quote: '+r['record_id'])
        if require_local and r['exact_source_quote']!=load(root/'data/processed'/r['source_sha256']/'pages'/f'{r["physical_page"]:04}.json')['text']:raise ValueError('Source quotation changed')
    write(output,'sprint21_publication_records.csv',records)
    by_id={r['record_id']:r for r in records};calc=[];comp=[]
    def inputs(ids):return [by_id['s21-'+k] for k in ids]
    def calculation(name,ids,formula,result,unit,limit,printed=''):
        rs=inputs(ids);calc.append(dict(calculation_id=name,input_record_ids=[r['record_id'] for r in rs],input_values=[r['value_original'] for r in rs],formula=formula,result='' if result is None else str(result),result_status='undefined_zero_baseline' if result is None else 'arithmetic_result',unit=unit,published_reference=printed,limitations=limit))
    def compare(name,ids,status,reason):
        rs=inputs(ids);comp.append(dict(comparison_id=name,input_record_ids=[r['record_id'] for r in rs],status=status,reason=reason,source_ids=[r['source_id'] for r in rs],source_sha256=[r['source_sha256'] for r in rs],pages=[r['physical_page'] for r in rs],years=[r['observation_year'] for r in rs],periods=[r['observation_period'] for r in rs],territories=[r['territory'] for r in rs],objects=[r['object'] for r in rs],units=[r['unit'] for r in rs],statistics=[r['statistic'] for r in rs],roles=[r['record_role'] for r in rs],methods=[r['method'] for r in rs]))
    def change(name,ids,limit,printed='',status='partially comparable'):
        rs=inputs(ids);ratio_values(rs);vs=[Decimal(r['value_numeric']) for r in rs];calculation(name,ids,'100*(second/first-1)',percent_change(*vs),'%',limit,printed);compare(name,ids,status,limit)
    change('municipal-respondent-frame',['municipal-respondents-2022','municipal-respondents-2023'],'Respondent universe49versus41 and OKVED2 reclassification;not a fixed enterprise panel.')
    change('agri-respondent-frame',['agri-respondents-2022','agri-respondents-2023'],'Reporting universe25versus24;not biological or land-area change.')
    change('municipal-discharge-volume',['municipal-volume-2022','municipal-volume-2023'],'Annual sector/territory names match;respondent frame changed. No paired enterprise or treatment-efficiency inference.')
    change('municipal-bod-load',['municipal-bod-2022','municipal-bod-2023'],'Annual BOD mass differs from water volume;respondents changed,reconstruction is author interpretation,not a controlled causal test.')
    for name,ids in [('municipal-capacity-difference',['capacity-old','capacity-new']),('catch-total-difference',['catch-2022','catch-2023'])]:
        rs=inputs(ids);calculation(name,ids,'second-first',Decimal(rs[1]['value_numeric'])-Decimal(rs[0]['value_numeric']),rs[0]['unit'],'Arithmetic of published numbers only;source text/other versions retained.', '27,08' if name.startswith('municipal') else 'source says decline;published totals increase')
    ids=['agri-intake-surface','agri-intake-ground','agri-intake-total'];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('agri-intake-component-residual',ids,'surface+ground-total',vs[0]+vs[1]-vs[2],'млн м³','Rounded components versus published total;no correction or allocation.')
    ids=['agri-untreated-2022','agri-untreated-2023'];calculation('agri-untreated-zero-baseline',ids,'100*(new/old-1)',percent_change(Decimal('0'),Decimal('0.43')),'%','Ordinary relative change undefined at zero;source100 retained,not adopted.','100');compare('agri-zero-baseline',ids,'insufficient evidence','Published100percent cannot be reproduced by ordinary relative growth from0;does not change source discharge0.43.')
    ids=['hunting-area-assigned','hunting-area-public','hunting-area-total'];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('hunting-area-residual',ids,'assigned+public-total',vs[0]+vs[1]-vs[2],'тыс. га','Unallocated6thousandha not assigned to a guessed category.')
    ids=['release-state','release-compensation','release-own','release-total'];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('fish-funding-total-residual',ids,'state+compensation+own-total',sum(vs[:3])-vs[3],'млн шт.','Arithmetic closure across funding sources;species/stages mixed,not recovery of adult stock.');compare('fish-funding-partition',ids,'directly comparable','Same source total and three included funding subsets;arithmetic accounting only,not independent ecological measurements.')
    ids=['release-sturgeon-state','release-sturgeon-compensation','release-sturgeon-own','sturgeon-detailed'];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('sturgeon-rounded-versus-detailed',ids,'1000*(0.81+0.15+0.02)-982',1000*sum(vs[:3])-vs[3],'тыс. шт.','Million-scale components are rounded;different wording of geographic scope retained,no official correction.')
    compare('fish-plan-versus-real-release',['release-total','release-plan2024'],'not comparable','2023actualmixed funding/species versus2024plannedassignment;not a cohort or performance ratio.')
    ids=['road-passengers-'+k for k in ['irkutsk','buryatia','zabaikal','total']];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('road-passenger-regional-residual',ids,'sum(three regions)-published regional total',sum(vs[:3])-vs[3],'млн чел.','171.4versus109.3;source statistical coverage/total requires official clarification,none substituted.');compare('road-total-versus-components',ids,'insufficient evidence','Same table,unresolved aggregation discrepancy. Subject totals and parentheticalBPT values must remain separate.')
    change('fleet-growth',['fleet-2022','fleet-2023'],'Register count,not unique all-vessel population or pollution load. Source16percent differs fromordinary previous-year denominator.','16')
    change('rail-emission-change',['rail-emissions-2022','rail-emissions-2023'],'Stationary railway source inventory;source−0.1percent differs from rounded table arithmetic. No concentration/ecosystem inference.','-0,1')
    change('tourism-irkutsk-change',['tourism-irkutsk-2022','tourism-irkutsk-2023'],'Table implies decline,prose says13percent growth. Unknown correction;do not choose a preferred version.','+13',status='insufficient evidence')
    change('tourism-buryatia-change',['tourism-buryatia-2022','tourism-buryatia-2023'],'Published official regional tourist aggregate;not deduplicated unique lake visitors;method changed2018.','more than10')
    change('violations2022-2023',['violations-2022','violations-2023'],'Detected selectedCoAP violations depend on intensity/restrictions of inspection;not true incidence or environmental recovery.','-54,2')
    ids=['population-'+k for k in ['buryatia','irkutsk','zabaikal','total']];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('bpt-population-rounding-residual',ids,'sum(three BPT components)-rounded BPT total',sum(vs[:3])-vs[3],'тыс. чел.','Residual0.02thousand consistent with displayed aggregate precision,not a corrected population estimate.')
    ids=['impact-discharge-'+k for k in ['irkutsk','buryatia','zabaikal','total']];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('impact-discharge-regional-residual',ids,'sum(three regions)-BPT total',sum(vs[:3])-vs[3],'млн м³','Do not add Gusinoozer reservoir subset again;closure does not validate all underlying measurements.');compare('impact-nested-subset',['impact-discharge-buryatia','impact-discharge-gusino-subset'],'not comparable','562.07includes487.64;parent and subset are not independent regions to sum.')
    change('impact-mass-previous-denominator',['impact-mass-2022','impact-mass-2023'],'Source11.6percent not reproduced by previous-year denominator;reported total has incompletely defined analyte scope. No sum ofBOD/CODand individual substances.','+11,6',status='insufficient evidence')
    ids=['impact-mass-2022','impact-mass-2023'];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('impact-mass-current-denominator-diagnostic',ids,'100*(new-old)/new',100*(vs[1]-vs[0])/vs[1],'%','Alternative denominator numerically approaches11.6;this does not establish author intent or correct original.','+11,6')
    ids=['bam-clean-2023','bam-total-2023'];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('bam-normatively-clean-share',ids,'100*included_normatively_clean/total',100*vs[0]/vs[1],'%','Published normative class,not measured physical purity;47.71total cannot be called entirely insufficiently treated.');compare('bam-subset-quality',['bam-clean-2023','bam-total-2023'],'directly comparable','Named normatively-clean drainage is included in totalBAMvolume;administrative accounting only,not analyte concentration.')
    ids=['impact-emissions-'+k for k in ['irkutsk','angarsk','total']];vs=[Decimal(r['value_numeric']) for r in inputs(ids)];calculation('two-city-stationary-emission-share',ids,'100*(Irkutsk+Angarsk)/BPTtotal',100*sum(vs[:2])/vs[2],'%','Published stationary2TPinventory;not lake atmospheric concentration,transport contribution or deposition.','56')
    write(output,'sprint21_recalculations.csv',calc);write(output,'sprint21_comparability.csv',comp)
    claims=load(root/'datasets/scientific_review_claims.json')['claims'];chains=[]
    for r in audit:
        n=notes[r['note_path']];linked=[c for c in claims if c['article'] in n['articles'] and any(e['source_id']==n['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        chains.append(dict(note_path=n['path'],note_sha256=n['sha256'],source_id=n['source_id'],source_sha256=n['source_sha256'],checked_pages=r['checked_pages'],status=r['new_status'],scope=r['scope'],articles=n['articles'],matching_claim_ids=[c['id'] for c in linked],new_matching_claim_ids=[c['id'] for c in linked if c['id'].startswith('sprint21-')],limitation='Article/source/page match, not proof of all paragraphs or independent scientific peer review.'))
    write(output,'sprint21_evidence_chain.csv',chains)
    if require_local:
        import fitz
        for s in sources.values():
            path=root/'data/raw'/(s['sha256']+'.pdf')
            if digest(path)!=s['sha256'] or path.stat().st_size!=s['bytes']:raise ValueError('Original PDF changed')
            with fitz.open(path) as doc:
                if len(doc)!=s['pages']:raise ValueError('Page count changed')
    return dict(notes_checked=len(audit),notes_pending=len(prior)-len(audit),complete=sum(r['new_status']=='complete' for r in audit),publication_records=len(records),calculations=len(calc),comparisons=len(comp),unique_pages=len({(r['source_id'],p) for r in audit for p in r['checked_pages']}),tables=sum(v["kind"]=="table" for v in visuals),figures=sum(v["kind"]=="figure" for v in visuals))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--require-local',action='store_true');args=parser.parse_args();print(json.dumps(build(require_local=args.require_local),ensure_ascii=False,indent=2))
