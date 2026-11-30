"""Build Sprint 8 source datasets, descriptive rates and the funding figure."""
import argparse
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
FEDERAL = "Федеральный экологический надзор, сводка"
OUTPUTS = {
    "checks": "environmental_supervision_2015_2025.csv",
    "violations": "environmental_violations_2015_2025.csv",
    "enforcement": "environmental_enforcement_2015_2025.csv",
    "measures": "environmental_measures_2015_2025.csv",
    "funding": "environmental_program_funding_2015_2025.csv",
    "comparisons": "environmental_governance_comparability.csv",
    "rates": "environmental_governance_reported_rates.csv",
}
VIOLATIONS = {"Проверки с правонарушениями", "Выявленные правонарушения"}
ENFORCEMENT = {
    "Выданные предписания", "Административные наказания", "Приостановления деятельности",
    "Наложенные штрафы", "Уплаченные штрафы", "Предъявленные иски о возмещении ущерба",
    "Возмещённый ущерб", "Проверки с передачей материалов для возбуждения уголовного дела",
    "Проверки с применением уголовного наказания", "Рассмотренные административные дела",
    "Предупреждения", "Расчёт вреда прокуратуре",
}


def number(value):
    return Decimal(re.sub(r"\s+", "", value).rstrip("*").replace(",", "."))


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).split())


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_csv(path, records):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def source_records(root, require_local):
    sources = {s["report_year"]: s for s in read_json(root / "config/sources.json")["sources"]}
    raw = read_json(root / "datasets/environmental_governance_source_rows.json")
    all_ids = set()
    result = {name: [] for name in OUTPUTS}
    if require_local:
        import pymupdf

        pages = {}
        by_year = {}
        for name in ("supervision", "measures", "funding"):
            for r in raw[name]:
                by_year.setdefault(r["document_year"], set()).add(r["evidence_page"])
        for year, wanted in by_year.items():
            source = sources[year]
            path = root / "data/raw" / (source["sha256"] + ".pdf")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != source["sha256"]:
                    raise ValueError(f"PDF hash mismatch for {year}")
            with pymupdf.open(path) as pdf:
                for n in wanted:
                    pages[year, n] = normalized(pdf[n - 1].get_text())

    for kind in ("supervision", "measures", "funding"):
        for row in raw[kind]:
            y, n = row["document_year"], row["evidence_page"]
            source = sources[y]
            quote = row["evidence_quote"]
            if not quote or not 1 <= n <= source["pages"]:
                raise ValueError(f"Invalid provenance: {row}")
            if require_local and normalized(quote) not in pages[y, n]:
                raise ValueError(f"Quote absent in PDF{n}, {y}: {quote}")
            identity = [source["id"], n, row["reporting_year"], row["table"], row["territory"],
                        row["agency"], row["category"], row["indicator"], row["status"], row["qualifier"]]
            ident = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:24]
            if ident in all_ids:
                raise ValueError(f"Duplicate record identity: {row}")
            all_ids.add(ident)
            out = kind
            if kind == "supervision":
                indicator = row["indicator"]
                out = "violations" if indicator in VIOLATIONS else "enforcement" if indicator in ENFORCEMENT else "checks"
            result[out].append({"record_id": f"gov-{ident}", "source_id": source["id"],
                                "source_sha256": source["sha256"], "source_status": source["authenticity"], **row})
    counters = {"Проверки": "checks", "Проверки с правонарушениями": "violations",
                "Выявленные правонарушения": "violations", "Наложенные штрафы": "enforcement",
                "Уплаченные штрафы": "enforcement"}
    paired = {}
    statuses = {"directly comparable", "partially comparable", "not comparable"}
    for item in raw["comparisons"]:
        if item["status"] not in statuses or not item["reason"]:
            raise ValueError(f"Invalid comparison {item}")
        result["comparisons"].append(item)

    for metric, collection in counters.items():
        for row in result[collection]:
            if row["indicator"] == metric and row["category"] == FEDERAL and row["territory"] == "БПТ, Всего":
                paired.setdefault(row["document_year"], {})[metric] = row
    for year, metrics in sorted(paired.items()):
        for name, nom, den, scale, unit, limit in [
            ("Доля проверок с правонарушениями", "Проверки с правонарушениями", "Проверки", 100, "%",
             "Доля среди проверок в отчётной форме; риск-ориентированный отбор, не частота нарушителей всей БПТ."),
            ("Выявленные правонарушения на одну проверку", "Выявленные правонарушения", "Проверки", 1, "ед./проверка",
             "Отношение двух итогов: не восстановлено распределение событий по проверкам."),
            ("Уплаченные к наложенным штрафам календарного года", "Уплаченные штрафы", "Наложенные штрафы", 100, "%",
             "Сопоставление денежных потоков периода; платежи и назначения не связаны идентификаторами дел."),
        ]:
            a, b = metrics[nom], metrics[den]
            numerator, denominator = number(a["value"]), number(b["value"])
            if denominator <= 0 or name.startswith("Доля проверок") and numerator > denominator:
                raise ValueError(f"Invalid denominator or count in {year}")
            result["rates"].append(dict(
                year=year, territory=a["territory"], indicator=name,
                numerator=a["value"], denominator=b["value"], multiplier=scale,
                value=f"{(numerator * scale / denominator):.2f}", unit=unit,
                numerator_record_id=a["record_id"], denominator_record_id=b["record_id"],
                limitations=limit,
            ))
    return result


def render_funding(records, folder):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    years = list(range(2015, 2021))
    for label, offset, color in (("Бюджетные назначения", -0.18, "#52727c"),
                                 ("Кассовые и фактические расходы", 0.18, "#a95824")):
        values = {r["reporting_year"]: number(r["value"]) for r in records
                  if r["indicator"] == label and r["qualifier"] == "Федеральный бюджет"}
        ax.bar([y + offset for y in years if y in values],
               [float(values[y]) for y in years if y in values], width=0.34, label=label, color=color)
    ax.set(title="Федеральная целевая программа охраны Байкала, 2015–2020",
           ylabel="млн руб. (номинальные)", xticks=years)
    ax.set_xlabel("Год исполнения бюджета. Источники: PDF265 (2015), 263 (2016), 243 (2017),\n"
                  "236 (2018), 243 (2019), 256 (2020). Экологический эффект требует отдельных измерений.")
    ax.set_axisbelow(True)
    ax.grid(axis="y", alpha=0.22)
    ax.legend(loc="lower right")
    folder.mkdir(parents=True, exist_ok=True)
    fig.savefig(folder / "federal-program-funding.png", dpi=140)
    plt.close(fig)


def build(root, output, figures, require_local=False):
    records = source_records(root, require_local)
    output.mkdir(parents=True, exist_ok=True)
    for group, filename in OUTPUTS.items():
        write_csv(output / filename, records[group])
    if figures is not None:
        render_funding(records["funding"], figures)
    return {name: len(rows) for name, rows in records.items()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "datasets")
    parser.add_argument("--figures", type=Path)
    parser.add_argument("--require-local", action="store_true")
    args = parser.parse_args()
    print(json.dumps(build(ROOT, args.out, args.figures, args.require_local), ensure_ascii=False))
