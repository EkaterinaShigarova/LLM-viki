"""Markdown knowledge inventory: explicit note coverage, source sections and indices.

Detected headings and page intersections are navigation signals, not a claim of
substantive analysis. Only registered agent-written notes count as summaries.
"""
import csv
import io
import re
from pathlib import Path
from .core import ROOT,read_json,atomic_json,atomic_text,sha256

DATE_AS_HEADING=re.compile(r'\d{1,2}\.\d{1,2}\.\d{4}\Z')


def notes(root=ROOT):
    return read_json(root/'datasets/knowledge_notes.json', {'version':1,'notes':[]})['notes']


def validate(root=ROOT,require_local=False):
    cfg={s['id']:s for s in read_json(root/'config/sources.json',{'sources':[]})['sources']}
    checked=0;seen=set();sections=set()
    for n in notes(root):
        if n['path'] in seen:raise ValueError('Duplicate document summary')
        seen.add(n['path']);p=(root/'wiki'/n['path']).resolve()
        if not p.is_relative_to((root/'wiki/notes').resolve()) or not p.is_file():raise ValueError('Invalid note path')
        if sha256(p)!=n['sha256']:raise ValueError('Note revision changed; recheck coverage/evidence')
        s=cfg[n['source_id']]
        if n['source_sha256']!=s['sha256'] or n['report_year']!=s['report_year']:raise ValueError('Stale source/note')
        if n['coverage']!='selected_subsection_partial' or n['expert_review']:raise ValueError('Unconfirmed full/expert coverage')
        boundary=n.get('reviewed_section')
        if boundary:
            start,end=boundary['start_page'],boundary['end_page']
            key=(s['id'],boundary['number'],start)
            if (key in sections or not 1<=start<=end<=s['pages']
                    or sorted(n['pages'])!=list(range(start,end+1))
                    or not all(boundary[k].strip() for k in ('start_marker','end_marker'))):
                raise ValueError('Invalid or duplicate reviewed section boundary')
            sections.add(key)
        if not n['evidence'] or sorted({r['page'] for r in n['evidence']})!=sorted(n['pages']):raise ValueError('Note coverage lacks evidence')
        text=p.read_text()
        for r in n['evidence']:
            if not 1<=r['page']<=s['pages'] or not r['quote']:raise ValueError('Invalid note evidence')
            if f"{s['id']}.md#page-{r['page']}" not in text:raise ValueError('Note lacks physical-page link')
            cache=root/'data/processed'/s['sha256']/'pages'/f"{r['page']:04d}.json"
            if cache.exists():
                if r['quote'] not in read_json(cache).get('text',''):raise ValueError('Note quote absent from primary page')
                checked+=1
            elif require_local:raise FileNotFoundError(cache)
        for name in n['articles']:
            if not (root/'wiki'/name).is_file():raise ValueError('Note points to missing synthesis')
    return {'errors':[],'notes':len(seen),'documents_with_notes':len({n['source_id'] for n in notes(root)}),
            'distinct_physical_pages_with_notes':len({(n['source_id'],p) for n in notes(root) for p in n['pages']}),
            'checked_local_note_references':checked,'full_document_completeness_established':False,'expert_review':False}


