"""Rebuild a bounded source audit and dimensional comparisons; never infer samples."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import re

from scripts.build_sprint13 import load, digest, write

ROOT = Path(__file__).resolve().parents[1]


def numeric(value):
    return Decimal(value.replace(',', '.'))


def read_csv(path):
    with path.open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream))


def validate_dimensions(record):
    """Reject unit/period changes that would invalidate the fixed calculation roles."""
    key = record['record_id'].removeprefix('s15-')
    expected_unit = None
    if key.startswith('spawn-'):
        expected_unit = 'млн экз.'
        if record['observation_period'] != key.split('-')[1]:
            raise ValueError('Spawner period/record mismatch')
    elif key.startswith('phyto-'):
        expected_unit = 'тыс. кл/л' if key.endswith('-abundance') else 'мг/м³'
        _, year, month, _ = key.split('-')
        if record['observation_period'] != f'{year}-{int(month):02}':
            raise ValueError('Survey month/record mismatch')
    elif key.startswith('point1-'):
        expected_unit = 'тыс. экз/м²'
    elif key.startswith('tds-'):
        expected_unit = 'мг/л'
        if record['observation_period'] != key.removeprefix('tds-'):
            raise ValueError('Retrospective TDS year mismatch')
    elif key.startswith(('biomass2024-', 'commercial-stock-')):
        expected_unit = 'тыс. т'
    elif key.startswith('population-'):
        expected_unit = 'млн экз.'
    elif key.startswith('selenga-organic-'):
        expected_unit = 'тыс. т'
    elif key.startswith('selenga-flow-'):
        expected_unit = 'км³'
    elif key.startswith(('release-', 'omul-', 'sturgeon-')):
        expected_unit = 'млн шт.'
    if expected_unit is None or record['unit'] != expected_unit:
        raise ValueError('Unsupported record role or dimension: ' + key)


def build(root=ROOT, output=None, require_local=False):
    root = Path(root)
    output = Path(output or root / 'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root / 'config/sources.json')['sources']}
    audit = load(root / 'datasets/sprint15_note_audit.json')['notes']
    prior = read_csv(root / 'datasets/sprint14_review_queue.csv')
    reviewed = {r['note_path'] for r in audit}
    if len(reviewed) != len(audit) or not reviewed <= {r['note_path'] for r in prior}:
        raise ValueError('Duplicate review or review outside pending cohort')
    notes = {n['path']: n for n in load(root / 'datasets/knowledge_notes.json')['notes']}
    for r in audit:
        if r['new_status'] not in {'partial', 'complete'} or not r['scope']:
            raise ValueError('An explicit scope decision is required')
        if r['source_sha256'] != sources[r['source_id']]['sha256']:
            raise ValueError('Audit source version mismatch')
        if r['new_status'] == 'complete':
            boundary = notes[r['note_path']].get('reviewed_section', {})
            if (boundary.get('start_page') != min(r['checked_pages'])
                    or boundary.get('end_page') != max(r['checked_pages'])
                    or not boundary.get('start_marker') or not boundary.get('end_marker')):
                raise ValueError('Completion requires checked text boundaries')
        if require_local:
            for e in r['evidence']:
                page = load(root / 'data/processed' / r['source_sha256'] / 'pages' / f'{e["page"]:04}.json')
                if not e['quote'] or e['quote'] not in page['text']:
                    raise ValueError('Audit evidence absent from original page')
            if r['new_status'] == 'complete':
                import fitz
                with fitz.open(root / 'data/raw' / (r['source_sha256'] + '.pdf')) as pdf:
                    for field, page_number in [('start_marker', boundary['start_page']),
                                                ('end_marker', boundary['end_page'])]:
                        original = ' '.join(pdf[page_number - 1].get_text(sort=False).split())
                        if ' '.join(boundary[field].split()) not in original:
                            raise ValueError('Complete text boundary absent from original PDF')
    write(output, 'sprint15_note_audit.csv', audit)
    write(output, 'sprint15_review_queue.csv', [r for r in prior if r['note_path'] not in reviewed])
    visuals = []
    for r in audit:
        elements = r['visual_elements']
        if (sum(v['kind'] == 'table' for v in elements) != r['checked_tables']
                or sum(v['kind'] == 'figure' for v in elements) != r['checked_figures']):
            raise ValueError('Visual counts differ from explicitly located elements')
        visuals.extend(dict(note_path=r['note_path'], source_id=r['source_id'],
                            source_sha256=r['source_sha256'], document_year=r['document_year'], **v)
                       for v in elements)
    write(output, 'sprint15_visual_inventory.csv', visuals)
    records = load(root / 'datasets/sprint15_source_extracts.json')['records']
    if len({r['record_id'] for r in records}) != len(records):
        raise ValueError('Duplicate publication record')
    for r in records:
        validate_dimensions(r)
        s = sources[r['source_id']]
        if (r['source_sha256'] != s['sha256'] or r['document_year'] != s['report_year']
                or not 1 <= r['physical_page'] <= s['pages'] or not r['unit']
                or numeric(r['value_original']) != numeric(r['value_numeric'])):
            raise ValueError('Invalid source, unit, period or value version')
        # Keep a separator: deleting a line break can join values from two columns.
        context = re.sub(r'\s+', ' ', r['exact_source_quote'])
        if not re.search(r'(?<![\d,.])' + re.escape(r['value_original']) + r'(?![\d,.])', context):
            raise ValueError('Published value absent from quote: ' + r['record_id'])
        if require_local:
            page = load(root / 'data/processed' / r['source_sha256'] / 'pages' / f'{r["physical_page"]:04}.json')
            if r['exact_source_quote'] != page['text']:
                raise ValueError('Publication context differs from source checkpoint')
    if require_local:
        import fitz
        for s in sources.values():
            path = root / 'data/raw' / (s['sha256'] + '.pdf')
            if digest(path) != s['sha256'] or path.stat().st_size != s['bytes']:
                raise ValueError('Original PDF checksum/size changed')
            with fitz.open(path) as doc:
                if len(doc) != s['pages']:
                    raise ValueError('Original PDF page count changed')
    write(output, 'sprint15_publication_records.csv', records)
    by_id = {r['record_id']: r for r in records}
    calculations, comparisons, contrasts = [], [], []

    def value(key):
        return numeric(by_id['s15-' + key]['value_numeric'])

    def calc(key, ids, formula, result, unit, limit):
        calculations.append(dict(calculation_id=key, input_record_ids=['s15-' + i for i in ids],
                                 formula=formula, result=str(result), unit=unit, limitations=limit))

    def compare(key, ids, status, reason):
        inputs = [by_id['s15-' + i] for i in ids]
        comparisons.append(dict(comparison_id=key, input_record_ids=[r['record_id'] for r in inputs],
                                source_ids=[r['source_id'] for r in inputs],
                                source_sha256=[r['source_sha256'] for r in inputs],
                                physical_pages=[r['physical_page'] for r in inputs],
                                document_years=[r['document_year'] for r in inputs],
                                periods=[r['observation_period'] for r in inputs],
                                territories=[r['territory'] for r in inputs],
                                indicators=[r['indicator'] for r in inputs],
                                values_original=[r['value_original'] for r in inputs],
                                methods=[r['method'] for r in inputs],
                                units=[r['unit'] for r in inputs], statistics=[r['statistic'] for r in inputs],
                                status=status, reason=reason))

    for river in ['all', 'upper-angara', 'selenga', 'barguzin-inya']:
        ids = [f'spawn-{y}-{river}' for y in [2023, 2024]]
        left, right = map(value, ids)
        calc('spawn-delta-' + river, ids, '2024 - 2023', right - left, 'млн экз.',
             'Difference of published spawner estimates; methods/errors not disclosed; no causal effect.')
        calc('spawn-change-' + river, ids, '(2024 / 2023 - 1) * 100', (right / left - 1) * 100, '%',
             'Initial-year denominator explicit; two points do not establish a trend.')
        compare('spawn-' + river, ids, 'partially comparable',
                'Same named river/annual estimate/unit, but primary count methods, uncertainty and station consistency unavailable.')
    share_ids = []
    for y in [2023, 2024]:
        ids = [f'spawn-{y}-upper-angara', f'spawn-{y}-all']
        calc(f'upper-angara-share-{y}', ids, 'upper_angara / all_rivers * 100', value(ids[0]) / value(ids[1]) * 100, '%',
             'Share of the printed total, not genetic/population composition or counting precision.')
        ids = [f'spawn-{y}-all', f'spawn-{y}-upper-angara']
        calc(f'other-rivers-residual-{y}', ids, 'all - upper_angara', value(ids[0]) - value(ids[1]), 'млн экз.',
             'Arithmetic residual only; not assigned to a missing individual river.')
        share_ids.extend(ids)
    calc('other-rivers-change', share_ids, '(all2024 - upper2024) - (all2023 - upper2023)',
         (value(share_ids[2]) - value(share_ids[3])) - (value(share_ids[0]) - value(share_ids[1])), 'млн экз.',
         'Includes all other reported rivers; no new count inferred.')
    for y in [2017, 2020, 2024]:
        for indicator in ['abundance', 'biomass']:
            ids = [f'phyto-{y}-{m}-{indicator}' for m in [6, 8]]
            result = value(ids[1]) / value(ids[0])
            calc(f'phyto-aug-june-{y}-{indicator}', ids, 'August_mean / June_mean', result, '1',
                 'Ratio of within-publication polygon means, not paired stations or per-cell mass; no interannual trend.')
            compare(f'phyto-season-{y}-{indicator}', ids, 'partially comparable',
                    'Same polygon/method description and within-year statistic; station weights and date-level sampling not documented.')
            contrasts.append(dict(document_year=y, indicator=indicator, june_value=by_id['s15-' + ids[0]]['value_original'],
                                  august_value=by_id['s15-' + ids[1]]['value_original'], input_unit=by_id['s15-' + ids[0]]['unit'],
                                  ratio_august_to_june=str(result), ratio_unit='1', source_id=by_id['s15-' + ids[0]]['source_id'],
                                  source_sha256=by_id['s15-' + ids[0]]['source_sha256'], physical_page=by_id['s15-' + ids[0]]['physical_page'],
                                  limitations='Selected years, not continuous series. Unequal stations/sampling unknown; no statistical significance or trend.'))
    for y in [2016, 2024]:
        for indicator in ['abundance', 'biomass']:
            ids = [f'phyto-{y}-{m}-{indicator}' for m in [3, 6]]
            calc(f'phyto-june-march-{y}-{indicator}', ids, 'June_mean / March_mean', value(ids[1]) / value(ids[0]), '1',
                 'Published whole-survey means, not ice-thickness effects or same-station paired samples.')
    species = ['epishura', 'rotifers', 'cyclops', 'harpacticella', 'bosmina', 'daphnia']
    ids = ['point1-' + k for k in species]
    calc('point1-species-closure', ids + ['point1-total'], 'sum(six_taxon_means) - published_total',
         sum(map(value, ids)) - value('point1-total'), 'тыс. экз/м²',
         'Rounding-compatible difference of means; ± is undefined and not propagated as independent uncertainty.')
    for key in species:
        ids = ['point1-' + key, 'point1-total']
        calc('point1-share-' + key, ids, 'taxon_mean / total_mean * 100', value(ids[0]) / value(ids[1]) * 100, '%',
             'Ratio of published annual areal means, not independent samples or volume densities.')
    compare('point1-versus-kos', ['point1-total', 'phyto-2024-3-abundance'], 'not comparable',
            'Different organisms, layers, stations, years and area/volume dimensions; no conversion by arbitrary layer thickness.')
    for y in range(2018, 2022):
        ids = [f'tds-{y-1}', f'tds-{y}']
        calc(f'tds-change-{y}', ids, 'later_mean - earlier_mean', value(ids[1]) - value(ids[0]), 'мг/л',
             'One retrospective source, undefined sampling weights; no mechanism or climatic trend established.')
    compare('tds2021-versus-prose-increase', ['tds-2020', 'tds-2021'], 'partially comparable',
            'Printed annual means decline, while prose says increase from2021; intraannual interval/element scope not specified.')
    ids = ['biomass2024-acoustic', 'biomass2024-model']
    calc('biomass-method-difference', ids, 'acoustic - model', value(ids[0]) - value(ids[1]), 'тыс. т',
         'Same-year different methods; not temporal growth, accuracy/error or independent validation.')
    compare('biomass-methods', ids, 'partially comparable', 'Same year/general stock; acoustic calibration, model assumptions and shared inputs unknown.')
    compare('commercial-versus-total-stock', ['commercial-stock-2024', 'biomass2024-acoustic'], 'not comparable',
            'Commercial subset and whole-stock biomass have different denominators; cannot infer loss or average them.')
    compare('ambiguous-baseline-year', ['population-baseline-doc2023', 'population-baseline-doc2024'], 'insufficient evidence',
            'Same35.6million labelled2020 versus2021; no primary series/erratum. Growth per year is withheld.')
    for y in [2024, 2025]:
        ids = [f'selenga-organic-{y}', f'selenga-flow-{y}']
        calc(f'selenga-implied-concentration-{y}', ids, 'mass_thousand_t / flow_km3', value(ids[0]) / value(ids[1]), 'мг/л',
             'Dimensionally reconstructed annual flow-weighted concentration; rounded mass/volume, not a new water sample or ordinary mean.')
    ids = ['selenga-organic-2024', 'selenga-organic-2025', 'selenga-flow-2024', 'selenga-flow-2025']
    calc('selenga-organic-decomposition', ids, '(mass2025 / mass2024) / (flow2025 / flow2024)',
         (value(ids[1]) / value(ids[0])) / (value(ids[3]) / value(ids[2])), '1',
         'Concentration ratio implied by M=Q*C. Not attribution to tourism, industry or treatment works.')
    ids = ['release-state', 'release-comp', 'release-own', 'release-all']
    calc('release-basis-closure', ids, 'state + compensation + own - total', sum(map(value, ids[:3])) - value(ids[3]), 'млн шт.',
         'Mixed species/life stages and slightly different waterbody scope; checks reported arithmetic, not survival or recruitment.')
    compare('release-versus-spawners', ['omul-state', 'spawn-2024-all'], 'not comparable',
            'Released larvae and migrating adults of different cohorts; no survival rate or reproductive effectiveness can be inferred.')
    write(output, 'sprint15_recalculations.csv', calculations)
    write(output, 'sprint15_comparability.csv', comparisons)
    write(output, 'sprint15_seasonal_contrasts.csv', contrasts)
    claims = load(root / 'datasets/scientific_review_claims.json')['claims']
    chain = []
    for r in audit:
        n = notes[r['note_path']]
        linked = [c for c in claims if c['article'] in n['articles'] and any(
            e['source_id'] == n['source_id'] and e['page'] in r['checked_pages'] for e in c['evidence'])]
        chain.append(dict(note_path=n['path'], note_sha256=n['sha256'], source_id=n['source_id'],
                          source_sha256=n['source_sha256'], checked_pdf_pages=r['checked_pages'],
                          status=r['new_status'], scope=r['scope'], articles=n['articles'],
                          matching_claim_ids=[c['id'] for c in linked],
                          new_matching_claim_ids=[c['id'] for c in linked if c['id'].startswith('sprint15-')],
                          matching_publication_records=[v['record_id'] for v in records
                              if v['source_id']==n['source_id'] and v['physical_page'] in r['checked_pages']],
                          limitation='Matching article/source/page locators, not proof that each claim covers the entire note or that every page paragraph was checked.'))
    write(output, 'sprint15_evidence_chain.csv', chain)
    # A finite candidate-release inventory. Keeping a legacy file is not admitting it
    # to the source-checked slice; unresolved notes remain explicitly conditional.
    scopes = {r['note_path']: r for r in read_csv(root / 'datasets/sprint11_note_scope_audit.csv')}
    release = []
    for path, n in sorted(notes.items()):
        status = scopes[path]['subsection_completeness']
        release.append(dict(kind='note', path='wiki/'+path, section=n['section'], file_sha256=n['sha256'],
                            source_ids=[n['source_id']], source_sha256=[n['source_sha256']],
                            document_years=[n['report_year']], physical_pages=n['pages'], scope_status=status,
                            inclusion='conditional_legacy_reference' if status=='uncertain' else 'bounded_source_checked_content',
                            limitation='Entire document not implied. For uncertain: finish source review or explicitly exclude from verified release slice; retain file/history.'))
    review = load(root / 'datasets/scientific_review.json')['articles']
    provenance = load(root / 'datasets/article_provenance.json')
    for path, article in sorted(review.items()):
        # Older reviews legitimately register locators in the common provenance
        # registry rather than an optional reviewed_evidence field.
        locators = provenance[path]
        release.append(dict(kind='article', path='wiki/'+path, section='thematic_synthesis', file_sha256=digest(root/'wiki'/path),
                            source_ids=sorted({e['source_id'] for e in locators}),
                            source_sha256=sorted({e['sha256'] for e in locators}), document_years=sorted({sources[e['source_id']]['report_year'] for e in locators}),
                            physical_pages=[dict(source_id=e['source_id'],page=e['page']) for e in locators],
                            scope_status=article['status'], inclusion='selected_claims_source_checked_synthesis',
                            limitation='Selected registered assertions checked; not a claim that every paragraph/all years have been independently reviewed. Scientific specialist review remains separate.'))
    write(output, 'sprint15_release_scope.csv', release)
    return dict(notes_checked=len(audit), notes_pending=len(prior)-len(audit),
                complete=sum(r['new_status']=='complete' for r in audit), publication_records=len(records),
                calculations=len(calculations), comparisons=len(comparisons), plot_points=len(contrasts))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--require-local', action='store_true')
    args = parser.parse_args()
    print(json.dumps(build(require_local=args.require_local), ensure_ascii=False, indent=2))
