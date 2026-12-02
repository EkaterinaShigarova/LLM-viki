"""Rebuild Sprint19 bounded reviews and transparent publication comparisons."""
import argparse,json,re
from decimal import Decimal
from pathlib import Path
from scripts.build_sprint16 import ROOT,read_csv
from scripts.build_sprint13 import load,digest,write

def validate_record(r):
 units={('phyto','abundance'):'тыс. кл/л',('phyto','biomass'):'мг/м³',('zoo','abundance'):'тыс. экз/м³',('zoo','biomass'):'мг/м³',('bacteria','abundance'):'кл/мл',('epishura','abundance'):'тыс. экз/м³'}
 if r['unit']!=units.get((r['group'],r['indicator'])):raise ValueError('Indicator/unit mismatch')
 if not r['observation_period'].startswith(str(r['observation_year'])):raise ValueError('Year mismatch')
 if Decimal(r['value_numeric'])!=Decimal(r['value_original'].replace(',','.')):raise ValueError('Printed value changed')
 if r['publication_version']=='retrospective_table' and (r['document_year'],r['observation_year'])!=(2023,2022):raise ValueError('Retrospective year attribution changed')
 if r['statistic']=='published_station_summary' and not r['station']:raise ValueError('Station identity missing')
 if r['territory']=='Култук–Слюдянка' and '08 (prose);09 (table heading)' not in r['observation_period']:raise ValueError('Conflicting season silently resolved')
 if r['statistic'] not in {'district_mean','published_station_summary','published_range_upper'}:raise ValueError('Unknown aggregate type')

def ratio_values(rs):
 if len(rs)!=2 or len({(r['group'],r['indicator'],r['unit'],r['statistic'],r['territory']) for r in rs})!=1:raise ValueError('Incompatible dimensions or aggregates')
 return Decimal(rs[1]['value_numeric'])/Decimal(rs[0]['value_numeric'])