def corpus_inventory(root=ROOT):
    """Read existing checkpoint JSON/headings. Never invokes extraction or OCR."""
    records=[];sections=[]
    for s in read_json(root/'config/sources.json')['sources']:
        pages=sorted((root/'data/processed'/s['sha256']/'pages').glob('*.json'))
        if not pages:raise FileNotFoundError('Coverage inventory needs original checkpoints')
        record={'source_id':s['id'],'report_year':s.get('report_year'),'publication_year':s.get('publication_year'),
                'source_sha256':s['sha256'],'authenticity':s['authenticity'],'original_path':f"data/raw/{s['sha256']}.pdf",
                'declared_pages':s['pages'],'checkpoint_pages':len(pages),'ok_pages':0,'text_pages':0,'ocr_pages':0,
                'detected_tables':0,'image_occurrences':0,'image_records_without_asset':0,
                'missing_image_files':0,'machine_markdown_pages':0,'candidate_sections':0}
        detected=set()
        for p in pages:
            row=read_json(p);record['ok_pages']+=row['status']=='ok';record['text_pages']+=bool(row.get('text','').strip())
            record['ocr_pages']+=row.get('method','').startswith('ocr')
            record['detected_tables']+=len(row.get('tables',[]));record['image_occurrences']+=len(row.get('images',[]))
            record['machine_markdown_pages']+=(p.parent.parent/'markdown'/f'{p.stem}.md').is_file()
            for image in row.get('images',[]):
                if not image.get('asset'):record['image_records_without_asset']+=1
                elif not (p.parent.parent/image['asset']).is_file():record['missing_image_files']+=1
            for h in row.get('headings',[]):
                title=' '.join(h['text'].split())
                m=re.match(r'^(\d+(?:\.\d+){1,4})\.?\s+([^\d].{5,150})$',title)
                if not m or DATE_AS_HEADING.fullmatch(m[1]) or re.search(r'\.{3}|таблица|рис\.',title,re.I) or int(p.stem)<5:continue
                key=(m[1],title)
                if key in detected:continue
                detected.add(key)
                sections.append({'source_id':s['id'],'section':m[1],'title':title,'start_page':int(p.stem),
                                 'heading_status':'detected_unreviewed_boundary','boundary_completeness':'not_established'})
        record['candidate_sections']=len(detected);records.append(record)
    atomic_json(root/'datasets/corpus_inventory.json',{'version':1,'documents':records,'sections':sections,
                'note':'Detected headings are incomplete navigation aids, not verified chapter boundaries or source summaries.'})
    return records,sections


