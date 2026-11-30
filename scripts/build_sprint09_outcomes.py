"""Build object evidence, comparisons and a regional discharge figure."""
import argparse
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
GROUPS = {"timeline": "object_timeline", "outcomes": "environmental_outcomes",
          "comparability": "comparability", "questions": "open_questions"}
STATUSES = {"directly comparable", "partially comparable", "not comparable", "insufficient evidence"}


def normalized(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", value).split())


def save(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def build(root, output, require_local=False, figures=None):
    source_path = root / "config/sources.json"
    sources = {s["report_year"]: s for s in json.loads(source_path.read_text())["sources"]}
    raw = json.loads((root / "datasets/sprint09_source_rows.json").read_text())
    output.mkdir(parents=True, exist_ok=True)
    page_refs = {}
    pdf_text = {}
    for group in GROUPS:
        for r in raw[group]:
            page_refs.setdefault(r["document_year"], set()).add(r["page"])
    if require_local:
        import pymupdf

        for y, pages in page_refs.items():
            source = sources[y]
            pdf_path = root / "data/raw" / (source["sha256"] + ".pdf")
            with pdf_path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != source["sha256"]:
                    raise ValueError(f"Hash mismatch: {y}")
            with pymupdf.open(pdf_path) as document:
                for p in pages:
                    pdf_text[y, p] = normalized(document[p - 1].get_text())
    outputs = {}
    for group in GROUPS:
        rows = []
        seen = set()
        for r in raw[group]:
            y, p = r["document_year"], r["page"]
            s = sources[y]
            quote = r["evidence_quote"]
            if not 1 <= p <= s["pages"] or not quote:
                raise ValueError(f"Bad evidence: {r}")
            if require_local and normalized(quote) not in pdf_text[y, p]:
                raise ValueError(f"Quote not found in {y} PDF{p}: {quote}")
            if group == "comparability" and r["status"] not in STATUSES:
                raise ValueError(f"Unknown comparison status: {r}")
            key_fields = {
                "timeline": ("object_id", "period", "stage", "description"),
                "outcomes": ("object_id", "period", "site", "indicator", "result_type"),
                "comparability": ("object_id", "comparison"),
                "questions": ("object_id", "question"),
            }[group]
            identity = json.dumps([s["id"], p, *(r[k] for k in key_fields)], ensure_ascii=False)
            id_ = hashlib.sha256(identity.encode()).hexdigest()[:20]
            if id_ in seen:
                raise ValueError(f"Duplicate record: {r}")
            seen.add(id_)
            rows.append(dict(record_id=id_, source_id=s["id"], source_sha256=s["sha256"],
                             source_status=s["authenticity"], **r))
        outputs[group] = rows
        save(output / f"sprint09_{GROUPS[group]}.csv", rows)

    pairs = {}
    for r in outputs["outcomes"]:
        if r["result_type"] in {"sector_mass", "sector_water_use"}:
            pairs.setdefault((r["object_id"], r["indicator"]), {})[r["period"]] = r
    changes = []
    for (obj, indicator), records in pairs.items():
        a, b = records["2023"], records["2024"]
        if a["unit"] != b["unit"] or a["site"] != b["site"] or a["page"] != b["page"]:
            raise ValueError("Different scopes in paired table rows")
        before, after = Decimal(a["value"]), Decimal(b["value"])
        delta = after - before
        changes.append(dict(object_id=obj, indicator=indicator, before_2023=str(before),
                            after_2024=str(after), unit=a["unit"], difference=str(delta),
                            percent_change=str((100 * delta / before).quantize(Decimal("0.01"))),
                            before_record=a["record_id"], after_record=b["record_id"],
                            interpretation="Описательное изменение сопоставленных строк одной таблицы; причинная связь с объектом не установлена."))
    save(output / "sprint09_sector_changes.csv", changes)
    inventory = []
    for y, pages in sorted(page_refs.items()):
        s = sources[y]
        inventory.append(dict(source_id=s["id"], title=s["name"], organization=s.get("agency", ""),
                              url=s["url"], document_year=y, accessed="2026-11-30",
                              source_type=s.get("document_type", ""), status=s["authenticity"],
                              physical_pages="; ".join(map(str, sorted(pages))),
                              sha256=s["sha256"], evidence="Физические страницы записей с результатами."))
    for url, organization, target, status in raw["external_search"]:
        inventory.append(dict(source_id="", title="Название документа не установлено",
                              organization=organization, url=url, document_year="",
                              accessed="2026-11-30", source_type="поиск ведомственного документа",
                              status=status, physical_pages="", sha256="", evidence=target))
    save(output / "sprint09_source_inventory.csv", inventory)
    if figures is not None:
        render(changes, figures)
    return {**{name: len(rows) for name, rows in outputs.items()},
            "changes": len(changes), "inventory": len(inventory)}


def render(changes, folder):
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    selected = [r for r in changes if r["object_id"] == "irkutsk-housing-sector" and r["unit"] == "т/год"]
    values = [float(r["percent_change"]) for r in selected]
    ax.barh([r["indicator"] for r in selected], values,
            color=["#305e75" if v < 0 else "#9c4d2c" for v in values])
    ax.axvline(0, color="#343434", linewidth=0.8)
    ax.set_xlim(-65, 415)
    for i, v in enumerate(values):
        ax.text(v + (6 if v >= 0 else -6), i, f"{v:+.1f}%".replace(".", ","),
                ha="left" if v >= 0 else "right", va="center", fontsize=9)
    ax.set_title("Иркутская область, ЖКХ в границах БПТ: изменение годовой массы сброса")
    ax.set_xlabel("2024 к 2023, % от значения 2023 г. Госдоклад 2024, PDF173, табл. 1.3.2.8.\n"
                  "Отраслевой охват. Вклад правобережных КОС в таблице не выделен.")
    ax.invert_yaxis()
    ax.set_axisbelow(True)
    ax.grid(axis="x", alpha=0.2)
    folder.mkdir(parents=True, exist_ok=True)
    fig.savefig(folder / "irkutsk-sector-discharge.png", dpi=140)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "datasets")
    parser.add_argument("--figures", type=Path)
    parser.add_argument("--require-local", action="store_true")
    args = parser.parse_args()
    print(json.dumps(build(ROOT, args.out, args.require_local, args.figures), ensure_ascii=False))
