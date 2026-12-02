"""Rebuild bounded hydrobiological reviews and analytical selections, not new samples."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import re
from scripts.build_sprint13 import load, digest, write

ROOT = Path(__file__).resolve().parents[1]

def read_csv(path):
    with path.open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream))

def validate_record(r):
    units = {('phyto', 'abundance'): 'тыс. кл/л', ('phyto', 'biomass'): 'мг/м³',
             ('zoo', 'abundance'): 'тыс. экз/м³', ('zoo', 'biomass'): 'мг/м³',
             ('epischura', 'abundance'): 'тыс. экз/м³', ('epischura', 'biomass'): 'мг/м³',
             ('benthos', 'abundance'): 'экз/м²', ('benthos', 'biomass'): 'г/м²',
             ('bacteria', 'abundance'): 'кл/мл', ('spirogyra', 'positive_samples'): 'проб',
             ('spirogyra', 'all_samples'): 'проб'}
    if r['unit'] != units.get((r['group'], r['indicator'])):
        raise ValueError('Organism/indicator/unit mismatch')
    if r['observation_period'] != f'{r["observation_year"]}-{int(r["observation_period"][-2:]):02}':
        raise ValueError('Observation year/period mismatch')
    expected = f's16-{r["document_year"]}-{r["territory"]}-{int(r["observation_period"][-2:])}-{r["group"]}-{r["indicator"]}-{r["publication_version"]}'
    if r['record_id'] != expected:
        raise ValueError('Period/group/publication identity changed')
    if r['document_year'] == 2025 and r['statistic'] != 'local_maximum':
        raise ValueError('2025 local maxima cannot become district means')
    if r['group'] == 'epischura' and r['taxon'] != 'Epischura baicalensis':
        raise ValueError('Taxon-specific results cannot become entire zooplankton')
    if Decimal(r['value_numeric']) != Decimal(r['value_original'].replace(',', '.')):
        raise ValueError('Original numeric precision changed')

def seasonal_ratio(left, right):
    dimensions = ['source_id', 'observation_year', 'territory', 'group', 'indicator',
                  'unit', 'statistic', 'publication_version', 'station', 'depth', 'method']
    if any(left[k] != right[k] for k in dimensions) or left['statistic'] != 'district_mean':
        raise ValueError('Incompatible seasonal aggregates or local maxima')
    return Decimal(right['value_numeric']) / Decimal(left['value_numeric'])

def build(root=ROOT, output=None, require_local=False):
    root = Path(root); output = Path(output or root/'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root/'config/sources.json')['sources']}
    audit = load(root/'datasets/sprint16_note_audit.json')['notes']
    prior = read_csv(root/'datasets/sprint15_review_queue.csv')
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
    write(output,'sprint16_note_audit.csv',audit)
    write(output,'sprint16_review_queue.csv',[r for r in prior if r['note_path'] not in reviewed])
    write(output,'sprint16_visual_inventory.csv',visuals)
    records = load(root/'datasets/sprint16_source_extracts.json')['records']
    if len({r['record_id'] for r in records}) != len(records):
        raise ValueError('Duplicate analytical publication input')
    for r in records:
        validate_record(r)
        s = sources[r['source_id']]
        if s['sha256'] != r['source_sha256'] or r['document_year'] != s['report_year'] or not 1<=r['physical_page']<=s['pages']:
            raise ValueError('Source version/page mismatch')
        if r['existing_dataset'] and not (root/r['existing_dataset']).is_file():
            raise ValueError('Existing table provenance absent')
        # Whitespace may separate digit groups, but must never merge unrelated table columns.
        text = re.sub(r'\s+', ' ', r['exact_source_quote'])
        pattern = r'(?<![\d,.])' + r'[ \u00a0]*'.join(map(re.escape,r['value_original'])) + r'(?!\d|[,.]\d)'
        if not re.search(pattern,text):
            raise ValueError('Published value absent from quote: '+r['record_id'])
        if require_local:
            page = load(root/'data/processed'/r['source_sha256']/'pages'/f'{r["physical_page"]:04}.json')
            if r['exact_source_quote'] != page['text']:
                raise ValueError('Publication quotation differs from source checkpoint')
    write(output,'sprint16_publication_records.csv',records)
    by_id={r['record_id']:r for r in records}
    calculations=[]; comparisons=[]; contrasts=[]
    def key(y,a,m,g,i,v='table'):
        return f's16-{y}-{a}-{m}-{g}-{i}-{v}'
    def compare(name,ids,status,reason):
        rs=[by_id[k] for k in ids]
        comparisons.append(dict(comparison_id=name,input_record_ids=ids,status=status,reason=reason,
            source_ids=[r['source_id'] for r in rs],source_sha256=[r['source_sha256'] for r in rs],
            pages=[r['physical_page'] for r in rs],periods=[r['observation_period'] for r in rs],
            territories=[r['territory'] for r in rs],stations=[r['station'] for r in rs],
            depths=[r['depth'] for r in rs],groups=[r['group'] for r in rs],
            units=[r['unit'] for r in rs],statistics=[r['statistic'] for r in rs],methods=[r['method'] for r in rs]))
    for y,a,g,months,version in [(2022,'north','phyto',[6,9],'table'),(2022,'north','zoo',[6,9],'table'),
                                (2022,'smallsea','phyto',[6,9],'table'),(2022,'smallsea','zoo',[6,9],'table'),
                                (2017,'north','zoo',[6,9],'table'),(2022,'kos','epischura',[6,8],'prose')]:
        for indicator in ['abundance','biomass']:
            ids=[key(y,a,m,g,indicator,version) for m in months]; left,right=[by_id[k] for k in ids]
            result=seasonal_ratio(left,right)
            ident=f'{y}-{a}-{g}-{indicator}'
            limitation='Ratio of printed district means, not paired samples, significance, annual trend or causal mechanism; station weights/uncertainty unavailable.'
            calculations.append(dict(calculation_id=ident,input_record_ids=ids,formula='later_mean / earlier_mean',
                numerator=right['value_original'],denominator=left['value_original'],result=str(result),unit='1',limitations=limitation))
            contrasts.append(dict(calculation_id=ident,document_year=y,territory=a,group=g,indicator=indicator,
                earlier_period=left['observation_period'],later_period=right['observation_period'],
                earlier_value=left['value_original'],later_value=right['value_original'],input_unit=left['unit'],
                ratio=str(result),publication_version=version,limitations=limitation))
            compare(ident,ids,'partially comparable','Same publication/area/group/unit/statistic, distinct seasonal surveys; station identity, weights and sample protocols not fully disclosed. A descriptive ratio is possible, an environmental trend is not established.')
    ids=[key(2017,'north',9,'spirogyra',m,'prose') for m in ['positive_samples','all_samples']]
    calculations.append(dict(calculation_id='north2017-spirogyra-frequency',input_record_ids=ids,
        formula='positive_samples / all_samples * 100',numerator='15',denominator='21',result=str(Decimal(15)/21*100),unit='%',
        limitations='Frequency among21 zooplankton samples; not coverage of lake area, abundance or biomass. Repeated in conclusions, counted once.'))
    compare('north2017-spirogyra-frequency',ids,'directly comparable','Explicit numerator/denominator for the same source, month and sample type; only sample frequency calculated.')
    for y,pairs in [(2017,[('table','18027'),('prose','10827')]),(2022,[('table','6'),('prose','5895')])]:
        ids=[key(y,'selenga',9,'benthos','abundance',v) for v,_ in pairs]
        compare(f'selenga{y}-conflicting-publication-versions',ids,'insufficient evidence','Alternative versions in table/prose; do not choose a value, infer a missing thousand multiplier or treat as independent measurements.')
    for version in ['table', 'prose']:
        ids=[key(2017,'selenga',9,'benthos','abundance',version),key(2018,'selenga',9,'benthos','abundance')]
        left,right=[by_id[k] for k in ids]
        ratio=Decimal(right['value_numeric'])/Decimal(left['value_numeric'])
        calculations.append(dict(calculation_id='selenga2018-2017-version-sensitivity-'+version,input_record_ids=ids,
            formula='published2018 / alternative2017',numerator=right['value_original'],denominator=left['value_original'],result=str(ratio),unit='1',
            limitations='Diagnostic sensitivity to conflicting publication versions; not an accepted environmental interannual change or correction.'))
        compare('selenga2018-2017-version-sensitivity-'+version,ids,'insufficient evidence',
            'Choice between2017 table18027 and prose10827 reverses direction of2018/2017 ratio.2018 retrospective repeats table version; repetition does not resolve source conflict.')
    for a,g in [('smallsea','phyto'),('smallsea','zoo')]:
        for metric in ['abundance','biomass']:
            compare(f'{a}-{g}-{metric}-2022mean-2025maximum',[key(2022,a,9,g,metric),key(2025,a,9,g,metric,'prose')],
                'not comparable','2022 district mean versus2025 local maximum; stations, depths, sampling/counting methods incompletely disclosed. No interannual ratio calculated.')
    for metric in ['abundance','biomass']:
        compare(f'selenga2017-2022-{metric}',[key(y,'selenga',9,'phyto',metric) for y in [2017,2022]],
            'partially comparable','Both September, named shallow-water district and12stations, same indicator/unit, but station identities, depth integration, volumes/counts and errors not matched; no trend calculated.')
    compare('epischura-versus-total-zoo',[key(2022,'kos',6,'epischura','abundance','prose'),key(2022,'north',6,'zoo','abundance')],
        'not comparable','Taxon-specific Epischura at KOS versus total zooplankton in North; taxon, territory and depth scope differ.')
    for ident in ['sprint16_recalculations','sprint16_comparability','sprint16_seasonal_contrasts']:
        write(output,ident+'.csv',{'sprint16_recalculations':calculations,'sprint16_comparability':comparisons,'sprint16_seasonal_contrasts':contrasts}[ident])
    claims=load(root/'datasets/scientific_review_claims.json')['claims']
    chains=[]
    for r in audit:
        n=notes[r['note_path']]
        linked=[c for c in claims if c['article'] in n['articles'] and any(e['source_id']==n['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        chains.append(dict(note_path=n['path'],note_sha256=n['sha256'],source_id=n['source_id'],source_sha256=n['source_sha256'],
            checked_pages=r['checked_pages'],status=r['new_status'],scope=r['scope'],articles=n['articles'],
            matching_claim_ids=[c['id'] for c in linked],new_matching_claim_ids=[c['id'] for c in linked if c['id'].startswith('sprint16-')],
            matching_publication_records=[v['record_id'] for v in records if v['source_id']==n['source_id'] and v['physical_page'] in r['checked_pages']],
            limitation='Article/source/page match, not a proof of all paragraphs or independent scientific peer review.'))
    write(output,'sprint16_evidence_chain.csv',chains)
    if require_local:
        import fitz
        for s in sources.values():
            path=root/'data/raw'/(s['sha256']+'.pdf')
            if digest(path)!=s['sha256'] or path.stat().st_size!=s['bytes']:
                raise ValueError('Original PDF checksum/size changed')
            with fitz.open(path) as doc:
                if len(doc)!=s['pages']:raise ValueError('Original page count changed')
    return dict(notes_checked=len(audit),notes_pending=len(prior)-len(audit),complete=sum(r['new_status']=='complete' for r in audit),
                publication_records=len(records),calculations=len(calculations),comparisons=len(comparisons),unique_pages=len({(r['source_id'],p) for r in audit for p in r['checked_pages']}),tables=len(visuals))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--require-local',action='store_true');args=parser.parse_args()
    print(json.dumps(build(require_local=args.require_local),ensure_ascii=False,indent=2))