def build(root=ROOT):
    """Maintain simple Markdown/CSV views of existing agent-written knowledge."""
    if not (root/'datasets/knowledge_notes.json').exists():return {'notes':0}
    from .wiki import write_page
    cfg=read_json(root/'config/sources.json')['sources'];entries=notes(root)
    inventory=read_json(root/'datasets/corpus_inventory.json',{'documents':[],'sections':[]})
    contents=read_json(root/'datasets/document_contents.json',{'sections':[]})
    if contents['sections']:
        # The visual contents registry supersedes machine-detected navigation.
        # It confirms printed entries, not complete reading or unverified ends.
        inventory=dict(inventory,sections=[dict(source_id=r['source_id'],
            section=r.get('body_section_number') or r['section_number_original'],
            title=r['title'],start_page=r['start_pdf_page'],
            candidate_end_page=r['candidate_end_pdf_page'])
            for r in contents['sections'] if r['scope']=='scientific_section'
            and r.get('start_pdf_page') and r.get('section_number_original')])
    w=root/'wiki';rows=[]
    cov=['# Покрытие исходного корпуса','',
         'Техническое извлечение, конспектирование, тематический синтез и экспертная проверка — разные стадии. '
         'Наличие конспекта отдельных страниц не означает полноты раздела или доклада.','',
         '| Доклад | Историческое извлечение / страниц PDF | Конспекты разделов | Страницы в конспектах | Пробелы |',
         '| --- | ---: | ---: | ---: | --- |']
    for s in sorted(cfg,key=lambda s:s.get('report_year') or 0):
        group=[n for n in entries if n['source_id']==s['id']]
        distinct=sorted({p for n in group for p in n['pages']})
        docdir=w/'notes'/s['id'];docdir.mkdir(parents=True,exist_ok=True)
        lines=[f"# Конспекты доклада {s.get('report_year')}",'',f"Источник: `{s['id']}`; SHA256 `{s['sha256']}`.",'',
               f"[Страницы и оригинал](../../sources/{s['id']}.md)",'',
               'Конспекты ниже охватывают выбранные подразделы; остальные страницы ещё требуют содержательного чтения.','']
        for n in group:lines += [f"- [{n['title']}]({Path(n['path']).name}) — физические PDF-страницы {', '.join(map(str,n['pages']))}."]
        if contents['sections']:
            lines += ['', '## Содержание и исследованные границы','',
                      'Основа навигации — визуально сверенное печатное оглавление и явно зарегистрированные подпункты. '
                      'Непроверенные окончания остаются кандидатами, а наличие пункта не означает его чтения. '
                      '[Полный каталог с приложениями и служебными материалами](../../../datasets/document_contents.json).','']
        else:
            lines += ['', '## Обнаруженные заголовки и открытые пробелы','',
                      'Это машинно найденные заголовки, не гарантированное оглавление. Границы и полноту нужно проверить по документу.','']
        reviewed={(r['number'],r['start_page']):n for n in group if (r:=n.get('reviewed_section'))}
        ss=sorted([x for x in inventory['sections'] if x['source_id']==s['id']
                   and not DATE_AS_HEADING.fullmatch(x['section'])
                   and not any(number==x['section'] and start<x['start_page']<=n['reviewed_section']['end_page']
                               for (number,start),n in reviewed.items())],key=lambda x:x['start_page'])
        # A manually checked section can be absent from the historical heading
        # detector. Its explicit boundary decision must not disappear from views.
        detected_keys={(x['section'],x['start_page']) for x in ss}
        for (number,start),note in reviewed.items():
            if (number,start) not in detected_keys:
                ss.append({'source_id':s['id'],'section':number,
                           'title':note['section'],'start_page':start})
        ss.sort(key=lambda x:x['start_page'])
        for i,sec in enumerate(ss):
            end=sec.get('candidate_end_page') or (max(sec['start_page'],ss[i+1]['start_page']-1) if i+1<len(ss) else s['pages'])
            ranges=s.get('wiki_page_ranges')
            in_scope=not ranges or any(a<=sec['start_page']<=b for a,b in ranges)
            stop=s.get('wiki_stop_before',{}).get(str(sec['start_page']))
            if stop and sec['title'].startswith(stop):in_scope=False
            scope='outside_configured_baikal_scope' if not in_scope else ('configured_baikal_range' if ranges else 'document_scope_unreviewed')
            exact=reviewed.get((sec['section'],sec['start_page'])) if in_scope else None
            linked=[n for n in group if in_scope and ('reviewed_section' not in n
                    or n['reviewed_section']['number'].startswith(sec['section']+'.'))
                    and sec['section'] not in n.get('excluded_sections', [])
                    and any(sec['start_page']<=p<=end for p in n['pages'])]
            articles=sorted({a for n in linked for a in n['articles']})
            gap=('partial_selected_pages_only' if linked else 'not_summarized') if in_scope else 'outside_baikal_scope'
            boundary_status='unreviewed_navigation_range'
            if exact:
                end=exact['reviewed_section']['end_page']
                linked=[exact]
                articles=sorted(exact['articles'])
                gap='reviewed_note_section'
                boundary_status='checked_physical_page_boundaries'
            rows.append({'source_id':s['id'],'report_year':s['report_year'],'section':sec['section'],'heading':sec['title'],
                         'start_page':sec['start_page'],'candidate_end_page':end,
                         'notes':' | '.join(n['path'] for n in linked),'themes':' | '.join(sorted({t for n in linked for t in n['themes']})),
                         'articles':' | '.join(articles),'coverage':gap,'boundary_status':boundary_status,'scope_status':scope})
            label='; '.join(f"[{n['title']}]({Path(n['path']).name})" for n in linked) or 'конспекта пока нет'
            if exact:
                r=exact['reviewed_section']
                lines.append(f"- {sec['title']} (PDF{sec['start_page']}–{end}): {label}. "
                             f"Начало: {r['start_marker']}. Конец: {r['end_marker']}.")
            elif in_scope:
                lines.append(f"- {sec['title']} (PDF{sec['start_page']}): {label}. Полнота раздела не установлена.")
            else:
                lines.append(f"- {sec['title']} (PDF{sec['start_page']}): вне заданного Байкальского раздела обзора; не очередь тематического наполнения.")
        lines += ['','[Покрытие корпуса](../../coverage.md) · [Главный индекс](../../index.md)']
        write_page(docdir/'index.md','\n'.join(lines)+'\n')
        cov.append(f"| [{s.get('report_year')}](notes/{s['id']}/index.md) | {s.get('extracted_pages',0)}/{s['pages']} | {len(group)} | {len(distinct)} | Всё вне явно указанных страниц; полнота внутри них также не утверждается |")
    output=io.StringIO();fields=['source_id','report_year','section','heading','start_page','candidate_end_page','notes','themes','articles','coverage','boundary_status','scope_status']
    writer=csv.DictWriter(output,fieldnames=fields,lineterminator='\n');writer.writeheader();writer.writerows(rows)
    atomic_text(root/'datasets/coverage_matrix.csv',output.getvalue())
    cov+=['','[Машиночитаемая матрица](../datasets/coverage_matrix.csv) различает проверенные границы и предполагаемые диапазоны разделов; '
          'пересечение страниц с конспектом — навигационный сигнал, не подтверждение полноты. '+
          ('Печатные оглавления бывают сокращёнными; глубокие подпункты и непроверенные окончания остаются явными пробелами.' if contents['sections'] else 'Некоторые заголовки не распознаются; за пределами известных диапазонов также остаются пробелы.'),'',
          'Столбец технического извлечения показывает историческое состояние реестра. Локальный кэш может содержать меньше страниц.','',
          '[Нерешённые вопросы](questions.md) · [Приоритеты](../docs/REMAINING.md) · [История покрытия](../PROGRESS.md)']
    write_page(w/'coverage.md','\n'.join(cov)+'\n')
    for field,title,name in [('report_year','По годам докладов','years'),('territories','По территориям','territories'),('indicators','По показателям и методам','indicators')]:
        groups={}
        for n in entries:
            values=[n[field]] if field=='report_year' else n[field]
            for v in values:groups.setdefault(str(v),[]).append(n)
        text=[f'# {title}','','Индекс конспектов; совпадение названия показателя не разрешает межгодовое сравнение.','']
        for value,group in sorted(groups.items()):
            text += [f'## {value}','']
            for n in group:text += [f"- [{n['title']}](../{n['path']}) — доклад {n['report_year']}."]
            text+=['']
        text+=['[Главный индекс](../index.md)']
        write_page(w/'indexes'/f'{name}.md','\n'.join(text)+'\n')
    index=['# LLM-viki: экологический мониторинг Байкала и БПТ','',
           'Постоянная научная Markdown-база: источники → подробные конспекты → связанные тематические статьи.','',
           '- [Тематический каталог](catalog.md)','- [Конспекты и покрытие корпуса](coverage.md)',
           '- [Годы](indexes/years.md) · [Территории](indexes/territories.md) · [Показатели](indexes/indicators.md)',
           '- [Нерешённые вопросы](questions.md) · [Вход для другого ИИ](AI_READER.md)',
           '- [Журнал](LOG.md) · [Происхождение источников](../SOURCES.md)','','## Тематические статьи','']
    for p in sorted((w/'syntheses').glob('*.md')):index.append(f"- [{p.read_text().splitlines()[0].lstrip('# ')}](syntheses/{p.name})")
    index+=['','## Документы и конспекты','']
    for s in sorted(cfg,key=lambda s:s.get('report_year') or 0):index.append(f"- [Доклад {s.get('report_year')}: конспекты](notes/{s['id']}/index.md) · [первичные страницы](sources/{s['id']}.md)")
    index+=['','## Тематические выдержки и объекты','']
    for folder in ['topics','entities','queries']:
        for p in sorted((w/folder).glob('*.md')):index.append(f"- [{p.read_text().splitlines()[0].lstrip('# ')}]({folder}/{p.name})")
    write_page(w/'index.md','\n'.join(index)+'\n')
    return {'notes':len(entries),'documents_with_notes':len({n['source_id'] for n in entries}),'coverage_rows':len(rows)}