def build(root=ROOT, output=None, require_local=False):
    root = Path(root); output = Path(output or root/'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root/'config/sources.json')['sources']}
    audit = load(root/'datasets/sprint19_note_audit.json')['notes']
    prior = read_csv(root/'datasets/sprint18_review_queue.csv')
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
    write(output,'sprint19_note_audit.csv',audit)
    write(output,'sprint19_review_queue.csv',[r for r in prior if r['note_path'] not in reviewed])
    write(output,'sprint19_visual_inventory.csv',visuals)
    records=load(root/'datasets/sprint19_source_extracts.json')['records']
    if len({r['record_id'] for r in records})!=len(records):raise ValueError('Duplicate record IDs')
    for r in records:
        validate_record(r);s=sources[r['source_id']]
        if s['sha256']!=r['source_sha256'] or s['report_year']!=r['document_year'] or not 1<=r['physical_page']<=s['pages']:raise ValueError('Source version/page mismatch')
        context=re.sub(r'\s+',' ',r['exact_source_quote'])
        pattern=r'(?<![\d,.])'+r'[ \u00a0]*'.join(map(re.escape,r['value_original']))+r'(?!\d|[,.]\d)'
        if not re.search(pattern,context):raise ValueError('Value absent from quote: '+r['record_id'])
        if require_local and r['exact_source_quote']!=load(root/'data/processed'/r['source_sha256']/'pages'/f'{r["physical_page"]:04}.json')['text']:raise ValueError('Source quotation changed')
    write(output,'sprint19_publication_records.csv',records)
    by_id={r['record_id']:r for r in records};calc=[];comp=[]
    def compare(name,ids,status,reason):
        rs=[by_id['s19-'+k] for k in ids]
        comp.append(dict(comparison_id=name,input_record_ids=[r['record_id'] for r in rs],status=status,reason=reason,
            source_ids=[r['source_id'] for r in rs],source_sha256=[r['source_sha256'] for r in rs],pages=[r['physical_page'] for r in rs],
            years=[r['observation_year'] for r in rs],periods=[r['observation_period'] for r in rs],territories=[r['territory'] for r in rs],
            stations=[r['station'] for r in rs],depths=[r['depth'] for r in rs],groups=[r['group'] for r in rs],units=[r['unit'] for r in rs],statistics=[r['statistic'] for r in rs],methods=[r['method'] for r in rs]))
    def ratio(name,ids,limit,status='partially comparable'):
        rs=[by_id['s19-'+k] for k in ids]
        calc.append(dict(calculation_id=name,input_record_ids=[r['record_id'] for r in rs],formula='second / first',numerator=rs[1]['value_numeric'],denominator=rs[0]['value_numeric'],result=str(ratio_values(rs)),unit='1',published_reference='',limitations=limit))
        compare(name,ids,status,limit)
    limit='Published district means,not paired samples. Same named three Malo stations but exact dates,coordinates,horizons,weights and counting protocols incompletely matched; taxonomic composition changes.2022 is a retrospective table in2023,not an independent new measurement.'
    for y in [2021,2023]:
        for g in ['phyto','zoo']:
            for ind in ['abundance','biomass']:
                ratio(f'malo{y}-season-{g}-{ind}',[f'malo-{y}-{m}-{g}-{ind}' for m in [6,9]],limit)
    for y1,y2 in [(2021,2022),(2022,2023)]:
        for g in ['phyto','zoo']:
            for ind in ['abundance','biomass']:
                ratio(f'malo{y1}-{y2}-september-{g}-{ind}',[f'malo-{y}-9-{g}-{ind}' for y in [y1,y2]],limit)
    for ind in ['abundance','biomass']:
        ratio('malo2022-2023-june-phyto-'+ind,[f'malo-{y}-6-phyto-{ind}' for y in [2022,2023]],limit)
    for y in [2021,2023]:
        for ind in ['abundance','biomass']:
            ratio(f'north{y}-season-phyto-{ind}',[f'north-{y}-{m}-phyto-{ind}' for m in [6,9]],'Published district summaries.2021 summer=June–July,2023 summer=June;2023 geographical expansion and four extra autumn stations prevent an identical-network trend. Within-year seasonal contrast only; no individual cell mass.')
    ratio('north2023-bacteria-multiplier',['north2023-6-bacteria','north2023-9-bacteria'],'227/100=2.27 versus printed2.7. Arithmetic discrepancy retained; no official erratum,unknown sample weights. This does not correct original measurements.','insufficient evidence')
    compare('north2021-2023-summer-calendar',['north-2021-6-phyto-abundance','north-2023-6-phyto-abundance'],'not comparable','June–July versusJune;Tomпуда–Котельниковский110km2 versusГуликан–Котельниковский>110km2 and added autumn stations. No exact calendar/network-normalised ratio calculated.')
    for ind in ['abundance','biomass']:
        rs=[r for r in records if r['territory']=='Култук–Слюдянка' and r['indicator']==ind and r['statistic']=='published_station_summary'];published=by_id['s19-south-published-mean-'+ind];total=sum(Decimal(r['value_numeric']) for r in rs)
        if len(rs)!=3 or len({r['station'] for r in rs})!=3:raise ValueError('Three distinct station summaries required')
        calc.append(dict(calculation_id='south-equal-weight-check-'+ind,input_record_ids=[r['record_id'] for r in rs]+[published['record_id']],formula='sum(three printed station values)/3',numerator=str(total),denominator='3',result=str(total/3),unit=rs[0]['unit'],published_reference=published['value_original'],limitations='Agreement after rounding with59/412 does not prove equal original weights,unrounded inputs or representativeness. August prose versusSeptember table conflict remains; station variation is not ecological causal attribution.'))
        compare('south-equal-weight-check-'+ind,[r['record_id'][4:] for r in rs]+[published['record_id'][4:]],'insufficient evidence','Station arithmetic versuspublished district mean; weights unknown and period conflicting. Arithmetic consistency,not independent validation of measurements.')
    write(output,'sprint19_recalculations.csv',calc);write(output,'sprint19_comparability.csv',comp)
    claims=load(root/'datasets/scientific_review_claims.json')['claims'];chains=[]
    for r in audit:
        n=notes[r['note_path']];linked=[c for c in claims if c['article'] in n['articles'] and any(e['source_id']==n['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        chains.append(dict(note_path=n['path'],note_sha256=n['sha256'],source_id=n['source_id'],source_sha256=n['source_sha256'],checked_pages=r['checked_pages'],status=r['new_status'],scope=r['scope'],articles=n['articles'],matching_claim_ids=[c['id'] for c in linked],new_matching_claim_ids=[c['id'] for c in linked if c['id'].startswith('sprint19-')],limitation='Article/source/page match, not proof of all paragraphs or independent scientific peer review.'))
    write(output,'sprint19_evidence_chain.csv',chains)
    if require_local:
        import fitz
        for s in sources.values():
            path=root/'data/raw'/(s['sha256']+'.pdf')
            if digest(path)!=s['sha256'] or path.stat().st_size!=s['bytes']:raise ValueError('Original PDF changed')
            with fitz.open(path) as doc:
                if len(doc)!=s['pages']:raise ValueError('Page count changed')
    return dict(notes_checked=len(audit),notes_pending=len(prior)-len(audit),complete=sum(r['new_status']=='complete' for r in audit),publication_records=len(records),calculations=len(calc),comparisons=len(comp),unique_pages=len({(r['source_id'],p) for r in audit for p in r['checked_pages']}),tables=len(visuals))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--require-local',action='store_true');args=parser.parse_args();print(json.dumps(build(require_local=args.require_local),ensure_ascii=False,indent=2))
