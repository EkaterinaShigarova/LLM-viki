"""Rebuild bounded note/article audits and typed publication arithmetic for Sprint23."""
import argparse,json,re,csv
from decimal import Decimal
from pathlib import Path
from scripts.build_sprint16 import ROOT,read_csv
from scripts.build_sprint13 import load,digest,write

def calculate(recipe,records):
    rs=[records[k] for k in recipe['input_record_ids']]
    if len({r['unit'] for r in rs})!=1:raise ValueError('Mixed input dimensions')
    vs=[Decimal(r['value_numeric']) for r in rs];op=recipe['operation']
    if op=='sum_residual':return sum(vs[:-1])-vs[-1]
    if op=='difference_residual':return vs[0]-vs[1]-vs[2]
    if op=='difference':return vs[0]-vs[1]
    if op=='difference_reverse':return vs[1]-vs[0]
    if op in {'ratio_percent','percent_change'}:
        if len({(r['indicator'],r['object']) for r in rs})!=1:raise ValueError('Incompatible indicator or object')
        denominator=vs[1] if op=='ratio_percent' else vs[0]
        if denominator==0:return None
        return 100*vs[0]/vs[1] if op=='ratio_percent' else 100*(vs[1]/vs[0]-1)
    raise ValueError('Unknown arithmetic operation')

def validate_record(r):
    if Decimal(r['value_original'].replace(',','.'))!=Decimal(r['value_numeric']):raise ValueError('Printed precision/value lost')
    context=re.sub(r'\s+',' ',r['exact_source_quote'])
    pattern=r'(?<![\d,.])'+r'[ \u00a0]*'.join(map(re.escape,r['value_original']))+r'(?!\d|[,.]\d)'
    visual=r.get('visual_evidence')
    if visual:
        if (visual.get('kind')!='exact_printed_figure_label' or not visual.get('figure')
                or not visual.get('series') or not visual.get('review_method')
                or len(visual.get('page_clip_pdf_points',[]))!=4
                or Decimal(visual.get('printed_label','').replace(',','.'))!=Decimal(r['value_numeric'])):
            raise ValueError('Exact visual label and explicit original locator required')
    elif not re.search(pattern,context):raise ValueError('Value absent from original quotation: '+r['record_id'])
    if r['stage']=='measured_ecological_effect':raise ValueError('No verified causal ecological effects in this selection')
    if r['statistic'] in {'contract_target','financial_plan'} and r['stage']!='planned':raise ValueError('Plan relabelled actual')
    if r['indicator'] in {'bod_load','cod_load'} and r['unit']!='т/год':raise ValueError('Load converted to concentration')

def validate_article_verdict(article):
    """A selected-claim sample cannot establish verification of an entire article."""
    if article['final_status'] not in {'verified','corrected','partial','uncertain'}:
        raise ValueError('Invalid article status')
    if article['final_status'] in {'verified','corrected'} and (
            not article['full_article_read'] or not article['all_substantial_claims_checked']):
        raise ValueError('Sample cannot establish full verification')


