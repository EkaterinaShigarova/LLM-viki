"""Rebuild bounded source reviews and comparisons without inventing independent samples."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import re
from scripts.build_sprint16 import ROOT,read_csv
from scripts.build_sprint13 import load,digest,write

def validate_record(r):
    units={('phyto','abundance'):'тыс. кл/л',('phyto','biomass'):'мг/м³',('zoo','abundance'):'тыс. экз/м³',('zoo','biomass'):'мг/м³',('benthos','abundance'):'экз/м²',('benthos','biomass'):'г/м²',('bacteria','abundance'):'кл/мл',('emissions','reported_mass'):'тыс. т',('reporting_network','reporting_enterprises'):'предприятий'}
    if r['group']=='air':
        if r['indicator']!='бенз(а)пирен' or r['unit'] not in {'ПДКс.с.','ПДКс.г.'} or r['statistic'] not in {'station_month_exceedance','maximum_monthly_mean'}:raise ValueError('Air statistic/unit mismatch')
        if r['statistic']=='station_month_exceedance' and (r['unit']!='ПДКс.с.' or not r['station']):raise ValueError('Month/station/norm definition missing')
    elif r['unit']!=units.get((r['group'],r['indicator'])):raise ValueError('Indicator/unit mismatch')
    if not r['observation_period'].startswith(str(r['observation_year'])):raise ValueError('Observation period/year mismatch')
    if r['group'] in {'phyto','zoo','benthos'} and r['observation_period']!=str(r['observation_year'])+'-09':raise ValueError('Selenga seasonal period mismatch')
    if Decimal(r['value_numeric'])!=Decimal(r['value_original'].replace(',','.')):raise ValueError('Original precision changed')

def build(root=ROOT, output=None, require_local=False):
    root = Path(root); output = Path(output or root/'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root/'config/sources.json')['sources']}
    audit = load(root/'datasets/sprint17_note_audit.json')['notes']
    prior = read_csv(root/'datasets/sprint16_review_queue.csv')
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
    write(output,'sprint17_note_audit.csv',audit)
    write(output,'sprint17_review_queue.csv',[r for r in prior if r['note_path'] not in reviewed])
    write(output,'sprint17_visual_inventory.csv',visuals)
    records=load(root/'datasets/sprint17_source_extracts.json')['records']
    if len({r['record_id'] for r in records})!=len(records):raise ValueError('Duplicate record IDs')
    for r in records:
        validate_record(r);s=sources[r['source_id']]
        if s['sha256']!=r['source_sha256'] or s['report_year']!=r['document_year'] or not 1<=r['physical_page']<=s['pages']:raise ValueError('Source version/page mismatch')
        context=re.sub(r'\s+',' ',r['exact_source_quote'])
        pattern=r'(?<![\d,.])'+r'[ \u00a0]*'.join(map(re.escape,r['value_original']))+r'(?!\d|[,.]\d)'
        if not re.search(pattern,context):raise ValueError('Value absent from quote: '+r['record_id'])
        if require_local and r['exact_source_quote']!=load(root/'data/processed'/r['source_sha256']/'pages'/f'{r["physical_page"]:04}.json')['text']:raise ValueError('Source quotation changed')
    write(output,'sprint17_publication_records.csv',records)
    by_id={r['record_id']:r for r in records};calc=[];comp=[]
    def compare(name,ids,status,reason):
        rs=[by_id['s17-'+k] for k in ids]
        comp.append(dict(comparison_id=name,input_record_ids=[r['record_id'] for r in rs],status=status,reason=reason,
            source_ids=[r['source_id'] for r in rs],source_sha256=[r['source_sha256'] for r in rs],pages=[r['physical_page'] for r in rs],
            years=[r['observation_year'] for r in rs],periods=[r['observation_period'] for r in rs],territories=[r['territory'] for r in rs],
            stations=[r['station'] for r in rs],depths=[r['depth'] for r in rs],groups=[r['group'] for r in rs],units=[r['unit'] for r in rs],statistics=[r['statistic'] for r in rs],methods=[r['method'] for r in rs],norms=[r['norm_reference'] for r in rs]))
    def ratio(name,ids,limit):
        rs=[by_id['s17-'+k] for k in ids]
        if len({(r['group'],r['indicator'],r['unit'],r['statistic'],r['territory']) for r in rs})!=1:raise ValueError('Incompatible ratio dimensions/aggregates')
        left,right=[Decimal(r['value_numeric']) for r in rs]
        calc.append(dict(calculation_id=name,input_record_ids=[r['record_id'] for r in rs],formula='later / earlier',numerator=str(right),denominator=str(left),result=str(right/left),unit='1',limitations=limit))
    for group in ['phyto','zoo','benthos']:
        for indicator in ['abundance','biomass']:
            ids=[f'{y}-{group}-{indicator}' for y in [2019,2020]];name='selenga2019-2020-'+group+'-'+indicator
            ratio(name,ids,'Published district aggregates, not paired samples or accepted trend; no significance test. Phytoplankton2020 uses table, others prose. Sampling identity/weights incomplete.')
            compare(name,ids,'partially comparable','September,12stations and same area/group/unit, but station identities, depth integration and protocols not matched. Benthos2019 gear absent;2020 VanVeen0.08m2. Large Spirogyra contribution noted by2020 source, no individual mass inferred.')
    for ver in ['table','prose']:
        ids=[f'north2018-{m}-{ver}' for m in [7,9]]
        ratio('north2018-season-'+ver,ids,'Separate internally published versions; not interchangeable or evidence of error cause.')
        compare('north2018-season-'+ver,ids,'partially comparable','Same version/seasonal district aggregate but station inclusion and weights unknown; do not merge table and prose.')
    compare('north2018-conflicting-means',['north2018-7-table','north2018-7-prose'],'insufficient evidence','567 versus254; September123 versus182. No correction/erratum or station-level calculation. Repetition in conclusions does not resolve conflict.')
    for field in ['mass','enterprises']:
        ids=[f'buryatia-{y}-{field}' for y in [2023,2024]];ratio('buryatia2023-2024-'+field,ids,'Republic-wide reporting totals; reporting enterprises change1387→1484. No same-cohort intensity, BPT-only effect or cause inferred.')
        compare('buryatia2023-2024-'+field,ids,'partially comparable','Same named Republic aggregate, published in2024; changing reporting network and source activity preclude environmental attribution.')
    compare('monthly-bap-norm-denominator',['bap2024-norm-ЦЭЗ','bap2024-norm-ЭЗАВ'],'not comparable','Different settlements and printed reference norms: central maximum monthly mean/PDKdaily versus influence maximum monthly mean/PDKannual. Numeric norms not supplied, no conversion or pooled ranking.')
    events=[r for r in records if r['statistic']=='station_month_exceedance'];month_rows=[]
    for month in sorted({r['observation_period'][-2:] for r in events}):
        matched=[r for r in events if r['observation_period'].endswith(month)]
        month_rows.append(dict(month=month,listed_station_month_exceedances=len(matched),record_ids=[r['record_id'] for r in matched],year=2024,
            unit='listed station-month events',limitations='Only14 published exceedances of monthly means >10PDKdaily; not all samples, risk rate, number of days or five short high-pollution episodes.'))
    if len(events)!=14 or sum(r['listed_station_month_exceedances'] for r in month_rows)!=14:raise ValueError('Event inventory mismatch')
    write(output,'sprint17_bap_month_inventory.csv',month_rows)
    calc.append(dict(calculation_id='listed-events-october-march',input_record_ids=[r['record_id'] for r in events],formula='events with month in10,11,12,1,2,3 /14 *100',numerator=str(sum(r['observation_period'][-2:] in {'10','11','12','01','02','03'} for r in events)),denominator='14',result=str(Decimal(sum(r['observation_period'][-2:] in {'10','11','12','01','02','03'} for r in events))/14*100),unit='%',limitations='Selected event list only; missing sampling denominators and station calendars prevent seasonal risk inference.'))
    # Reuse the pre-existing table exports, with exact source/year/indicator locators.
    publication_checks=[]
    def norm_text(s):return re.sub(r'[\s;]','',s).replace('–','-').replace('−','-')
    for old_y,new_y in [(2018,2019),(2019,2020),(2022,2023)]:
        old_file=f'selenga_hydrobiology_{old_y-1}_{old_y}.csv';new_file=f'selenga_hydrobiology_{new_y-1}_{new_y}.csv'
        old_rows=[r for r in read_csv(root/'datasets'/old_file) if r['observation_year']==str(old_y)]
        new_rows=[r for r in read_csv(root/'datasets'/new_file) if r['observation_year']==str(old_y)]
        if len(old_rows)!=8 or len(new_rows)!=8:raise ValueError('Expected eight matched table indicators')
        canonical=['Гетеротрофы воды','Фитопланктон, число','Фитопланктон, масса','Зоопланктон, число','Зоопланктон, масса','Гетеротрофы осадка','Зообентос, число','Зообентос, масса']
        signatures=[('Бактериопланктон','Гетеротрофы'),('Фитопланктон','Численность'),('Фитопланктон','Биомасса'),('Зоопланктон','Численность'),('Зоопланктон','Биомасса'),('Бактериобентос','Гетеротрофы'),('Зообентос','Численность'),('Зообентос','Биомасса')]
        if [r['indicator'] for r in new_rows]!=canonical:raise ValueError('Retrospective indicator order/identity changed')
        if old_y==2022:
            if [(r['group'],r['indicator']) for r in old_rows]!=signatures:raise ValueError('Original group/indicator identity changed')
        elif [r['indicator'] for r in old_rows]!=canonical:raise ValueError('Original indicator order/identity changed')
        for index,(left,right) in enumerate(zip(old_rows,new_rows),1):
            same_values=norm_text(left['range_printed'])==norm_text(right['range_printed']) and norm_text(left['mean_printed'])==norm_text(right['mean_printed'])
            same_unit=left['unit_printed']==right['unit_printed']
            publication_checks.append(dict(comparison_id=f'republication-{old_y}-{new_y}-{index}',observation_year=old_y,
                original_dataset=old_file,republication_dataset=new_file,original_indicator=left['indicator'],republication_indicator=right['indicator'],
                original_source_id=left['source_id'],republication_source_id=right['source_id'],original_sha256=left['source_sha256'],republication_sha256=right['source_sha256'],
                original_page=left['pdf_page'],republication_page=right['pdf_page'],original_range=left['range_printed'],republication_range=right['range_printed'],
                original_mean=left['mean_printed'],republication_mean=right['mean_printed'],original_unit=left['unit_printed'],republication_unit=right['unit_printed'],
                same_published_values=same_values,same_printed_unit=same_unit,status='directly comparable' if same_values and same_unit else 'partially comparable',
                basis='Comparison of publication versions only; prior source table was checked in earlier sprint. No new independent measurement or official erratum inferred.'))
    write(output,'sprint17_republication_checks.csv',publication_checks)
    write(output,'sprint17_recalculations.csv',calc);write(output,'sprint17_comparability.csv',comp)
    claims=load(root/'datasets/scientific_review_claims.json')['claims'];chains=[]
    for r in audit:
        n=notes[r['note_path']];linked=[c for c in claims if c['article'] in n['articles'] and any(e['source_id']==n['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        chains.append(dict(note_path=n['path'],note_sha256=n['sha256'],source_id=n['source_id'],source_sha256=n['source_sha256'],checked_pages=r['checked_pages'],status=r['new_status'],scope=r['scope'],articles=n['articles'],matching_claim_ids=[c['id'] for c in linked],new_matching_claim_ids=[c['id'] for c in linked if c['id'].startswith('sprint17-')],limitation='Article/source/page match, not proof of all paragraphs or independent scientific peer review.'))
    write(output,'sprint17_evidence_chain.csv',chains)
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
