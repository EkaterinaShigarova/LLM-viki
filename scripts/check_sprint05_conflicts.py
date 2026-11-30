"""Check that sprint 5 covers the original cases and resolves exact PDF references."""

import argparse
from collections import Counter
import csv
from decimal import Decimal
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
STATUSES = {"RESOLVED", "PARTIALLY_RESOLVED", "UNRESOLVED"}


def calculate(expression):
    match = re.fullmatch(r"(rate|share_change_final|scale|difference|sum)\((\d+(?:\.\d+)?(?:,\d+(?:\.\d+)?)+)\)",
                         expression)
    if not match:
        raise ValueError(f"Invalid arithmetic expression: {expression}")
    operation, operands = match.groups()
    numbers = [Decimal(value) for value in operands.split(",")]
    if operation == "sum":
        return sum(numbers)
    first, second = numbers
    if operation == "difference":
        return second - first
    if operation == "scale":
        return first * second
    denominator = first if operation == "rate" else second
    return (second - first) * 100 / denominator


def validate(root=ROOT, require_local=False):
    datasets = root / "datasets"
    with (datasets / "multiyear_conflicts.csv").open() as fh:
        baseline = {row["conflict_id"]: row for row in csv.DictReader(fh)}
    cases = json.loads((datasets / "sprint05_conflict_verification.json").read_text())["cases"]
    sources = {s["id"]: s for s in json.loads((root / "config/sources.json").read_text())["sources"]}
    case_ids = [case["case_id"] for case in cases]
    if len(case_ids) != len(set(case_ids)) or set(case_ids) != set(baseline):
        raise ValueError("Conflict coverage differs from the previous registry.")
    local_pages = {}
    visual_count = 0
    for case in cases:
        previous = baseline[case["case_id"]]
        if (case["status"] not in STATUSES or case["previous_status"] != previous["resolution_status"]
                or case["original_versions"] != [previous["left_value"], previous["right_value"]]
                or case["wiki_anchor"] != previous["wiki_anchor"]):
            raise ValueError(f"Invalid status or rewritten baseline in {case['case_id']}")
        original_pages = {(previous[f"{side}_source_id"], int(previous[f"{side}_page"]))
                          for side in ("left", "right")}
        if not original_pages <= {(e["source_id"], e["physical_page"]) for e in case["evidence"]}:
            raise ValueError(f"Missing evidence for a baseline page in {case['case_id']}")
        for item in case["arithmetic"]:
            expected = Decimal(item["result"])
            if calculate(item["expression"]).quantize(Decimal(1).scaleb(expected.as_tuple().exponent)) != expected:
                raise ValueError(f"Incorrect arithmetic in {case['case_id']}: {item}")
        for ev in case["evidence"]:
            src = sources[ev["source_id"]]
            page = ev["physical_page"]
            year = ev["report_year"]
            if (src["sha256"] != ev["source_sha256"] or src["report_year"] != year or not 1 <= page <= src["pages"]
                    or page not in case["pages_consulted"][str(year)] or not ev["quote"] or not ev["locus"]):
                raise ValueError(f"Invalid evidence in {case['case_id']}: {ev}")
            if ev["evidence_mode"] == "visual":
                visual_count += 1
            elif ev["evidence_mode"] != "native":
                raise ValueError(f"Unknown evidence mode: {ev['evidence_mode']}")
            path = root / "data/raw" / f"{src['sha256']}.pdf"
            if not path.is_file():
                if require_local:
                    raise FileNotFoundError(path)
                continue
            key = (path, page)
            if key not in local_pages:
                import fitz

                with fitz.open(path) as pdf:
                    local_pages[key] = pdf[page - 1].get_text(sort=True)
            if ev["evidence_mode"] == "native" and ev["quote"] not in local_pages[key]:
                raise ValueError(f"Excerpt absent from PDF{page}: {ev['quote']}")
    return {"statuses": dict(Counter(c["status"] for c in cases)),
            "local_evidence_pages": len(local_pages), "visual_transcriptions": visual_count}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-local", action="store_true")
    args = parser.parse_args()
    print(json.dumps(validate(require_local=args.require_local), indent=2))


if __name__ == "__main__":
    main()