def build(root=ROOT, output=None, require_local=False):
    root = Path(root); output = Path(output or root/'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root/'config/sources.json')['sources']}
    audit = load(root/'datasets/sprint23_note_audit.json')['notes']
    prior = read_csv(root/'datasets/sprint22_review_queue.csv')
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
    write(output,'sprint23_note_audit.csv',audit)
    pending=[r for r in prior if r['note_path'] not in reviewed]
    if pending:write(output,'sprint23_review_queue.csv',pending)
    else:
        with (output/'sprint23_review_queue.csv').open('w',encoding='utf-8',newline='') as stream:
            csv.DictWriter(stream,list(prior[0]),lineterminator='\n').writeheader()
    # Empty queue retains a readable schema;not an empty scientific dataset or automatic source resolution.
    write(output,'sprint23_visual_inventory.csv',visuals)
    data=load(root/'datasets/sprint23_source_extracts.json');records=data['records'];by_id={r['record_id']:r for r in records}
    if len(by_id)!=len(records):raise ValueError('Duplicate record IDs')
    for r in records:
        validate_record(r);s=sources[r['source_id']]
        if r['observation_year'] is not None and r['observation_year']>r['document_year'] and r['stage']!='planned':raise ValueError('Future limit became observation')
        if r['source_sha256']!=s['sha256'] or r['document_year']!=s['report_year'] or not 1<=r['physical_page']<=s['pages']:raise ValueError('Source version/page mismatch')
        if require_local and r.get('visual_evidence') and ('4.28' not in r['exact_source_quote']):raise ValueError('Visual figure locator absent from original page context')
        if require_local and r['exact_source_quote']!=load(root/'data/processed'/s['sha256']/'pages'/f'{r["physical_page"]:04}.json')['text']:raise ValueError('Quote changed')
    write(output,'sprint23_publication_records.csv',records)
    calcs=[]
    for recipe in data['calculation_recipes']:
        result=calculate(recipe,by_id);calcs.append(dict(calculation_id=recipe['id'],input_record_ids=recipe['input_record_ids'],input_values=[by_id[k]['value_original'] for k in recipe['input_record_ids']],formula=recipe['formula'],result='' if result is None else str(result),result_status='undefined_zero_denominator' if result is None else 'arithmetic_result',unit=recipe['unit'],limitations=recipe['limitation']))
    if len({c['calculation_id'] for c in calcs})!=len(calcs):raise ValueError('Duplicate calculations')
    write(output,'sprint23_recalculations.csv',calcs)
    comparisons=[]
    for c in data['comparability_decisions']:
        rs=[by_id[k] for k in c['input_record_ids']]
        if c['status'] not in {'directly comparable','partially comparable','not comparable','insufficient evidence'}:raise ValueError('Unknown comparison status')
        comparisons.append(dict(c,source_ids=[r['source_id'] for r in rs],source_sha256=[r['source_sha256'] for r in rs],physical_pages=[r['physical_page'] for r in rs],observation_periods=[r['observation_period'] for r in rs],objects=[r['object'] for r in rs],indicators=[r['indicator'] for r in rs],units=[r['unit'] for r in rs],statistics=[r['statistic'] for r in rs],stages=[r['stage'] for r in rs]))
    write(output,'sprint23_comparability.csv',comparisons)
    claims=load(root/'datasets/scientific_review_claims.json')['claims'];chains=[]
    for r in audit:
        n=notes[r['note_path']]
        if n['scope_review_decision']['status']!=r['new_status']:raise ValueError('Audit/registry mismatch')
        linked=[c['id'] for c in claims if c['article'] in n['articles'] and any(e['source_id']==n['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        chains.append(dict(note_path=n['path'],note_sha256=n['sha256'],source_id=n['source_id'],source_sha256=n['source_sha256'],checked_pages=r['checked_pages'],status=r['new_status'],scope=r['scope'],articles=n['articles'],matching_claim_ids=linked,limitation='Shared page is a link locator,not proof that all article paragraphs have been reviewed.'))
    write(output,'sprint23_evidence_chain.csv',chains)
    article_audit=load(root/'datasets/sprint23_article_audit.json')['articles']
    paths={str(p.relative_to(root/'wiki')) for p in (root/'wiki/syntheses').glob('*.md')}
    if len(article_audit)!=len(paths) or {a['article'] for a in article_audit}!=paths:raise ValueError('Article audit must enumerate all actual articles once')
    for a in article_audit:
        validate_article_verdict(a)
        if a['final_status'] in {'verified','corrected'}:
            if not a['full_article_read'] or not a['all_substantial_claims_checked']:raise ValueError('Sample cannot establish full verification')
            refs={(sid,int(p)) for sid,p in re.findall(r'../sources/([^/)]+)\.md#page-(\d+)',(root/'wiki'/a['article']).read_text())}
            verified={(v['source_id'],v['page']) for v in a['verified_source_pages']}
            if not refs<=verified:raise ValueError('Full article verdict lacks source-page coverage')
        if require_local:
            import fitz
            with fitz.open(root/'data/raw'/(a['source_sha256']+'.pdf')) as pdf:native=pdf[a['pdf_page']-1].get_text(sort=False)
            context=a['native_context'].replace('[further original context not included in this sample]','')
            for line in context.splitlines():
                if line.strip() and line.strip() not in native:raise ValueError('Article audit fragment absent from original PDF')
    write(output,'sprint23_article_audit.csv',[dict(a,native_context=json.dumps(a['native_context'],ensure_ascii=False),native_context_encoding='JSON string; exact native whitespace preserved',current_article_sha256=digest(root/'wiki'/a['article']),current_registered_note_links=[n['path'] for n in notes.values() if a['article'] in n['articles'] and n['source_id']==a['source_id'] and a['pdf_page'] in n['pages']]) for a in article_audit])
    inventory=[]
    for path in sorted((root/'datasets').glob('*.csv')):
        kind='calculation' if 'recalculation' in path.name or 'calculations' in path.name else 'comparability' if 'comparability' in path.name else None
        if kind:
            rows=read_csv(path)
            inventory.append(dict(path=str(path.relative_to(root)),kind=kind,rows=len(rows),sha256=digest(path),scope='File-row inventory only;overlapping representations/semantic repeats are not independent scientific results.'))
    write(output,'sprint23_dataset_inventory.csv',inventory)
    if require_local:
        import fitz
        for s in sources.values():
            path=root/'data/raw'/(s['sha256']+'.pdf')
            if digest(path)!=s['sha256'] or path.stat().st_size!=s['bytes']:raise ValueError('Original PDF changed')
            with fitz.open(path) as doc:
                if len(doc)!=s['pages']:raise ValueError('Page count changed')
    return dict(notes_checked=len(audit),notes_pending=len(prior)-len(audit),complete=sum(r['new_status']=='complete' for r in audit),publication_records=len(records),calculations=len(calcs),comparisons=len(comparisons),unique_pages=len({(r['source_id'],p) for r in audit for p in r['checked_pages']}),tables=sum(v['kind']=='table' for v in visuals),figures=sum(v['kind']=='figure' for v in visuals))

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--require-local',action='store_true');args=parser.parse_args();print(json.dumps(build(require_local=args.require_local),ensure_ascii=False,indent=2))
