"""Verify the sprint 6 catalog, evidence references and optional external PDF."""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REVIEWED = {"tourism-irkt", "bap-ust", "pcb-fit", "hch-range", "kos-season",
            "discharge-mass", "kos-location", "fleet-rate"}


def verify(root=ROOT, require_local=False):
    directory = root / "datasets"
    data = json.loads((directory / "sprint06_case_results.json").read_text())
    old = json.loads((directory / "sprint05_conflict_verification.json").read_text())
    baseline = {r["case_id"]: r for r in old["cases"]}
    sources = data["sources"]
    with (directory / "sprint06_primary_source_inventory.csv").open(newline="", encoding="utf-8") as stream:
        catalog = {row["id"]: row for row in csv.DictReader(stream)}
    ids = [c["case_id"] for c in data["cases"]]
    if set(ids) != REVIEWED or len(ids) != len(REVIEWED):
        raise ValueError("Eight distinct open and partially resolved cases are required")
    for case in data["cases"]:
        old_case = baseline[case["case_id"]]
        if (case["previous_status"] != old_case["status"]
                or case["baseline_versions"] != old_case["original_versions"]):
            raise ValueError(f"Baseline altered for {case['case_id']}")
        for attempt in case["external_attempts"]:
            if attempt not in catalog:
                raise ValueError(f"Unknown search reference: {attempt}")
        for ref in case["evidence"]:
            if not (1 <= ref["physical_page"] <= sources[ref["source"]]["pages"] and ref["excerpt"]):
                raise ValueError(f"Invalid page evidence: {ref}")
    local = {}
    for key, src in sources.items():
        path = root / "data" / (
            "sprint06/external" if key == "R24" else "raw") / (src["sha256"]+".pdf")
        if not path.is_file():
            if require_local:
                raise FileNotFoundError(path)
            continue
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != src["sha256"]:
                raise ValueError(f"Source hash differs: {path}")
        local[key] = path
    if "R24" in local:
        import fitz

        tokens = {
            165: ("20 проб", "6,9", "5,3", "16,2"),
            168: ("142,7", "192,2", "167,5", "121,7-171,9", "111,8"),
            170: ("в августе 2024 г.", "r2=0.78"),
            171: ("в сентябре 2024 г.", "4 км на З"),
        }
        with fitz.open(local["R24"]) as pdf:
            if len(pdf) != sources["R24"]["pages"]:
                raise ValueError("External PDF page count differs")
            for page, required in tokens.items():
                normalized = " ".join(pdf[page-1].get_text(sort=True).split())
                if missing := [token for token in required if token not in normalized]:
                    raise ValueError(f"External PDF{page} missing text: {missing}")
    facts = data["new_verified_records"]
    if len({r["id"] for r in facts}) != len(facts):
        raise ValueError("Duplicate record ID")
    for record in facts:
        case = next(r for r in data["cases"] if r["case_id"] == record["case"])
        key = record["source"]
        if (record["source_sha256"] != sources[key]["sha256"]
                or not any(e["source"] == key and e["physical_page"] == record["page"] for e in case["evidence"])):
            raise ValueError(f"Invalid new record provenance: {record['id']}")
    return {"cases": dict(Counter(c["status"] for c in data["cases"])),
            "new_published_records": len(facts), "catalog_entries": len(catalog),
            "checked_local_source_files": len(local)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-local", action="store_true")
    print(json.dumps(verify(require_local=parser.parse_args().require_local), indent=2))
