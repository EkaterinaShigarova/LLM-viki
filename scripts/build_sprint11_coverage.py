"""Rebuild reviewed coverage and transcriptions; no inference of reading from page overlap."""
import argparse
import csv
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_rows(folder, name, rows):
    with (folder / name).open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def section_key(row):
    return row["source_id"], row["section_id"], int(row["start_pdf_page"])


def duplicate_sections(sections):
    """Shared boundary pages in different sections are intentional, not duplicates."""
    seen = set()
    duplicates = []
    for row in sections:
        key = section_key(row)
        if key in seen:
            duplicates.append(key)
        seen.add(key)
    return duplicates


def contains_numeric_value(quote, value):
    """A page number or the tail of another decimal is not the stated value."""
    return bool(re.search(r"(?<![\d,.])" + re.escape(value) + r"(?![\d,.])", quote))


def note_status(note, verified):
    """A matching reviewed decision is required; matching page intervals is insufficient."""
    scope_decision = note.get("scope_review_decision", {})
    if scope_decision.get("status") == "partial" and scope_decision.get("reason", "").strip():
        return "partial", "explicit_fragment_scope_decision"
    if any(note["path"] in r.get("supporting_note_paths", "").split(";") for r in verified):
        return "partial", "source_and_note_checked_supporting_fragment"
    decision = next((r for r in verified if r["note_path"] == note["path"]), None)
    boundary = note.get("reviewed_section")
    if decision and boundary:
        if (int(decision["start_pdf_page"]) == boundary["start_page"]
                and int(decision["end_pdf_page"]) == boundary["end_page"]
                and decision["section_id"] == boundary["number"]
                and decision["evidence"].strip()
                and sorted(note["pages"]) == list(range(boundary["start_page"], boundary["end_page"] + 1))):
            return "complete", "source_and_note_checked_sprint11"
        return "uncertain", "reviewed_decision_does_not_match_note_boundary"
    if boundary:
        return "complete", "prior_explicit_boundary_decision_not_reaudited"
    return "uncertain", "metadata_only_subsection_completeness_not_established"


