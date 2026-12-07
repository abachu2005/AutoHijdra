"""Assemble release accounting only from successful observed real-data reports."""
from __future__ import annotations

import argparse
import hashlib
from importlib import util
import json
from pathlib import Path

from research.tools.build_technical_evidence import RELEASE, check_closure_member, json_bytes

_gate_spec = util.spec_from_file_location(
    "real_data_release_gate",
    Path(__file__).resolve().parents[2] / "packaging/check_real_data_verification.py",
)
_gate = util.module_from_spec(_gate_spec)
_gate_spec.loader.exec_module(_gate)


def assemble(reports: Path, *, run_url: str | None = None,
             source_commit: str | None = None) -> dict:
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
                "reference_report": detail,
            }
        else:
            comparison = json.loads((folder / "comparison.json").read_text())
            if comparison.get("status") != "within_prespecified_tolerances":
                raise ValueError(f"{name}: differences remain unreviewed")
            if comparison.get("denominator") != denominator:
                raise ValueError(f"{name}: denominator mismatch")
            rows = comparison.get("case_transitions", [])
            if (len(rows) != denominator
                    or spec.get("scoring_tolerance") != 0
                    or spec.get("scoring_comparison") !=
                    "exact_estimated_grades_totals_and_strict_proposals"
                    or len({r["case_id"] for r in rows}) != denominator
                    or any(r.get("accounting_changed") is not False
                           or r.get("scoring_changed") is not False
                           or r.get("scoring_differences") != []
                           or r.get("outside_dice_tolerance") is not False for r in rows)
                    or payload.get("resume_verified") is not True):
                raise ValueError(f"{name}: case accounting or resume verification incomplete")
            review = payload.get("review_workflow", {})
            if (review.get("status") != "passed"
                    or not all(review.get(key) is True for key in (
                        "historical_revision_preserved", "correction_invalidated_review",
                        "export_verified", "reopen_verified"))):
                raise ValueError(f"{name}: review/export verification incomplete")
            cohorts[name] = {
                "denominator": denominator,
                "evidence_role": "model inference and downstream workflow",
                "verification_status": "passed",
                "comparison": comparison,
                "review_workflow": payload.get("review_workflow"),
            }
        cohorts[name]["verification_specification"] = spec
        cohorts[name]["verification_report"] = payload
        cohorts[name]["runtime"] = payload["runtime"]
        cohorts[name]["acquisition"] = payload.get("acquisition")
        cohorts[name]["assets"] = payload.get("assets")
        hashes[name] = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.glob("*.json"))
        }
    if (run_url is None) != (source_commit is None):
        raise ValueError("run URL and full source commit must be supplied together")
    result = {
        "schema_version": 1, "release": RELEASE, "historical": False,
        "status": "verified", "attempted": 260, "completed": 260,
        "failed": 0, "denominator": 260,
        "accounting_role": "cases whose verification accounting was checked, not number of successful predictions",
        "independent_validation": False, "clinical_validation": False,
        "cohort_metrics_not_pooled": True,
        "cohorts": cohorts, "verification_report_sha256": hashes,
    }
    # Older callers used this helper for accounting-only synthetic fixtures.
    # Preserve that use without manufacturing source or run attestation:
    # this status can never pass the release gate, and the CLI requires origin.
    if run_url is None and all("source_files" not in cohort["verification_specification"]
                               for cohort in cohorts.values()):
        result["status"] = "accounting_only"
        return result
    processing = [_gate.processing_digests(cohort["verification_specification"])
                  for cohort in cohorts.values()]
    if any(value != processing[0] for value in processing[1:]):
        raise ValueError("cohort processing specifications disagree")
    result.update({
        "processing_source_sha256": processing[0],
        "verification_source_roles": {
            name: {path: _gate.source_role(path) for path in
                   cohort["verification_specification"]["source_files"]}
            for name, cohort in cohorts.items()
        },
        "source_equivalence_contract": "processing-source equivalence, not same commit",
    })
    if run_url is not None:
        result["real_public_data_provenance"] = _gate.provenance(run_url, source_commit)
    check_closure_member(
        "research/reproducibility/closure-v021/public_evaluation_release_record.json",
        json_bytes(result),
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--run-url", required=True,
                        help="actual successful GitHub public-data verification run URL")
    parser.add_argument("--source-commit", required=True,
                        help="full head SHA observed for that run, not the release commit")
    args = parser.parse_args()
    payload = assemble(args.reports, run_url=args.run_url, source_commit=args.source_commit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print("Assembled patch verification from three successful, distinct cohort reports.")


if __name__ == "__main__":
    main()
