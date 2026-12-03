"""Package terminal public-cohort results with distinct claim boundaries."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile

from research.tools.build_technical_evidence import redact_public


def digest(data):
    return hashlib.sha256(data).hexdigest()


def summarize(archive: Path, rio: Path):
    with zipfile.ZipFile(archive) as source:
        members = set(source.namelist())
        cohorts = {}
        provenance = {}
        for name, directory in (
            ("bhsd", "bhsd-evaluation-corrected"),
            ("seg_cq500", "seg-cq500-evaluation-corrected"),
        ):
            summary_name, records_name = f"{directory}/summary.json", f"{directory}/records.json"
            if summary_name not in members or records_name not in members:
                raise ValueError(f"{name}: terminal summary is unavailable; do not publish partial cohort")
            summary_bytes, record_bytes = source.read(summary_name), source.read(records_name)
            summary, records = json.loads(summary_bytes), json.loads(record_bytes)
            if summary["records_sha256"] != digest(record_bytes):
                raise ValueError("cohort record hash mismatch")
            denominator = 109 if name == "bhsd" else 51
            if len(records) != denominator or summary["attempted"] != denominator:
                raise ValueError("terminal denominator mismatch")
            cohorts[name] = {
                "historical": False, "summary": redact_public(summary),
                "records": redact_public(records),
                "evaluation_scope": (
                    "SAH/IVH segmentation transfer on every SAH-positive scan among 192 BHSD volumes"
                    if name == "bhsd" else
                    "Hemorrhage-union transfer overlap: no explicit EDH class; not complete all-ICH accuracy"
                ),
                "clinical_validation": False, "training_overlap": "unknown",
            }
            provenance[name] = {"records_sha256": digest(record_bytes),
                                "summary_sha256": digest(summary_bytes),
                                "run_spec_sha256": summary["run_spec_sha256"]}
            if summary["completed"] + summary["failed"] != denominator:
                raise ValueError("terminal outcome counts do not cover the cohort")
        initial_name = "bhsd-evaluation/records.json"
        initial = json.loads(source.read(initial_name)) if initial_name in members else []
        interrupted = {
            "status": "stopped_contract_error_not_final_cohort",
            "records_preserved": len(initial), "historical": False,
            "reason": "Initial prediction allowed_labels omitted non-target output classes 3–6.",
            "records_sha256": digest(source.read(initial_name)) if initial else None,
            "records": redact_public(initial),
        }
        selection = json.loads(source.read("bhsd-eligibility.json"))
    rio_bytes = rio.read_bytes()
    rio_result = json.loads(rio_bytes)
    if rio_result["status"] != "verified":
        raise ValueError("Río integrity audit must be verified")
    # These 260 case executions include 100 *audited historical* segmentation
    # cases; do not describe them as 260 newly inferred CTs or pool Dice targets.
    return {
        "release": "v0.1.1", "status": "completed", "historical": False,
        "operation": "current cross-cohort evidence packaging; Río results are historical",
        "attempted": 260,
        "completed": 100 + sum(c["summary"]["completed"] for c in cohorts.values()),
        "failed": sum(c["summary"]["failed"] for c in cohorts.values()),
        "independent_validation": False, "clinical_validation": False,
        "cohort_summaries_not_pooled": True,
        "rio_hortega": rio_result, "cohorts": cohorts,
        "bhsd_selection": {"screened": selection["screened"], "selected": selection["selected"],
                           "excluded_no_SAH": sum(not r["eligible"] for r in selection["records"]),
                           "criterion": "every annotated SAH-positive scan; fixed before inference"},
        "initial_contract_failure": interrupted,
        "instance": {"status": "blocked_access_and_use_terms", "attempted": 0,
                     "metrics_available": False, "protocol": "research/protocols/instance_access_status.md"},
        "hemorica": {"status": "excluded_withdrawn", "attempted": 0},
        "provenance": {**provenance, "rio_audit_sha256": digest(rio_bytes),
                       "retrieved_archive_sha256": digest(archive.read_bytes())},
        "claim_boundaries": [
            "Do not pool Dice across distinct SAH/IVH and incomplete-task all-ICH targets.",
            "Río integrity confirmation is not newly executed CT inference.",
            "Missing geometry or anatomy remains failure/unavailable, never zero-imputed.",
            "Complete numerical estimates are not Hijdra grading accuracy.",
            "No expert regional grades, reader time savings, or outcome validation are available.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--rio-audit", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = summarize(args.archive, args.rio_audit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({key: result[key] for key in ("attempted", "completed", "failed")}))