def build(root=ROOT, output=None, require_local=False):
    root = Path(root)
    output = Path(output or root / "datasets")
    output.mkdir(parents=True, exist_ok=True)
    sources = {s["id"]: s for s in read(root / "config/sources.json")["sources"]}
    config = read(root / "config/sprint11_verified_sections.json")
    sections = config["sections"]
    if duplicate_sections(sections):
        raise ValueError("Duplicate reviewed section keys")
    for r in sections:
        s = sources[r["source_id"]]
        if (r["source_sha256"] != s["sha256"] or
                not 1 <= r["start_pdf_page"] <= r["end_pdf_page"] <= s["pages"]):
            raise ValueError("Invalid verified boundary or source version")
    inputs = read(root / "datasets/sprint11_source_extracts.json")
    ids = [r["record_id"] for r in [*inputs["table_rows"], *inputs["prose_records"], *inputs["snow_ranges"]]]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate transcription identifiers")
    for r in inputs["prose_records"]:
        if not r["unit_original"] or not contains_numeric_value(r["exact_source_quote"], r["value_original"]):
            raise ValueError("Prose quotation lacks the numeric token or its unit is missing")
    for r in inputs["snow_ranges"]:
        values = [Decimal(r[k].replace(",", ".")) for k in ("min_original", "mean_original", "max_original")]
        if not values[0] <= values[1] <= values[2]:
            raise ValueError("Inconsistent snow range; document source conflict before integration")
    for r in [*inputs["table_rows"], *inputs["prose_records"], *inputs["snow_ranges"]]:
        source = sources[r["source_id"]]
        if r["source_sha256"] != source["sha256"] or not 1 <= r["physical_page"] <= source["pages"]:
            raise ValueError("Invalid source revision or physical page")
        if require_local:
            page = read(root / "data/processed" / source["sha256"] / "pages" / f'{r["physical_page"]:04}.json')
            if not r["exact_source_quote"].strip() or r["exact_source_quote"] not in page["text"]:
                raise ValueError("Transcription quotation absent from native page")
            if r.get("continuation_page"):
                continuation = read(root / "data/processed" / source["sha256"] / "pages" / f'{r["continuation_page"]:04}.json')
                if r["continuation_quote"] not in continuation["text"]:
                    raise ValueError("Continuation quotation absent from native page")
            if "mean_original" in r:
                full_text = page["text"]
                if r.get("continuation_page"):
                    full_text += "\n" + continuation["text"]
                if not all(contains_numeric_value(full_text, r[k])
                           for k in ("mean_original", "min_original", "max_original")):
                    raise ValueError("Snow range value absent from its original pages")
    if require_local:
        import fitz
        for s in sources.values():
            raw = root / "data/raw" / (s["sha256"] + ".pdf")
            if hashlib.sha256(raw.read_bytes()).hexdigest() != s["sha256"]:
                raise ValueError("Raw PDF checksum mismatch")
            with fitz.open(raw) as pdf:
                if len(pdf) != s["pages"] or raw.stat().st_size != s["bytes"]:
                    raise ValueError("Raw PDF size/page mismatch")
    write_rows(output, "sprint11_verified_contents.csv", sections)
    # Only the first contents page was located across all sources. Further TOC pages
    # and individual end boundaries remain a queue; no automatic verification claim.
    locators = []
    for s in sorted(sources.values(), key=lambda s: s["report_year"]):
        year = s["report_year"]
        locators.append(dict(source_id=s["id"], source_sha256=s["sha256"], year=year,
                             contents_first_pdf_page=config["toc_locations"][str(year)][0],
                             verification_status="first_contents_page_located_native_text",
                             full_contents_verified="false",
                             remaining="Сверить остальные пункты оглавления и границы; проверенные подразделы в sprint11_verified_contents.csv."))
    write_rows(output, "sprint11_contents_audit_queue.csv", locators)
    write_rows(output, "sprint11_table_transcription.csv", inputs["table_rows"])
    write_rows(output, "sprint11_radiation_prose.csv", inputs["prose_records"])
    write_rows(output, "sprint11_snow_chemistry_ranges.csv", inputs["snow_ranges"])
    initial = set(read(root / "config/sprint11_preservation.json")["initial_note_paths"])
    notes = read(root / "datasets/knowledge_notes.json")["notes"]
    audits = []
    for n in notes:
        status, level = note_status(n, sections)
        audits.append(dict(note_path=n["path"], source_id=n["source_id"], source_sha256=n["source_sha256"],
                          year=n["report_year"], physical_pages=";".join(map(str, n["pages"])),
                          existing_before_sprint11=str(n["path"] in initial).lower(),
                          subsection_completeness=status, review_level=level,
                          document_scope=n["coverage"], note_sha256=n["sha256"],
                          limitation="Полный конспект выбранного подраздела не означает полного охвата документа. Metadata-only не равняется повторному чтению."))
    write_rows(output, "sprint11_note_scope_audit.csv", audits)
    matrix = []
    with (root / "datasets/coverage_matrix.csv").open(encoding="utf-8") as stream:
        for r in csv.DictReader(stream):
            exact = [n for n in notes if (b := n.get("reviewed_section"))
                     and n["source_id"] == r["source_id"] and b["number"] == r["section"]
                     and b["start_page"] == int(r["start_page"])]
            status = ("not_applicable" if r["coverage"] == "outside_baikal_scope" else
                      "complete" if exact else "partial" if r["notes"] else "indexed_only")
            parent = (r["section"].split("/", 1)[0] if "/" in r["section"] else
                      r["section"].rsplit(".", 1)[0] if "." in r["section"] else "")
            matrix.append(dict(**r, parent_section=parent, coverage_status=status,
                               scientific_reading_basis="explicit_reviewed_section" if exact else "not_established_for_whole_range",
                               technical_extraction_is_reading="false"))
    write_rows(output, "sprint11_coverage_matrix.csv", matrix)
    with (root / "datasets/sprint10_coverage_matrix.csv").open(encoding="utf-8") as stream:
        prior = [r for r in csv.DictReader(stream) if r["row_kind"] == "section"]
    decisions = []
    for r in matrix:
        old = next((o for o in prior if o["source_id"] == r["source_id"]
                    and o["start_page"] == r["start_page"]
                    and (o["heading"] == r["heading"] or
                         re.match(r"^" + re.escape(r["section"]) + r"(?:\.|\s|:)", o["heading"]))), None)
        if old and old["status"] == r["coverage_status"]:
            continue
        checked = next((s for s in sections if section_key(s) ==
                        (r["source_id"], r["section"], int(r["start_page"]))), None)
        reason = checked["evidence"] if checked else (
            "Явные границы registered reviewed_section добавлены последующим исследованием; см. конспект и журнал текущего спринта."
            if r["coverage_status"] == "complete" else
            "Заголовок вне заданного Байкальского подраздела на общей странице; "
            "текст до него не подтверждает чтение следующего раздела."
            if r["coverage_status"] == "not_applicable" else
            "Убрано приписывание соседнего/родительского раздела по пересечению страницы; "
            "полное чтение этого диапазона не установлено.")
        decisions.append(dict(source_id=r["source_id"], section_id=r["section"],
                              start_pdf_page=r["start_page"], end_pdf_page=r["candidate_end_page"],
                              old_status=old["status"] if old else "not_registered", new_status=r["coverage_status"],
                              note_path=checked["note_path"] if checked else r["notes"], reason=reason,
                              action="explicit_source_boundary" if checked else
                              "later_explicit_boundary" if r["coverage_status"] == "complete" else "remove_overlap_inference"))
    write_rows(output, "sprint11_coverage_decisions.csv", decisions)
    calculations = []
    for r in inputs["table_rows"]:
        if not r["first_value_original"] or not r["second_value_original"]:
            continue
        a = Decimal(r["first_value_original"].replace(",", "."))
        b = Decimal(r["second_value_original"].replace(",", "."))
        if not a:
            continue
        result = (b - a) / a * 100
        snow = r["table_or_figure"] == "1.2.7.1"
        calculations.append(dict(record_id=r["record_id"], source_id=r["source_id"], physical_page=r["physical_page"],
                                 indicator=r["indicator"], territory=r["territory"],
                                 first_value=r["first_value_original"], second_value=r["second_value_original"],
                                 unit=r["unit_original"], first_year=r["first_observation_year"], second_year=r["second_observation_year"],
                                 formula="100*(second-first)/first", percent_change=str(result),
                                 published_change_percent=r["published_change_percent"],
                                 comparability_status="partially comparable" if snow else "insufficient evidence",
                                 limitation="Сравнение опубликованных округлённых агрегатов; не тест тренда. " +
                                 ("Не раскрыты число, состав проб и индивидуальные периоды накопления снега." if snow else
                                  "Неразрешённые расхождения текста/таблицы/ретроспектив; арифметика не исправляет оригинал.")))
    write_rows(output, "sprint11_recalculations.csv", calculations)
    # The 2023 column was republished in 2024. Check the duplicate publication,
    # then reuse the existing 2022 transcription with explicit cell lineage.
    with (root / "datasets/precipitation_snow2023_table_1_2_7_1.csv").open(encoding="utf-8") as stream:
        old = {(r["pollutant_as_stated"], r["territory_as_stated"]): r for r in csv.DictReader(stream)}
    checks, series = [], []
    for r in inputs["table_rows"]:
        if r["table_or_figure"] != "1.2.7.1":
            continue
        o = old[(r["indicator"], r["territory"])]
        if o["unit_as_printed"].replace("*", "·") != r["unit_original"]:
            raise ValueError("Incompatible snow deposition units")
        same = Decimal(o["value_2023"].replace(",", ".")) == Decimal(r["first_value_original"].replace(",", "."))
        checks.append(dict(record_id=r["record_id"], indicator=r["indicator"], territory=r["territory"],
                           old_source_id=o["source_id"], old_physical_page=o["pdf_page"],
                           new_source_id=r["source_id"], new_physical_page=r["physical_page"],
                           old_2023_value=o["value_2023"], republished_2023_value=r["first_value_original"],
                           equal_published_value=str(same).lower(),
                           comparability_status="directly comparable",
                           limitation="Проверка повторной публикации одного значения 2023, не независимое измерение и не подтверждение методики."))
        if not same:
            raise ValueError("Conflicting republished 2023 snow value; retain both before merging")
        for year, value, sid, sha, page, filename, cell in [
            (2022, o["value_2022"], o["source_id"], o["source_sha256"], o["pdf_page"],
             "precipitation_snow2023_table_1_2_7_1.csv", f'row_index={o["row_index"]};part_index={o["part_index"]};value_2022'),
            (2023, o["value_2023"], o["source_id"], o["source_sha256"], o["pdf_page"],
             "precipitation_snow2023_table_1_2_7_1.csv", f'row_index={o["row_index"]};part_index={o["part_index"]};value_2023'),
            (2024, r["second_value_original"], r["source_id"], r["source_sha256"], r["physical_page"],
             "sprint11_table_transcription.csv", r["record_id"] + ";second_value_original")]:
            series.append(dict(record_id=f'{r["record_id"]}-{year}', indicator=r["indicator"], territory=r["territory"],
                               observation_year=year, source_id=sid, source_sha256=sha, physical_page=page,
                               value_original=value, unit=r["unit_original"], source_dataset=filename, source_cell=cell,
                               comparability_status="partially comparable",
                               limitation="Зимние съёмки, опубликованные средние. Неизвестны состав, число проб и индивидуальные периоды накопления; 2023 учитывается однократно."))
    write_rows(output, "sprint11_snow_republication_check.csv", checks)
    write_rows(output, "sprint11_snow_series.csv", series)
    comparisons = []
    def compare(key, left, right, indicator, territory, period, unit, status, reason):
        comparisons.append(dict(comparison_id=key, left_record=left, right_record=right,
                                indicator=indicator, territory=territory, period=period, unit=unit,
                                comparability_status=status, reason=reason,
                                limitation="Оценка относится к заявленному сравнению и не переносится на другие станции, периоды или величины."))
    for r in inputs["table_rows"]:
        if r["table_or_figure"] == "1.2.7.1":
            compare(r["record_id"]+"-temporal", r["record_id"]+":first_value_original",
                    r["record_id"]+":second_value_original", r["indicator"], r["territory"], "2023/2024",
                    r["unit_original"], "partially comparable",
                    "Одна таблица и одинаковая величина/территория; число проб, их состав и индивидуальный водный запас/период накопления неизвестны.")
    for r in checks:
        unit = next(x["unit_original"] for x in inputs["table_rows"] if x["record_id"] == r["record_id"])
        compare(r["record_id"]+"-republication", "precipitation_snow2023_table_1_2_7_1.csv:"+r["indicator"]+":"+r["territory"]+":value_2023",
                r["record_id"]+":first_value_original", r["indicator"], r["territory"], "2023/2023", unit,
                "directly comparable", "Проверка одинакового опубликованного значения, не двух независимых проб; оба значения численно совпали.")
    for area, indicator, identifier, values, unit in [
        ("Улан-Удэ", "МАЭД", "radiation2023-042", ["0,15", "0,10", "0,10"], "мкЗв/ч"),
        ("Хилок", "Бета-активность выпадений", "radiation2023-057", ["0,8", "1,2", "1,2"], "Бк/м²·сутки")]:
        endpoints = [next(r["record_id"] for r in inputs["prose_records"]
                          if r["observation_year"] == year and r["territory"] == area and r["indicator"] == indicator)
                     for year in (2022, 2024)]
        for year, left, right, a, b in [(2022, endpoints[0], identifier, values[0], values[1]),
                                       (2023, identifier, endpoints[1], values[1], values[2])]:
            compare(f"radiation-{area}-{year}", left, right, indicator, area, f"{year}/{year+1}", unit,
                    "partially comparable", f"Опубликованные средние {a}→{b}; совпадающие именованные сети. Нет первичных протоколов, приборов и правил усреднения; тренд не тестируется.")
    compare("dose-2015-2016", "radiation-2015:PDF167–169", "radiation-2016:PDF165–167",
            "Экспозиционная/амбиентная доза", "Регионы БПТ", "2015/2016", "мкР/ч и мкЗв/ч", "not comparable",
            "Разные физические определения/единицы и неоднозначная терминология; точный коэффициент без метрологической документации не задан.")
    compare("snow-concentration-versus-flux", "2024:PDF151:31,7", "2024:PDF151:10,69",
            "Концентрация взвеси / плотность выпадений", "Култук–Слюдянка", "2024", "мг/дм³ и кг/км²·сутки", "not comparable",
            "Разные величины; для связи нужны водный запас снега, площадь и продолжительность накопления. Противоположные направления не доказывают ошибку.")
    compare("sarma-june-versus-may", "2024:PDF159:20 июня", "2024:PDF159:Нкр.ВЗ май",
            "МАЭД / критический уровень", "Сарма", "июнь/май 2024", "мкЗв/ч", "insufficient evidence",
            "Максимум 20 июня сопоставлен автором с критерием, подписанным маем; июньский критерий и первичный журнал отсутствуют.")
    write_rows(output, "sprint11_comparability.csv", comparisons)
    return dict(notes=len(notes), new_notes=len(notes)-len(initial), verified_sections=len(sections),
                complete_ranges=sum(r["coverage_status"] == "complete" for r in matrix),
                table_rows=len(inputs["table_rows"]), prose_records=len(inputs["prose_records"]), calculations=len(calculations),
                snow_republication_checks=len(checks), derived_snow_series_records=len(series))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-local", action="store_true")
    args = parser.parse_args()
    print(json.dumps(build(require_local=args.require_local), ensure_ascii=False))
