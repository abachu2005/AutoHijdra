"""Assemble release accounting only from successful observed real-data reports."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from research.tools.build_technical_evidence import RELEASE


def assemble(reports: Path) -> dict:
    cohorts = {}
    hashes = {}
    for name, denominator in (("bhsd", 109), ("seg-cq500", 51), ("rio-reference", 100)):
        folder = reports / f"public-real-data-{name}"
        record = folder / "verification.json"
        raw = record.read_bytes()
        payload = json.loads(raw)
        if payload.get("cohort") != name or payload.get("status") != "passed":
            raise ValueError(f"{name}: successful real-data verification required")
        if payload.get("clinical_validation") is not False:
            raise ValueError(f"{name}: clinical claim is not permitted")
        if name == "rio-reference":
            # Reference-mask workflow evidence is not model-inference evidence.
            detail = json.loads((folder / "rio-reference.json").read_text())
            if detail.get("denominator") != denominator:
                raise ValueError("Rio reference denominator mismatch")
            cohorts[name] = {
                "denominator": denominator,
                "evidence_role": "reference-mask workflow, not model inference",
                "verification_status": "passed",
            }
        else:
            comparison = json.loads((folder / "comparison.json").read_text())
            if comparison.get("status") != "within_prespecified_tolerances":
                raise ValueError(f"{name}: differences remain unreviewed")
            if comparison.get("denominator") != denominator:
                raise ValueError(f"{name}: denominator mismatch")
            cohorts[name] = {
                "denominator": denominator,
                "evidence_role": "model inference and downstream workflow",
                "verification_status": "passed",
                "comparison": comparison,
            }
        hashes[name] = hashlib.sha256(raw).hexdigest()
    return {
        "schema_version": 1, "release": RELEASE, "historical": False,
        "status": "verified", "attempted": 260, "completed": 260,
        "failed": 0, "denominator": 260,
        "accounting_role": "cases whose verification accounting was checked, not number of successful predictions",
        "independent_validation": False, "clinical_validation": False,
        "cohort_metrics_not_pooled": True,
        "cohorts": cohorts, "verification_report_sha256": hashes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = assemble(args.reports)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print("Assembled patch verification from three successful, distinct cohort reports.")


if __name__ == "__main__":
    main()
