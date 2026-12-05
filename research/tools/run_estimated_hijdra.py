"""Estimate grades from frozen prediction/anatomy artifacts, without outcome data."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import time

import numpy as np

from autohijdra.io import load_nifti
from autohijdra.pipeline import (
    evidence_header_policy,
    file_sha256,
    region_validity,
    verify_evidence_artifacts,
)
from autohijdra.qc import localization_qc
from autohijdra.domain import CISTERN_REGIONS, Region, VENTRICLE_REGIONS
from autohijdra.scoring.estimates import estimate_case
import autohijdra.scoring.estimates as estimator_module


def write_new(path: Path, value) -> None:
    with path.open("x") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def verify_estimated_totals(estimates: dict) -> None:
    regions = estimates["regions"]
    if set(regions) != {r.value for r in Region}:
        raise ValueError("estimator must return all 14 region slots")
    for row in regions.values():
        grade = row["grade"]
        if grade is not None and (type(grade) is not int or not 0 <= grade <= 3):
            raise ValueError("invalid estimated grade")
    expected = {}
    for name, members in (("cistern", CISTERN_REGIONS), ("ventricle", VENTRICLE_REGIONS)):
        grades = [regions[r.value]["grade"] for r in members]
        expected[name] = sum(grades) if all(g is not None for g in grades) else None
    expected["total"] = (expected["cistern"] + expected["ventricle"]
                         if all(v is not None for v in expected.values()) else None)
    if estimates["totals"] != expected:
        raise ValueError("estimated totals do not match region grades")


def run(baseline: Path, output: Path) -> dict:
    baseline, output = baseline.resolve(), output.resolve()
    records_path = baseline / "records.json"
    summary = json.loads((baseline / "summary.json").read_text())
    assert file_sha256(records_path) == summary["records_sha256"]
    records = json.loads(records_path.read_text())
    if len(records) != summary["denominator"]:
        raise ValueError("baseline denominator mismatch")
    source_files = {str(path): file_sha256(path) for path in
                    (Path(__file__).resolve(), Path(estimator_module.__file__).resolve())}
    output.mkdir(parents=True, exist_ok=False)
    write_new(output / "run_spec.json", {
        "baseline_records_sha256": file_sha256(records_path),
        "baseline_run_spec_sha256": summary["run_spec_sha256"],
        "denominator": len(records), "training_or_calibration": False,
        "clinical_validation": False, "reference_masks_used_for_estimation": False,
        "scope": "uncalibrated engineering estimates on frozen predicted masks and anatomy",
        "source_files_sha256": source_files,
    })
    results, case_rows, regional_rows = [], [], []
    for record in records:
        case_id = record["case_id"]
        started = time.perf_counter()
        result = {"case_id": case_id, "status": "failed", "clinician_confirmed": False,
                  "strict_totals": record["provisional_totals"]}
        try:
            if any(file_sha256(Path(path)) != digest for path, digest in source_files.items()):
                raise ValueError("estimator source changed during replay")
            if record["status"] != "completed":
                raise ValueError("Upstream anatomy/processing failure: " + record.get("failure_detail", "unknown"))
            for path, digest in record["artifacts"].items():
                if file_sha256(Path(path)) != digest:
                    raise ValueError("baseline artifact checksum mismatch")
            evidence = json.loads((baseline / "cases" / case_id / "prediction-evidence.json").read_text())
            verify_evidence_artifacts(evidence)
            artifacts = evidence["artifacts"]
            # Resolve header geometry as the baseline did (None for older evidence).
            policy = evidence_header_policy(evidence)
            image = load_nifti(Path(artifacts["image"]["path"]), header_policy=policy)
            mask_info = artifacts.get("segmentation", artifacts.get("mask"))
            if mask_info is None:
                raise ValueError("No prediction artifact")
            mask = load_nifti(Path(mask_info["path"]), header_policy=policy)
            anatomy = load_nifti(Path(artifacts["localization"]["path"]), header_policy=policy)
            image.validate_mask(mask)
            image.validate_mask(anatomy)
            if not np.isin(mask.data, [0, 1]).all():
                raise ValueError("Expected binary frozen model output")
            # Case-scope QC gates every region; a region missing from the
            # anatomy is unavailable by itself and leaves its totals null.
            qc = localization_qc(anatomy.data)
            region_valid, region_reasons = region_validity(
                qc, evidence.get("localization", {}).get("region_availability"))
            estimates = estimate_case(
                image, mask.data.astype(bool), anatomy.data, evidence["proposals"],
                localization_valid=qc.case_passed, region_valid=region_valid,
                region_reasons=region_reasons,
            )
            verify_estimated_totals(estimates)
            if any(file_sha256(Path(path)) != digest for path, digest in source_files.items()):
                raise ValueError("estimator source changed during replay")
            verify_evidence_artifacts(evidence)
            result.update(status="completed", estimates=estimates,
                          artifacts=artifacts,
                          strict_proposals=evidence["proposals"])
        except Exception as error:
            result.update(failure_detail=str(error))
        result["runtime_seconds"] = time.perf_counter() - started
        write_new(output / f"{case_id}.json", result)
        results.append(result)
        estimates = result.get("estimates", {})
        totals = estimates.get("totals", {"cistern": None, "ventricle": None, "total": None})
        case_rows.append({
            "case_id": case_id, "status": result["status"],
            "strict_total": record["provisional_totals"]["total"],
            "estimated_cisternal_0_30": totals["cistern"],
            "estimated_ventricular_0_12": totals["ventricle"],
            "estimated_combined_0_42": totals["total"],
            "heuristic_regions": estimates.get("estimated_region_count", 0),
            "clinician_confirmed": False,
            "failure_detail": result.get("failure_detail", ""),
        })
        for row in record["regions"]:
            name = row["region_id"]
            estimate = estimates.get("regions", {}).get(name, {})
            regional_rows.append({
                "case_id": case_id, "region_id": name,
                "strict_grade": row.get("proposed_grade"),
                "estimated_grade": estimate.get("grade"),
                "method": estimate.get("method", "unavailable"),
                "reason": estimate.get("reason", result.get("failure_detail", "")),
                "reviewed_grade": None,
            })
        print(f"{len(results)}/{len(records)} {case_id}: {result['status']} estimated_total={totals['total']}", flush=True)
    write_new(output / "records.json", results)
    for name, rows in (("case_scores.csv", case_rows), ("regional_scores.csv", regional_rows)):
        with (output / name).open("x", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    report = {
        "denominator": len(results),
        "completed": sum(r["status"] == "completed" for r in results),
        "failed": sum(r["status"] != "completed" for r in results),
        "complete_estimated_sums": sum(r["estimated_combined_0_42"] is not None for r in case_rows),
        "available_estimated_regional_grades": sum(r["estimated_grade"] is not None for r in regional_rows),
        "heuristic_regions": sum(r["heuristic_regions"] for r in case_rows),
        "threshold_sensitive_regions": sum(
            bool(row.get("features", {}).get("threshold_sensitive"))
            for result in results for row in result.get("estimates", {}).get("regions", {}).values()
        ),
        "estimator_versions": sorted({result["estimates"]["version"] for result in results
                                      if "version" in result.get("estimates", {})}),
        "estimator_config_hashes": sorted({result["estimates"]["config_hash"] for result in results
                                           if "config_hash" in result.get("estimates", {})}),
        "clinician_confirmed_cases": 0, "clinical_validation": False,
        "calibrated_against_expert_grades": False,
        "records_sha256": file_sha256(output / "records.json"),
        "limitations": [
            "Thresholds are uncalibrated engineering hypotheses.",
            "Complete estimates do not establish Hijdra accuracy or outcome prediction.",
            "A region missing from upstream anatomy stays unavailable and leaves its totals null; "
            "a failed upstream case remains a failure. Neither is filled by an estimator.",
            "Training overlap of public scans with the segmentation model is unknown.",
        ],
    }
    write_new(output / "summary.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.baseline, args.output), indent=2))
