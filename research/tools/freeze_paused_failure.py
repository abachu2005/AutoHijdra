"""Derive a pixel-free, path-redacted snapshot of the preserved paused run."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    original = args.input.read_bytes()
    payload = json.loads(original)
    records = payload["records"]
    if len(records) != 14:
        raise ValueError(f"Expected 14 preserved historical records, got {len(records)}")
    safe_records = []
    for record in records:
        safe_records.append({
            key: record[key] for key in (
                "case_id", "status", "failure_code", "input_sha256", "reference_sha256",
                "model_sha256", "source_sha256", "run_spec_sha256",
                "runtime_seconds", "segmentation_metrics",
            ) if key in record
        })
    frozen = {
        "schema_version": "paused-technical-failure-v1",
        "historical": True, "new_rerun": False,
        "status": "paused_not_a_success_claim",
        "historical_run": "ct-only-recovery-v3", "preserved_records": len(records),
        "origin_sha256": hashlib.sha256(original).hexdigest(),
        "records": safe_records,
        "bhsd_control": {
            "case_id": "BHSD_demo_001", "blood_dice": 0.36619,
            "precision": 0.34967, "recall": 0.38434,
            "fresh_vs_stored_blood_dice": 0.99342,
            "source": "docs/VALIDATION_REPORT.md",
            "single_control_not_cohort_evaluation": True,
        },
        "clinical_validation": False,
        "limitations": [
            "Fourteen partial-cohort records are preserved; they are not the full planned denominator.",
            "Río Hortega preprocessing is not established to match the Charite model input domain.",
            "Domain mismatch is an eligibility problem, not proof it explains every error.",
            "The single BHSD adapter control is not a success claim or independent validation.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(frozen, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"preserved_records": len(records), "status": frozen["status"]}))


if __name__ == "__main__":
    main()
