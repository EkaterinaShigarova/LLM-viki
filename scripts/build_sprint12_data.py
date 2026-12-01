"""Rebuild sourced groundwater/radiation data; retain publication versions and missing cells."""
import argparse
import csv
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RADIATION_MEDIA = {'network', 'gamma', 'aerosol', 'deposition_daily', 'aerosol_isotope', 'deposition_isotope'}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def rows(path):
    with path.open(encoding='utf-8') as stream:
        return list(csv.DictReader(stream))


def write(folder, name, data):
    if not data:
        raise ValueError('Refusing to create an empty dataset')
    with (folder / name).open('w', encoding='utf-8', newline='') as stream:
        writer = csv.DictWriter(stream, list(data[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(data)


def number(value):
    return Decimal(value.replace(',', '.')) if re.fullmatch(r'[+-]?\d+(?:[,.]\d+)?', value) else None


def build(root=ROOT, output=None, require_local=False):
    root = Path(root)
    output = Path(output or root / 'datasets')
    output.mkdir(parents=True, exist_ok=True)
    sources = {s['id']: s for s in read(root / 'config/sources.json')['sources']}
    data = read(root / 'datasets/sprint12_source_extracts.json')
    records = data['records']
    if len({r['record_id'] for r in records}) != len(records):
        raise ValueError('Duplicate source-cell identifiers')
    for r in records:
        s = sources[r['source_id']]
        if (s['sha256'] != r['source_sha256'] or not 1 <= r['physical_page'] <= s['pages']
                or not r['unit_original']):
            raise ValueError('Invalid source version, page or unit')
        if r['qualifier'] == 'printed_missing' and number(r['value_numeric']) is not None:
            raise ValueError('Printed dash was turned into a number')
        if require_local:
            page = read(root / 'data/processed' / s['sha256'] / 'pages' / f'{r["physical_page"]:04}.json')
            if not r['exact_source_quote'] or r['exact_source_quote'] not in page['text']:
                raise ValueError('Exact quote absent from native page')
            if number(r['value_original']) is not None:
                if (not re.search(r'(?<![\d,.])' + re.escape(r['value_original']) + r'(?![\d,.])', r['exact_source_quote'])
                        or number(r['value_original']) != number(r['value_numeric'])):
                    raise ValueError('Numeric value does not match its original source token')
            if r.get('source_row_prefix'):
                cells = re.findall(r'(?<![\w,.])(?:[+-]?\d+(?:[,.]\d+)?|[–-])(?=\s|$)', r['exact_source_quote'])
                if (not r['exact_source_quote'].strip().startswith(r['source_row_prefix'])
                        or cells[r['source_column_index'] - 1] != r['value_original']):
                    raise ValueError('Groundwater table cell does not match its source row/column')
            elif r.get('source_column_index'):
                cells = r['exact_source_quote'].split()
                if (int(cells[0]) != r['observation_year'] or
                        cells[r['source_column_index']] != r['value_original']):
                    raise ValueError('Historical groundwater cell does not match its original year/column')
    if require_local:
        import fitz
        for s in sources.values():
            p = root / 'data/raw' / (s['sha256'] + '.pdf')
            if hashlib.sha256(p.read_bytes()).hexdigest() != s['sha256'] or p.stat().st_size != s['bytes']:
                raise ValueError('Raw checksum or size mismatch')
            with fitz.open(p) as pdf:
                if len(pdf) != s['pages']:
                    raise ValueError('Raw page count mismatch')
    groundwater = [r for r in records if r['medium'].startswith('groundwater')]
    radiation = [dict(r, origin_dataset='sprint12_source_extracts.json', origin_record_id=r['record_id'], origin_field='value_original')
                 for r in records if r['medium'] in RADIATION_MEDIA]
    write(output, 'sprint12_groundwater_records.csv', groundwater)
    write(output, 'sprint12_new_radiation_records.csv', [r for r in records if r['medium'] in RADIATION_MEDIA])
    # Existing publications are reused by cell identity, never counted as new samples.
    template = {k: '' for k in radiation[0]}
    def imported(filename, identifier, field, sid, sha, doc, year, page, area, station, medium, indicator, value, unit, statistic, quote, limitations):
        key = f'{filename}|{identifier}|{field}'
        row = dict(template)
        row.update(record_id='s12reuse-' + hashlib.sha256(key.encode()).hexdigest()[:20],
                   source_id=sid, source_sha256=sha, document_year=doc, observation_year=year,
                   physical_page=int(page), territory=area, station=station, medium=medium,
                   indicator=indicator, value_original=value, value_numeric=value if number(value) is not None else '',
                   unit_original=unit, statistic=statistic, observation_period=str(year), exact_source_quote=quote,
                   evidence_locator='Прежний набор, строка ' + identifier + ', поле ' + field,
                   limitations=limitations, origin_dataset=filename, origin_record_id=identifier, origin_field=field)
        if not value:
            row['qualifier'] = 'inherited_missing_not_zero'
        radiation.append(row)
    old = read(root / 'datasets/sprint11_source_extracts.json')
    for r in old['table_rows']:
        if r['table_or_figure'] != '1.2.9.1':
            continue
        medium = ('gamma' if r['indicator'] == 'МЭД' else 'aerosol' if r['indicator'] == 'Радиоактивные аэрозоли' else 'deposition_daily')
        for field, year in [('first_value_original', r['first_observation_year']), ('second_value_original', r['second_observation_year']), ('published_change_percent', r['second_observation_year'])]:
            imported('sprint11_table_transcription.csv', r['record_id'], field, r['source_id'], r['source_sha256'],
                     r['document_year'], year, r['physical_page'], r['territory'], 'региональная сеть', medium,
                     r['indicator'], r[field], '%' if field == 'published_change_percent' else r['unit_original'],
                     'published_change_percent' if field == 'published_change_percent' else r['statistic'],
                     r['exact_source_quote'], r['limitations'])
    for r in old['prose_records']:
        medium = 'aerosol_isotope' if 'Аэрозоли' in r['indicator'] else 'deposition_daily' if 'Бета' in r['indicator'] else 'gamma'
        imported('sprint11_radiation_prose.csv', r['record_id'], 'value_original', r['source_id'], r['source_sha256'],
                 r['document_year'], r['observation_year'], r['physical_page'], r['territory'], r['territory'], medium,
                 r['indicator'], r['value_original'], r['unit_original'], r['statistic'], r['exact_source_quote'], r['limitations'])
    for r in rows(root / 'datasets/radiation2023_messages.csv'):
        label = r['indicator'].lower()
        medium = ('network' if 'число пунктов' in r['statistic'] else 'aerosol_isotope' if 'аэрозол' in label and any(n in label for n in ['be', 'cs', 'k', 'na', 'pb'])
                  else 'aerosol' if 'аэрозол' in label else
                  'deposition_isotope' if 'выпад' in label and any(n in label for n in ['7be', '40k', '137cs', '210pb']) else
                  'deposition_daily' if 'выпад' in label else 'gamma')
        year = int(r['observation_period']) if re.fullmatch(r'\d{4}', r['observation_period']) else ''
        imported('radiation2023_messages.csv', r['id'], 'value_as_printed', r['source_id'], r['source_sha256'], 2023,
                 year, r['pdf_page'], r['territory'], r['station'], medium, r['indicator'], r['value_as_printed'],
                 r['unit_as_printed'], r['statistic'], '', r['limitations'] + '; Ячейка унаследована, не новое извлечение и не новая проба.')
    if len({r['record_id'] for r in radiation}) != len(radiation):
        raise ValueError('Duplicate lineage identities in radiation union')
    for r in radiation:
        unit = r['unit_original']
        r['quantity_kind'] = ('network_count' if r['medium'] == 'network' else
                              'published_relative_ratio_or_change' if unit in ('%', 'раз') else
                              'exposure_dose_rate' if 'мкР' in unit else
                              'gamma_dose_rate_definition_not_harmonized' if r['medium'] == 'gamma' else
                              'volumetric_activity' if 'aerosol' in r['medium'] else
                              'daily_surface_activity' if r['medium'] == 'deposition_daily' else
                              'surface_activity')
    write(output, 'sprint12_radiation_multiyear.csv', radiation)
    # Explicit selections for figures; do not merge retrospectively republished values.
    series = []
    def point(name, year, r, unit):
        if number(r['value_numeric']) is None:
            raise ValueError('A nonnumeric or missing record cannot become a plotted point')
        series.append(dict(series=name, observation_year=year, record_id=r['record_id'],
                           source_id=r['source_id'], source_sha256=r['source_sha256'], physical_page=r['physical_page'],
                           value_original=r['value_original'], value_numeric=r['value_numeric'], unit_original=r['unit_original'],
                           unit_for_display=unit, statistic=r['statistic'], comparability_status='partially comparable',
                           limitation='Опубликованный агрегат, неполные методы/состав проб; не доказательство тренда. Пунктуация единицы на оси унифицирована, значение не пересчитано.'))
    for year in range(2016, 2025):
        if year in range(2017, 2022):
            r = next(r for r in radiation if r['document_year'] == year and r['indicator'] == 'Гамма-фон' and r['territory'].startswith('Иркутская'))
        elif year == 2023:
            r = next(r for r in radiation if r['origin_record_id'] == 'radiation2023-018')
        else:
            r = next(r for r in radiation if r['origin_dataset'] == 'sprint11_radiation_prose.csv' and r['document_year'] == year
                     and r['indicator'] == 'Региональный гамма-фон' and r['territory'].startswith('Иркутская'))
        point('Иркутская часть БПТ: средний гамма-фон', year, r, 'мкЗв/ч')
    for year in range(2015, 2025):
        if year in range(2017, 2022):
            r = next(r for r in radiation if r['document_year'] == year and r['station'] == 'Хилок' and r['statistic'] == 'annual_mean')
        elif year == 2023:
            r = next(r for r in radiation if r['origin_record_id'] == 'radiation2023-057')
        elif year in (2015, 2016):
            r = next(r for r in radiation if r['origin_dataset'] == 'sprint11_table_transcription.csv' and r['document_year'] == year
                     and r['origin_field'] == 'second_value_original' and r['indicator'] == 'Бета-активность выпадений'
                     and r['territory'].startswith('Забайкальский') and r['statistic'] == 'mean')
        else:
            r = next(r for r in radiation if r['origin_dataset'] == 'sprint11_radiation_prose.csv'
                     and r['document_year'] == year and r['territory'] == 'Хилок')
        point('Хилок: средняя бета-активность выпадений', year, r, 'Бк/(м²·сутки)')
    write(output, 'sprint12_radiation_plot_points.csv', series)
    comparisons, calculations = [], []
    def compare(key, left, right, status, reason):
        comparisons.append(dict(comparison_id=key, left_record=left, right_record=right,
                                comparability_status=status, reason=reason,
                                limitation='Статус относится к указанным объектам/величинам, не к теме целиком.'))
    def calc(key, a, b, formula, result, unit, refs, limitation):
        calculations.append(dict(calculation_id=key, first_value=str(a), second_value=str(b), formula=formula,
                                 result=str(result), unit=unit, record_ids=refs, limitation=limitation))
    for name in sorted({r['series'] for r in series}):
        group = sorted((r for r in series if r['series'] == name), key=lambda r: r['observation_year'])
        for a, b in zip(group, group[1:]):
            compare(f'rad-{a["observation_year"]}-{b["observation_year"]}-{a["record_id"]}', a['record_id'], b['record_id'],
                    'partially comparable', 'Именованный пункт/регион и единица согласованы; приборы и усреднение не раскрыты. Для Иркутской части сеть меняется с18 на20 пунктов в2022.')
            av, bv = number(a['value_numeric']), number(b['value_numeric'])
            calc('difference-' + a['record_id'], av, bv, 'second-first', bv-av, a['unit_for_display'],
                 a['record_id']+';'+b['record_id'], 'Разность опубликованных округлённых агрегатов, не оценка тренда или дозы населению.')
    # Repeated administrative tables retain both versions; deduplication only in selected plots.
    historical = [r for r in groundwater if r['statistic'] == 'annual_reported_rate']
    keyed = {(r['document_year'], r['observation_year'], r['indicator']): r for r in historical}
    checks = []
    for year in range(2013, 2022):
        indicators = sorted({r['indicator'] for r in historical if r['observation_year'] == year})
        for indicator in indicators:
            a, b = keyed[(2021, year, indicator)], keyed[(2022, year, indicator)]
            same = (number(a['value_numeric']) == number(b['value_numeric']) if number(a['value_numeric']) is not None
                    else a['value_original'] == b['value_original'])
            checks.append(dict(observation_year=year, indicator=indicator, first_record=a['record_id'], second_record=b['record_id'],
                               first_value=a['value_original'], second_value=b['value_original'], same=str(same).lower(),
                               interpretation='Повторная публикация, не независимые измерения; прочерки не являются нулями.'))
            compare('repeat-'+a['record_id'], a['record_id'], b['record_id'], 'directly comparable' if same else 'insufficient evidence',
                    'Проверка одинаковой ячейки ретроспективы2021/2022; ' + ('значения совпали.' if same else 'значения различаются, оба сохранены.'))
    write(output, 'sprint12_groundwater_republication.csv', checks)
    water_points = []
    for year in range(2015, 2023):
        gross = keyed[(2022, year, 'Добыча и извлечение всего')]
        use = keyed[(2022, year, 'Использовано всего')]
        loss = keyed[(2022, year, 'Потери и сброс без использования')]
        drinking = keyed[(2022, year, 'ХПВ')]
        av, uv, lv, dv = [number(r['value_numeric']) for r in (gross, use, loss, drinking)]
        ids = ';'.join(r['record_id'] for r in (gross, use, loss, drinking))
        for suffix, formula, result, unit in [('loss-share', '100*loss/gross', 100*lv/av, '%'),
                                               ('drinking-share', '100*drinking/used', 100*dv/uv, '%'),
                                               ('balance-residual', 'gross-used-loss', av-uv-lv, 'тыс. м³/сут')]:
            calc(f'gw-{year}-{suffix}', uv if suffix == 'drinking-share' else av, lv if suffix == 'loss-share' else dv if suffix == 'drinking-share' else uv+lv,
                 formula, result, unit, ids, 'Округлённые опубликованные суточные расходы. Потери включают сброс без использования; изменение не приписывается эффективности отдельного сооружения.')
        for r in (gross, use, loss):
            water_points.append(dict(observation_year=year, indicator=r['indicator'], value_original=r['value_original'],
                                     unit=r['unit_original'], record_id=r['record_id'], source_id=r['source_id'], physical_page=r['physical_page'],
                                     limitation='Контекст Иркутской ЦЭЗ; ретроспектива доклада2022. Не экологическая концентрация и не годовой объём.'))
        if year > 2015:
            compare('water-'+str(year), keyed[(2022, year-1, 'Добыча и извлечение всего')]['record_id'], gross['record_id'],
                    'partially comparable', 'Одна опубликованная ретроспектива и контекст Иркутской ЦЭЗ; неизвестны постоянство водозаборов и полнота учёта.')
    write(output, 'sprint12_groundwater_plot_points.csv', water_points)
    calc('spasskoe-share', '62.3', '111.6', '100*62.3/111.6', Decimal('62.3')/Decimal('111.6')*100, '%', 's12-33880b13497c01b4efeb;s12-14d931c9947ad0e99cd7',
         'Источник сообщает62,3%; расчёт не исправляет исходную долю.')
    calc('spasskoe-alternatives', '62.3', '69.5', '69.5-62.3', Decimal('69.5')-Decimal('62.3'), 'тыс. м³/сут', 's12-33880b13497c01b4efeb;s12-93527f9891cf75562d60',
         'Методика разграничения двух расходов не установлена; оба сохранены.')
    compare('gw-wells-2021-2022', '2021:PDF107:1002/6а', '2022:PDF102:несколько десятков скважин', 'not comparable',
            'Разные скважины/совокупности, статистики и единицы ПДК/мг/л; нельзя назначить диапазон2022 скважине1002.')
    compare('gw-network-2024', '2024:PDF100:155', '2024:PDF100:159', 'partially comparable',
            'Четыре новых пункта созданы2024 и введены01.01.2025; разные временные срезы объясняют арифметику155+4, но нет поимённого паспорта всех159.')
    compare('gamma-2015-2016', '2015:мкР/час', '2016:мкЗв/час', 'not comparable',
            'Экспозиционная/амбиентная величины и неоднозначная терминология; математически обоснованный точный коэффициент не установлен.')
    compare('snow-samples-2023-2024', '2023:PDF177:109–130/40–41 дней', '2024:PDF150:117–140/51–52 дня', 'partially comparable',
            'Те же три названия районов, но разные периоды накопления суши/льда; неизвестны число, координаты проб и водный запас.')
    compare('climate-bases', '2021:PDF288:WSDI1961–1990', '2025:PDF35–36:ОПА1991–2020', 'not comparable',
            'Разные показатели и базовые периоды; нельзя объединять как одну температурную аномалию.')
    compare('climate-2024-norm', '2024:PDF153–159:температурные аномалии', '2025:PDF35:распоряжение197-Р в контексте ОПА', 'insufficient evidence',
            'Ссылка на общую норму не устанавливает фактическую базу расчёта регионального обзора2024.')
    write(output, 'sprint12_comparability.csv', comparisons)
    by_id = {r['record_id']: r for r in [*records, *radiation]}
    for result in calculations:
        inputs = [by_id[key] for key in result['record_ids'].split(';')]
        result['observation_years'] = ';'.join(sorted({str(r['observation_year']) for r in inputs}))
        result['territories'] = ';'.join(sorted({r['territory'] for r in inputs}))
        result['source_pages'] = ';'.join(sorted({r['source_id'] + ':p' + str(r['physical_page']) for r in inputs}))
        result['input_values_json'] = json.dumps({r['record_id']: r['value_numeric'] for r in inputs}, ensure_ascii=False, sort_keys=True)
    write(output, 'sprint12_recalculations.csv', calculations)
    audit = read(root / 'datasets/sprint12_method_audit.json')
    if require_local:
        for entry in [*audit['climate_norms'], *audit['groundwater_document_inventory']]:
            quote = entry.get('exact_source_quote', '')
            page_number = entry.get('physical_page', entry.get('evidence_page'))
            if not quote or not page_number:
                continue  # Explicitly absent external/scope information is not a fabricated quote.
            source = sources[entry['source_id']]
            if entry['source_sha256'] != source['sha256'] or not 1 <= int(page_number) <= source['pages']:
                raise ValueError('Invalid methodological source locator')
            cache = root / 'data/processed' / source['sha256'] / 'pages' / f'{int(page_number):04}.json'
            if cache.exists():
                native = read(cache)['text']
            else:
                with fitz.open(root / 'data/raw' / (source['sha256'] + '.pdf')) as pdf:
                    native = pdf[int(page_number) - 1].get_text('text')
            if quote not in native:
                raise ValueError('Methodological locator absent from original page')
    write(output, 'sprint12_groundwater_document_inventory.csv', audit['groundwater_document_inventory'])
    write(output, 'sprint12_climate_norms.csv', audit['climate_norms'])
    write(output, 'sprint12_external_attempts.csv', audit['external_attempts'])
    decisions = read(root / 'config/sprint12_scope_decisions.json')
    write(output, 'sprint12_old_note_decisions.csv', decisions['old_note_decisions'])
    notes = read(root / 'datasets/knowledge_notes.json')['notes']
    scope_audit = []
    reviewed = {r['note_path']: r for r in decisions['old_note_decisions']}
    new_paths = {f'notes/{n["source_id"]}/{n["name"]}.md': n for n in data['notes']}
    from scripts.build_sprint11_coverage import note_status
    previous_decisions = read(root / 'config/sprint11_verified_sections.json')['sections']
    for n in notes:
        status, level = note_status(n, previous_decisions)
        if n['path'] in reviewed:
            status, level = 'partial', reviewed[n['path']]['review_level']
        elif n['path'] in new_paths:
            status = 'complete' if new_paths[n['path']]['complete'] else 'partial'
            level = 'sprint12_source_text_and_images_checked'
        scope_audit.append(dict(note_path=n['path'], source_id=n['source_id'], source_sha256=n['source_sha256'],
                                document_year=n['report_year'], physical_pages=';'.join(map(str, n['pages'])),
                                coverage_status=status, review_level=level,
                                limitation='Полнота относительно заявленного подраздела; не полнота документа и не независимая рецензия.'))
    write(output, 'sprint12_note_scope_audit.csv', scope_audit)
    queued = set(decisions['baseline_uncertain_paths']) - set(reviewed)
    write(output, 'sprint12_old_note_review_queue.csv', [dict(
        note_path=n['path'], source_id=n['source_id'], source_sha256=n['source_sha256'], report_year=n['report_year'],
        physical_pages=';'.join(map(str, n['pages'])), next_step='Сверить весь конспект с оригиналом и границами; не повышать статус по названию или диапазону.')
        for n in notes if n['path'] in queued])
    boundaries = []
    for n in data['notes']:
        if n['complete']:
            boundaries.append(dict(source_id=n['source_id'], source_sha256=n['source_sha256'], document_year=n['year'],
                                   section_id=n['section'], start_pdf_page=min(n['pages']), end_pdf_page=max(n['pages']),
                                   start_marker=n['start_marker'], end_marker=n['end_marker'], status='complete',
                                   evidence='Полное чтение текста, всех указанных таблиц/рисунков, примечаний и оригинальных изображений.',
                                   note_path=f'notes/{n["source_id"]}/{n["name"]}.md'))
    write(output, 'sprint12_verified_boundaries.csv', boundaries)
    coverage = []
    for r in rows(root / 'datasets/coverage_matrix.csv'):
        context = [n for n in notes if n.get('additional_context_outside_primary_range') and n['source_id'] == r['source_id']
                   and n['section'].startswith(r['section'] + ' ')]
        status = ('complete' if r['coverage'] == 'reviewed_note_section' else
                  'partial' if context else 'not_applicable' if r['coverage'] == 'outside_baikal_scope' else
                  'partial' if r['notes'] else 'indexed_only')
        coverage.append(dict(**r, coverage_status=status,
                             additional_context_notes=';'.join(n['path'] for n in context),
                             reading_basis='explicit_reviewed_section' if status == 'complete' else
                             'selected_named_context_outside_old_primary_range' if context else 'no_full_section_claim'))
    write(output, 'sprint12_coverage_matrix.csv', coverage)
    return dict(new_source_records=len(records), groundwater_records=len(groundwater), radiation_records=len(radiation),
                new_radiation_records=sum(r['medium'] in RADIATION_MEDIA for r in records),
                calculations=len(calculations), comparisons=len(comparisons), republished_groundwater_cells=len(checks))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--require-local', action='store_true')
    args = parser.parse_args()
    print(json.dumps(build(require_local=args.require_local), ensure_ascii=False))
