"""Rebuild the canonical section view and checked publication cells; no inferred reading."""
import argparse
from collections import Counter
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
STATUSES = {'complete', 'partial', 'indexed_only', 'not_covered', 'not_applicable', 'uncertain'}


def load(p):
    return json.loads(p.read_text(encoding='utf-8'))


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def decimal(value):
    return Decimal(value.replace(',', '.')) if re.fullmatch(r'[+-]?\d+(?:[,.]\d+)?', value) else None


def write(folder, name, rows):
    if not rows:
        raise ValueError('Refusing to create an empty dataset')
    with (folder / name).open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, list(rows[0]), lineterminator='\n')
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False, sort_keys=True) if isinstance(v, (list, dict)) else v for k, v in row.items()})


def build(root=ROOT, output=None, require_local=False):
    root = Path(root)
    output = Path(output or root / 'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in load(root / 'config/sources.json')['sources']}
    curated = load(root / 'datasets/sprint13_source_extracts.json')
    records = curated['records']
    if len({r['record_id'] for r in records}) != len(records):
        raise ValueError('Duplicate publication-cell ID')
    for r in records:
        s = sources[r['source_id']]
        if r['source_sha256'] != s['sha256'] or not 1 <= r['physical_page'] <= s['pages'] or not r['unit_original']:
            raise ValueError('Invalid source, page or unit')
        if r['qualifier'] in {'printed_missing', 'reported_missing', 'malformed_printed_value'}:
            if r['value_numeric']:
                raise ValueError('Missing or malformed publication value became numeric')
        elif decimal(r['value_original']) != decimal(r['value_numeric']):
            raise ValueError('Original precision/value was altered')
        if require_local:
            page = load(root / 'data/processed' / s['sha256'] / 'pages' / f'{r["physical_page"]:04}.json')
            if not r['exact_source_quote'] or r['exact_source_quote'] not in page['text']:
                raise ValueError('Exact quote absent from source checkpoint')
            if r['source_grid_row'] != '':
                cell = page['tables'][0]['rows'][r['source_grid_row']][r['source_grid_column']]
                if cell != r['value_original']:
                    raise ValueError('Transcription differs from the original grid cell')
            if decimal(r['value_original']) is not None and not re.search(
                    r'(?<![\d,.])' + re.escape(r['value_original']) + r'(?![\d,.])', r['exact_source_quote']):
                raise ValueError('Numeric token absent from exact quote')
    if require_local:
        import fitz
        for s in sources.values():
            p = root / 'data/raw' / (s['sha256'] + '.pdf')
            if digest(p) != s['sha256'] or p.stat().st_size != s['bytes']:
                raise ValueError('Original PDF checksum/size changed')
            with fitz.open(p) as pdf:
                if len(pdf) != s['pages']:
                    raise ValueError('Original PDF page count changed')
    write(output, 'sprint13_monitoring_records.csv', records)
    audit = load(root / 'datasets/sprint13_note_audit.json')['notes']
    if len({r['note_path'] for r in audit}) != 138:
        raise ValueError('The original 138-note audit cohort changed')
    for r in audit:
        if r['new_status'] not in STATUSES:
            raise ValueError('Unknown coverage status')
        if r['new_status'] == 'complete' and (not r['checked_pages'] or not r['evidence'] or r['verification_status'] != 'source_text_and_original_images_checked'):
            raise ValueError('Complete needs source reading and evidence')
    write(output, 'sprint13_note_audit.csv', audit)
    pending = [r for r in audit if r['verification_status'] == 'pending_source_review']
    registered_notes = {n['path']: n for n in load(root / 'datasets/knowledge_notes.json')['notes']}
    write(output, 'sprint13_review_queue.csv', [dict(note_path=r['note_path'], source_id=r['source_id'], source_sha256=r['source_sha256'], document_year=r['document_year'], registered_pages=registered_notes[r['note_path']]['pages'], next_step='Прочитать конспект и оригинал, проверить границы/числа/таблицы/рисунки; не повышать статус по метаданным.') for r in pending])
    notes = load(root / 'datasets/knowledge_notes.json')['notes']
    catalog = load(root / 'datasets/document_contents.json')['sections']
    if len({(r['source_id'],r['section_id']) for r in catalog}) != len(catalog):
        raise ValueError('Duplicate canonical contents key')
    for r in catalog:
        s=sources[r['source_id']]
        if r['source_sha256'] != s['sha256'] or r['document_year'] != s['report_year']:
            raise ValueError('Contents source version/year mismatch')
        if r['start_pdf_page'] is None:
            if r['printed_start_page'] is not None or r['candidate_end_pdf_page'] is not None:
                raise ValueError('Missing printed start was replaced by a guessed range')
        elif not (1 <= r['start_pdf_page'] <= s['pages'] and r['start_pdf_page'] == r['printed_start_page'] + r['printed_to_pdf_offset']):
            raise ValueError('Invalid printed-to-physical page mapping')
        if require_local:
            for e in r['contents_evidence']:
                native=load(root/'data/processed'/s['sha256']/'pages'/f'{e["page"]:04}.json')['text']
                if not e['quote'] or e['quote'] not in native:
                    raise ValueError('Contents quotation absent from original page')
    if require_local:
        for r in audit:
            if r['source_sha256'] != sources[r['source_id']]['sha256']:
                raise ValueError('Note audit source version mismatch')
            for e in r['evidence']:
                native=load(root/'data/processed'/r['source_sha256']/'pages'/f'{e["page"]:04}.json')['text']
                if not e['quote'] or e['quote'] not in native:
                    raise ValueError('Audit quotation absent from checked page')
    sections = []
    for r in catalog:
        row = dict(r)
        row['catalog_basis'] = 'printed_contents_visual'
        sections.append(row)
    # Explicit reviewed subdivisions absent from a shortened TOC belong to the same catalogue.
    for n in notes:
        b = n.get('reviewed_section')
        if not b:
            continue
        matches = [r for r in sections if r['source_id'] == n['source_id'] and r['body_section_number'] == b['number'] and r['start_pdf_page'] == b['start_page']]
        if matches:
            continue
        s = sources[n['source_id']]
        offset = next(r['printed_to_pdf_offset'] for r in catalog if r['source_id'] == n['source_id'] and r['printed_to_pdf_offset'] is not None)
        sections.append(dict(source_id=n['source_id'], source_sha256=n['source_sha256'], document_year=n['report_year'], section_id='body:'+b['number'], section_number_original=b['number'], title=n['section'], parent_section='main:'+b['number'].rsplit('.', 1)[0], scope='scientific_section', printed_start_page=b['start_page']-offset, start_pdf_page=b['start_page'], printed_end_page='', end_pdf_page='', candidate_end_pdf_page=b['end_page'], contents_pdf_pages=[], contents_evidence=[], toc_verification='not_listed_in_shortened_toc', boundary_verification='explicit_reviewed_section', notes='Подраздел добавлен по существующему решению полного чтения, не по пересечению страницы.', body_section_number=b['number'], start_heading_native_check='registered_source_boundary', start_heading_excerpt=b['start_marker'], end_verification='registered_source_boundary', printed_to_pdf_offset=offset, catalog_basis='explicit_source_subdivision'))
    def checked_scope(note):
        boundary=note.get('reviewed_section')
        if boundary:
            return boundary['number'],boundary['start_page']
        decision=note.get('scope_review_decision',{})
        number=re.match(r'^(\d+(?:\.\d+)+)(?:\s|$)',note.get('section',''))
        if decision.get('status')=='partial' and decision.get('reason','').strip() and number:
            return number[1],min(note['pages'])
        return '',0
    coverage = []
    for r in sections:
        related = [n for n in notes if n['source_id'] == r['source_id']]
        complete = [n for n in related if r['scope']=='scientific_section' and n.get('reviewed_section', {}).get('number') == r['body_section_number'] and n['reviewed_section']['start_page'] == r['start_pdf_page']]
        explicit = [n for n in related if r['scope']=='scientific_section' and n.get('scope_review_decision', {}).get('status') == 'partial' and re.match(r'^'+re.escape(r['body_section_number'])+r'(?:\s|$)', n.get('section', ''))] if r['body_section_number'] else []
        possible = [n for n in related if r['start_pdf_page'] and any(r['start_pdf_page'] <= p <= (r['candidate_end_pdf_page'] or r['start_pdf_page']) for p in n['pages'])]
        descendants = [n for n in related if r['scope']=='scientific_section' and r['body_section_number'] and checked_scope(n)[0].startswith(r['body_section_number']+'.') and r['start_pdf_page'] and r['start_pdf_page'] <= checked_scope(n)[1] <= r['candidate_end_pdf_page']]
        status = 'complete' if complete else 'partial' if explicit or descendants else 'uncertain' if possible and r['scope'] == 'scientific_section' else 'indexed_only'
        b = complete[0]['reviewed_section'] if complete else None
        offset = r['printed_to_pdf_offset']
        coverage.append(dict(source_id=r['source_id'], source_sha256=r['source_sha256'], document_year=r['document_year'], section_id=r['section_id'], section_number_original=r['section_number_original'], body_section_number=r['body_section_number'], title=r['title'], parent_section=r['parent_section'], scope=r['scope'], printed_start_page=r['printed_start_page'], printed_end_page=b['end_page']-offset if b else '', start_pdf_page=r['start_pdf_page'], end_pdf_page=b['end_page'] if b else '', candidate_end_pdf_page=r['candidate_end_pdf_page'], verified_physical_page_count=b['end_page']-b['start_page']+1 if b else '', coverage_status=status, toc_verification=r['toc_verification'], start_verification=r['start_heading_native_check'], end_verification='explicit_source_reading_boundary' if b else 'not_verified', notes=';'.join(sorted({n['path'] for n in complete+explicit+descendants})), known_read_descendant_notes=';'.join(n['path'] for n in descendants), possible_page_overlap_notes=';'.join(n['path'] for n in possible if n not in complete+explicit+descendants), articles=';'.join(sorted({a for n in complete+explicit+descendants for a in n['articles']})), checked_tables=next((v['checked_tables'] for v in audit if complete and v['note_path']==complete[0]['path']), next((v['tables'] for v in curated['notes'] if complete and v['path']==complete[0]['path']), '')), checked_figures=next((v['checked_figures'] for v in audit if complete and v['note_path']==complete[0]['path']), next((v['figures'] for v in curated['notes'] if complete and v['path']==complete[0]['path']), '')), limitation='Вложенные пункты не независимы. Пересечение страниц не подтверждает чтение; неизвестные концы/таблицы/рисунки оставлены пустыми. Полнота оглавления не равна полноте корпуса.'))
    write(output, 'sprint13_section_coverage.csv', coverage)
    calculations, comparisons = [], []
    def calc(key, values, formula, result, unit, reason):
        calculations.append(dict(calculation_id=key, input_record_ids=';'.join(r['record_id'] for r in values), input_values={r['record_id']:r['value_original'] for r in values}, formula=formula, result=str(result), unit=unit, observation_years=';'.join(sorted({str(r['observation_year']) for r in values})), objects=';'.join(sorted({r['object'] for r in values})), source_pages=';'.join(sorted({r['source_id']+':p'+str(r['physical_page']) for r in values})), limitation=reason))
    geology = [r for r in records if r['medium'] == 'geological_process']
    keyed = {(r['observation_year'], r['object'], r['indicator'], r['statistic']):r for r in geology}
    keys = sorted({key[1:] for key in keyed if key[0] == 2023} & {key[1:] for key in keyed if key[0] == 2024})
    for key in keys:
        a, b = keyed[(2023, *key)], keyed[(2024, *key)]
        if a['unit_original'] != b['unit_original']:
            raise ValueError('Unit mismatch in curated comparison')
        comparisons.append(dict(comparison_id='pair-'+a['record_id'], left_record=a['record_id'], right_record=b['record_id'], status='partially comparable', reason='Одноимённый участок/категория, показатель, статистика и единица в двух докладах; постоянство сети/полигонов и точная методика не установлены.', limitation='Две опубликованные годовые сводки, не индивидуальные измерения и не тренд.'))
        calc('difference-'+a['record_id'], [a,b], 'b-a', decimal(b['value_numeric'])-decimal(a['value_numeric']), a['unit_original'], 'Разность опубликованных агрегатов; частичная сопоставимость, причинная интерпретация не выполнена.')
    areas = [keyed[(year,obj,'Площадь оползневых проявлений','published_annual_aggregate')] for year in (2023,2024) for obj in ('Харанцинский','Сарайский')]
    sums = [sum(decimal(r['value_numeric']) for r in areas[i:i+2]) for i in (0,2)]
    for i,year in enumerate((2023,2024)):
        calc('olkhon-sum-'+str(year), areas[i*2:i*2+2], 'a+b', sums[i], 'км²', 'Собственная сумма двух названных участков; не общий независимо картированный полигон.')
    calc('olkhon-sum-difference', areas, '(c+d)-(a+b)', sums[1]-sums[0], 'км²', 'Не совпадает с опубликованным приростом; границы авторского агрегата неизвестны.')
    published = next(r for r in geology if r['indicator']=='Опубликованный прирост площади к2023')
    calc('olkhon-source-discrepancy', areas+[published], '(c+d)-(a+b)-published_change', sums[1]-sums[0]-decimal(published['value_numeric']), 'км²', 'Разность арифметических результатов не исправляет оригинальную площадь/методику.')
    sulfur = [r for r in records if r['medium']=='surface_water']
    maximum = next(r for r in sulfur if r['statistic']=='max')
    mean = next(r for r in sulfur if r['statistic']=='mean')
    calc('sulfate-mean-above-max', [maximum,mean], 'mean-max', decimal(mean['value_numeric'])-decimal(maximum['value_numeric']), 'мг/дм³', 'Документированное противоречие, не автоматическое исправление исходного диапазона.')
    topo=next(r for r in records if r['object']=='Топкинский')
    irk2=next(r for r in records if r['object']=='Иркутск-2')
    pore=next(r for r in records if r['medium']=='sediment_pore_water' and r['indicator']=='Минеральный азот' and r['statistic']=='mean')
    sediment=next(r for r in records if r['medium']=='sediment' and r['indicator']=='Органический азот' and r['statistic']=='mean')
    with (root/'datasets/hydrology_levels_2024.csv').open(encoding='utf-8') as stream:
        level=next(r for r in csv.DictReader(stream) if r['observation_year']=='2024')
    external_id='hydrology_levels_2024.csv:'+level['record_id']
    landslide=next(r for r in areas if r['document_year']==2024 and r['object']=='Харанцинский')
    for key,left,right,status,why in [
            ('different-irkutsk-sites',topo['record_id'],irk2['record_id'],'not comparable','Топкинский и Иркутск-2 — разные объекты, несмотря на общую городскую принадлежность.'),
            ('pore-sediment',pore['record_id'],sediment['record_id'],'not comparable','Разные среды, фракции азота и единицы: минеральный азот грунтовой воды не является органическим азотом осадка.'),
            ('lake-level-landslide',external_id,landslide['record_id'],'insufficient evidence','Годовые крайние уровни не дают синхронного ряда с измерениями площади оползня; модель причинной атрибуции отсутствует.')]:
        comparisons.append(dict(comparison_id=key,left_record=left,right_record=right,status=status,reason=why,limitation='Не объединять эти записи в единый числовой ряд.'))
    linked={r['record_id']:r for r in records}
    linked[external_id]=dict(source_id=level['source_id'],source_sha256=level['sha256'],document_year=level['report_year'],observation_year=level['observation_year'],physical_page=level['pdf_page'],indicator='Уровень воды: годовые крайние среднесуточные отметки',unit_original='м ТО',statistic=level['statistic'])
    for row in comparisons:
        for side in ('left','right'):
            record=linked[row[side+'_record']]
            for field in ('source_id','source_sha256','document_year','observation_year','physical_page','indicator','unit_original','statistic'):
                row[side+'_'+field]=record[field]
    write(output, 'sprint13_recalculations.csv', calculations)
    write(output, 'sprint13_comparability.csv', comparisons)
    write(output, 'sprint13_figure_points.csv', areas)
    review = load(root / 'datasets/scientific_review.json')
    groups={'resolved_in_wiki':'resolved','partially_resolved':'partially_resolved'}
    write(output, 'sprint13_conflict_inventory.csv', [dict(issue_id=i['id'],title=i['title'],existing_status=i['status'],resolution_group=groups.get(i['status'],'open'),primary_source_dependency='explicitly_required' if i.get('primary_source_required') else 'not_reclassified_in_this_sprint',irreducible_with_current_corpus='not_established',claim_ids=i.get('claim_ids',[]),evidence_pages=[e['source_id']+':p'+str(e['page']) for e in i.get('evidence',[])],next_step=i.get('next_step',''),verification='Инвентаризация действующего реестра, не повторная научная проверка каждого старого противоречия.') for i in review['issues']])
    claims = load(root / 'datasets/scientific_review_claims.json')['claims']
    articles=[]
    for path in sorted((root / 'wiki/syntheses').glob('*.md')):
        name=str(path.relative_to(root/'wiki'));body=path.read_text();ns=[n for n in notes if name in n['articles']]
        linked=[n['path'] for n in ns if '../'+n['path'] in body]
        articles.append(dict(article=name,sha256=digest(path),registered_notes=len(ns),direct_note_backlinks=len(linked),direct_note_paths=linked,notes_without_direct_backlink=[n['path'] for n in ns if n['path'] not in linked],selected_claims=sum(c['article']==name for c in claims),review_status=review['articles'][name]['status'],verification='Автоматическая проверка структуры49 статей; полное повторное научное чтение всех49 не заявляется.'))
    write(output, 'sprint13_article_audit.csv', articles)
    domains = [
        ('Гидрология и водный баланс', r'hydrology|water-level|water-balance'),
        ('Поверхностные воды', r'water-quality|lake-hydrochemistry|north-baikal|river-input'),
        ('Подземные воды', r'groundwater'),
        ('Гидрохимия', r'geochemistry|hydrochemistry|water-quality|phenol-control'),
        ('Гидробиология', r'hydrobiology|phytoplankton|epishura|benthos'),
        ('Радиационная обстановка', r'radiation'),
        ('Атмосферный воздух', r'air-(?!temperature)|air-monitoring'),
        ('Атмосферные выпадения', r'atmospheric-deposition|precipitation-chemistry'),
        ('Осадки и снежный покров', r'snow|precipitation'),
        ('Климатические условия', r'climate|air-temperature'),
        ('Донные отложения', r'sediment'),
        ('Загрязнение почв', r'soil-pollution|soil-chemistry'),
        ('Стойкие органические загрязнители', r'toxicants|persistent-organic'),
        ('Лесные экосистемы', r'forest'),
        ('Землепользование', r'land-categories|land-use'),
        ('Туризм', r'tourism'),
        ('Промышленное воздействие', r'industrial|thermal-energy|anthropogenic-assessment|emissions'),
        ('Сельское хозяйство', r'agriculture'),
        ('Транспорт', r'transport|road-statistics|ship|ports'),
        ('Рыбные ресурсы', r'fish|omul|sturgeon|golomyanka'),
        ('Охрана животного мира', r'hunting|seal-survey'),
        ('Экологический надзор', r'supervision|violations|enforcement|governance-selected'),
        ('Природоохранные мероприятия', r'measures|governance-selected|restoration|outcomes|object-milestones'),
        ('Очистные сооружения', r'kos|wastewater|municipal|construction-readiness|object-milestones'),
        ('Береговые и склоновые процессы', r'exogenous-processes')]
    domain_rows=[]
    for index,(title,pattern) in enumerate(domains,1):
        group=[n for n in notes if re.search(pattern,Path(n['path']).name)]
        domain_rows.append(dict(domain_id=index,domain=title,
            associated_documents=len({n['source_id'] for n in group}),
            associated_document_years=sorted({n['report_year'] for n in group}),
            note_paths=[n['path'] for n in group],
            explicitly_complete_subsections=[n['path'] for n in group if n.get('reviewed_section')],
            explicit_partial_notes=[n['path'] for n in group if n.get('scope_review_decision',{}).get('status')=='partial'],
            articles=sorted({a for n in group for a in n['articles']}),
            source_data_kind='Опубликованные показатели и описания; индивидуальность проб проверяется по конкретному набору, не по названию темы.',
            comparison_registers='sprint13_comparability.csv; sprint12_comparability.csv; sprint10_integrated_comparability.csv',
            gaps='Точные журналы/методы/границы и непрочитанные годы проверить по каталогу; отсутствие отдельного совпадения имени не доказывает отсутствия любой тематической информации.',
            mapping_rule=pattern,
            verification='Тематическая навигация по явному словарю имён конспектов; количество связанных лет не означает полного изучения темы за эти годы.'))
    write(output,'sprint13_domain_coverage.csv',domain_rows)
    return dict(notes_audited=len(audit)-len(pending),notes_pending=len(pending),old_complete=sum(r['new_status']=='complete' for r in audit),old_partial=sum(r['new_status']=='partial' for r in audit),publication_records=len(records),contents_entries=len(catalog),catalogue_rows=len(coverage),coverage=dict(Counter(r['coverage_status'] for r in coverage)),comparisons=len(comparisons),calculations=len(calculations))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--require-local',action='store_true')
    args=parser.parse_args()
    print(json.dumps(build(require_local=args.require_local),ensure_ascii=False))
