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
        spec_path = folder / "verification-spec.json"
        spec_raw = spec_path.read_bytes()
        spec = json.loads(spec_raw)
        if (payload.get("verification_spec_sha256") != hashlib.sha256(spec_raw).hexdigest()
                or spec.get("cohort") != name or spec.get("denominator") != denominator
                or spec.get("clinical_validation") is not False):
            raise ValueError(f"{name}: verification specification identity mismatch")
        if name == "rio-reference":
            # Reference-mask workflow evidence is not model-inference evidence.
            detail = json.loads((folder / "rio-reference.json").read_text())
            if (detail.get("denominator") != denominator
                    or detail.get("status") != "passed"
                    or detail.get("model_inference") is not False
                    or detail.get("historical_swin_reproduction") is not False
                    or len(detail.get("records", [])) != denominator
                    or len({r["case_id"] for r in detail["records"]}) != denominator
                    or any(r.get("status") != "completed" or not r.get("conserved")
                           for r in detail["records"])):
                raise ValueError("Rio reference accounting or evidence role mismatch")
            review = detail.get("review_workflow", {})
            if (review.get("status") != "passed"
                    or not all(review.get(k) is True for k in (
                        "historical_revision_preserved", "correction_invalidated_review",
                        "export_verified", "reopen_verified"))):
                raise ValueError("Rio reference review/export verification incomplete")
            cohorts[name] = {
                "denominator": denominator,
                "evidence_role": "reference-mask workflow, not model inference",
                "verification_status": "passed",
                "status_counts": detail["status_counts"],
                "review_workflow": review,
            }
        else:
            comparison = json.loads((folder / "comparison.json").read_text())
            if comparison.get("status") != "within_prespecified_tolerances":
                raise ValueError(f"{name}: differences remain unreviewed")
            if comparison.get("denominator") != denominator:
                raise ValueError(f"{name}: denominator mismatch")
            rows = comparison.get("case_transitions", [])
            if (len(rows) != denominator
                    or len({r["case_id"] for r in rows}) != denominator
                    or any(r.get("accounting_changed") is not False
                           or r.get("outside_dice_tolerance") is not False for r in rows)
                    or payload.get("resume_verified") is not True):
                raise ValueError(f"{name}: case accounting or resume verification incomplete")
            cohorts[name] = {
                "denominator": denominator,
                "evidence_role": "model inference and downstream workflow",
                "verification_status": "passed",
                "comparison": comparison,
                "review_workflow": payload.get("review_workflow"),
            }
        cohorts[name]["verification_specification"] = spec
        cohorts[name]["runtime"] = payload["runtime"]
        cohorts[name]["acquisition"] = payload.get("acquisition")
        cohorts[name]["assets"] = payload.get("assets")
        hashes[name] = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.glob("*.json"))
        }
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
