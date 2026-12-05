"""CPU downstream replay of frozen Swin outputs, not accuracy validation.

Run as ``python -m research.tools.run_swin_downstream --help``. The cohort JSON
contains a ``cases`` list with case_id, image, reference, input_domain,
input_domain_source, and source-linked reference_semantics (see
benchmark_contracts). Paths are absolute or relative to the cohort file.

Only prediction downstream calls localization. Reference measurements and
proposals use its persisted patient-space territory image, without registration
or reference-driven refinement. Binary Swin labels do not provide ventricular
anatomy refinement. Geometry QC does not establish anatomical validity.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import re
import time
from typing import Any

import numpy as np

import autohijdra.pipeline as pipeline
from autohijdra.anatomy import HIJDRA_LABELS
from autohijdra.domain import CISTERN_REGIONS, Region
from autohijdra.io import load_nifti
from autohijdra.measurements import measure_regions
from autohijdra.qc import localization_qc
from autohijdra.scoring import ProvisionalHijdraScorer
from autohijdra.segmentation import SegmentationResult
from research.tools.benchmark_contracts import reference_blood_mask, validate_case_contract


CHECKPOINT_SHA256 = "e9089fa11a75ce6c5e36ff5ab85303b3717216f37e21be5ddad0184f668e2b15"
CLAIMS = {
    "input_route": "imported_model_output_replay",
    "study_role": "technical_replication_training_overlap_unknown",
    "independent_validation": False,
    "hijdra_accuracy_evaluation": False,
    "end_to_end_ct_only_throughput": False,
    "timing_scope": "downstream_replay_including_integrity_checks_no_inference",
}


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        allow_nan=False,
    ).encode()).hexdigest()


def _write_new(path: Path, value: Any) -> None:
    """Never overwrite any output, including a previous interrupted run."""
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def _read_snapshot(path: Path) -> tuple[Any, str]:
    data = path.read_bytes()
    return json.loads(data), hashlib.sha256(data).hexdigest()


def _index(cases: Any, name: str) -> dict[str, dict[str, Any]]:
    if not isinstance(cases, list):
        raise ValueError(f"{name} must be a list")
    result = {}
    for item in cases:
        if not isinstance(item, dict):
            raise ValueError(f"{name} entries must be objects")
        case_id = item.get("case_id")
        if not isinstance(case_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", case_id):
            raise ValueError(f"{name}: unsafe or missing case_id")
        if case_id in result:
            raise ValueError(f"{name}: duplicate case_id {case_id}")
        result[case_id] = item
    return result


def _check_hash(path: Path, expected: Any, label: str) -> None:
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError(f"{label}: missing or invalid SHA256")
    if pipeline.file_sha256(path) != expected:
        raise ValueError(f"{label}: checksum mismatch")


def _snapshot_files(paths: list[Path]) -> dict[str, str | None]:
    return {
        str(path.resolve()): pipeline.file_sha256(path) if path.is_file() else None
        for path in sorted(set(paths))
    }


def _verify_snapshot(inventory: dict[str, str | None]) -> None:
    for name, digest in inventory.items():
        _check_hash(Path(name), digest, name)


def _rows(measurements: dict[str, Any], proposals: dict[str, Any]) -> list[dict[str, Any]]:
    if set(proposals) != set(HIJDRA_LABELS.values()):
        raise ValueError("downstream proposals must contain exactly the 14 Hijdra regions")
    rows = []
    for label, region in HIJDRA_LABELS.items():
        proposal = proposals[region]
        grade = proposal["grade"]
        status = proposal["status"]
        available = type(grade) is int and 0 <= grade <= 3 and status == "unvalidated"
        if not available and not (grade is None and status == "abstained"):
            raise ValueError("invalid proposal availability/status")
        rows.append({
            "region_id": region,
            "proposal_available": available,
            "status": str(status),
            "reason": proposal["reason"],
            "proposed_grade": grade,
            "reviewed_grade": None,
            "blood_volume_ml": measurements["regional_volume_ml"].get(label, 0.0),
            "territory_volume_ml": measurements["territory_volume_ml"].get(label),
        })
    return rows


def provisional_totals(rows: list[dict[str, Any]]) -> dict[str, int | None]:
    """Unreviewed sums only; an abstention suppresses the affected subtotal."""
    cisterns = {region.value for region in CISTERN_REGIONS}
    if len(rows) != 14 or {row["region_id"] for row in rows} != set(HIJDRA_LABELS.values()):
        return {"cistern": None, "ventricle": None, "total": None}
    def subtotal(selected):
        grades = [row.get("proposed_grade") for row in selected]
        if any(type(grade) is not int or not 0 <= grade <= 3 for grade in grades):
            return None
        return sum(grades)
    cistern = subtotal([row for row in rows if row["region_id"] in cisterns])
    ventricle = subtotal([row for row in rows if row["region_id"] not in cisterns])
    return {"cistern": cistern, "ventricle": ventricle,
            "total": None if cistern is None or ventricle is None else cistern + ventricle}


def _availability(rows: list[dict[str, Any]]) -> dict[str, Any]:
    available = sum(row["proposal_available"] for row in rows)
    return {
        "expected_regions": 14,
        "available_regions": available,
        "abstained_regions": 14 - available,
        "exact14_proposals_available": available == 14,
        "any_abstention": available != 14,
    }


def _unavailable_regions() -> list[dict[str, Any]]:
    return [
        {"region_id": name, "status": "not_evaluated", "proposal_available": False}
        for name in HIJDRA_LABELS.values()
    ]


def _case(
    item: dict[str, Any], upstream: dict[str, Any] | None,
    source_case: dict[str, Any], spec: dict[str, Any], output: Path,
) -> dict[str, Any]:
    started = time.perf_counter()
    case_id = item["case_id"]
    record: dict[str, Any] = {
        **CLAIMS, "case_id": case_id, "status": "failed",
        "run_spec_sha256": spec["run_spec_sha256"],
        "checkpoint_sha256": CHECKPOINT_SHA256,
        "upstream_status": upstream.get("status") if upstream else "missing",
        "regions": _unavailable_regions(), "reference_regions": _unavailable_regions(),
        "exact14_proposals_available": False,
        "reference_exact14_proposals_available": False,
        "proposal_abstention": None,
        "reference_proposal_abstention": None,
        "provisional_totals": {"cistern": None, "ventricle": None, "total": None},
        "clinician_confirmed": False,
    }
    try:
        _verify_snapshot(spec["source_files_sha256"])
        if upstream is None:
            raise ValueError("upstream record missing; retained in denominator")
        if upstream.get("run_spec_sha256") != spec["replication_spec"]["run_spec_sha256"]:
            raise ValueError("upstream run specification mismatch")
        for key in ("input_sha256", "reference_sha256"):
            expected = source_case.get(key)
            if upstream.get(key) != expected:
                raise ValueError(f"upstream {key} differs from source run specification")
        if upstream.get("status") != "completed":
            raise ValueError(f"upstream not completed: {upstream.get('error', upstream.get('status'))}")
        if upstream.get("checkpoint_sha256") != CHECKPOINT_SHA256:
            raise ValueError("upstream checkpoint mismatch")
        if upstream.get("runner_sha256") != spec["replication_spec"]["runner_sha256"]:
            raise ValueError("upstream runner mismatch")
        validate_case_contract(item, {"input_domain": spec["replication_spec"]["input_domain"]})
        if not item.get("reference"):
            raise ValueError("reference is required for paired replay")
        # Replication protocol was explicitly binary; do not reinterpret its target.
        semantics = item["reference_semantics"]
        if set(semantics["allowed_labels"]) != {0, 1} or semantics["foreground_labels"] != [1]:
            raise ValueError("Swin replication requires declared binary 0/1 blood reference")
        image_path, reference_path = Path(item["image"]), Path(item["reference"])
        prediction_path = Path(spec["replication_directory"]) / case_id / "segmentation.nii.gz"
        inputs = {
            str(image_path): upstream["input_sha256"],
            str(reference_path): upstream["reference_sha256"],
            str(prediction_path): upstream.get("output_sha256"),
        }
        _verify_snapshot(inputs)
        for key, source_key in (("image_sha256", "input_sha256"), ("input_sha256", "input_sha256"),
                                ("reference_sha256", "reference_sha256")):
            if key in item and item[key] != upstream[source_key]:
                raise ValueError(f"cohort {key} differs from upstream")
        record.update({key: upstream[key] for key in
                       ("input_sha256", "reference_sha256", "output_sha256")})
        _verify_snapshot(spec["atlas_files_sha256"])
        image, prediction = load_nifti(image_path), load_nifti(prediction_path)
        image.validate_mask(prediction)
        if not np.isfinite(prediction.data).all() or not set(np.unique(prediction.data)).issubset({0, 1}):
            raise ValueError("prediction must contain only finite binary 0/1 labels")
        segmentation = SegmentationResult(
            labels=prediction.data.astype(np.uint8), affine=prediction.affine,
            backend="imported-swin-output-replay",
            metadata={"available_labels": (0, 1), "foreground_labels": (1,)},
        )
        destination = output / "cases" / case_id
        destination.mkdir(parents=True, exist_ok=False)
        # No reference volume or reference artifact enters this call.
        session, evidence = pipeline.run_segmented_case(
            image, segmentation, case_id=case_id,
            dependencies={"image_sha256": upstream["input_sha256"],
                          "mask_sha256": upstream["output_sha256"],
                          "model_sha256": CHECKPOINT_SHA256},
            artifacts={
                "image": {"path": str(image_path), "sha256": upstream["input_sha256"]},
                "segmentation": {"path": str(prediction_path), "sha256": upstream["output_sha256"]},
            },
            atlas_directory=Path(spec["atlas_directory"]),
            artifact_directory=destination / "prediction-artifacts",
        )
        pipeline.verify_evidence_artifacts(evidence)
        localization = load_nifti(Path(evidence["artifacts"]["localization"]["path"]))
        image.validate_mask(localization)
        reference = load_nifti(reference_path)
        image.validate_mask(reference)
        reference_mask = reference_blood_mask(np.asarray(reference.data), semantics)
        # Use the EXACT saved prediction territory map, never a second registration.
        measurements = measure_regions(reference_mask, localization.data, image.affine)
        qc = localization_qc(localization.data)
        # Same per-region rule as the prediction pipeline on the same anatomy:
        # a case-scope failure withdraws every region, a region missing from
        # the anatomy abstains by itself with its reason.
        region_valid, region_reasons = pipeline.region_validity(
            qc, evidence.get("localization", {}).get("region_availability"))
        scorer = ProvisionalHijdraScorer()
        proposals = {
            region: asdict(scorer.propose(
                Region(region), territory_fraction=measurements.territory_fraction.get(label),
                localization_valid=qc.case_passed and region_valid[region],
                measurement_valid=measurements.conserved,
                posterior_fraction=measurements.posterior_fraction.get(label),
                unavailable_reason=region_reasons.get(region) if qc.case_passed else None,
            )) for label, region in HIJDRA_LABELS.items()
        }
        predicted_rows = _rows(evidence["measurements"], evidence["proposals"])
        reference_rows = _rows(asdict(measurements), proposals)
        reference_evidence = {
            "reference_sha256": upstream["reference_sha256"],
            "reference_semantics": semantics,
            "shared_anatomy": evidence["artifacts"]["localization"],
            "measurements": asdict(measurements), "proposals": proposals,
            "ruleset_version": scorer.version,
            "localization_qc": [asdict(check) for check in qc.checks],
        }
        _verify_snapshot(inputs)
        _verify_snapshot(spec["source_files_sha256"])
        _verify_snapshot(spec["atlas_files_sha256"])
        pipeline.verify_evidence_artifacts(evidence)
        _write_new(destination / "prediction-session.json", session.to_dict())
        _write_new(destination / "prediction-evidence.json", evidence)
        _write_new(destination / "reference-evidence.json", reference_evidence)
        predicted_availability, reference_availability = (
            _availability(predicted_rows), _availability(reference_rows)
        )
        record.update({
            "status": "completed", "regions": predicted_rows, "reference_regions": reference_rows,
            "provisional_totals": provisional_totals(predicted_rows),
            "reference_mask_provisional_totals": provisional_totals(reference_rows),
            "prediction_availability": predicted_availability,
            "reference_availability": reference_availability,
            "exact14_proposals_available": predicted_availability["exact14_proposals_available"],
            "reference_exact14_proposals_available": reference_availability["exact14_proposals_available"],
            "proposal_abstention": predicted_availability["any_abstention"],
            "reference_proposal_abstention": reference_availability["any_abstention"],
            "shared_anatomy": evidence["artifacts"]["localization"],
            "localization": evidence["localization"],
            "ruleset_version": scorer.version,
            "total_blood_volume_difference_ml": (
                evidence["measurements"]["total_volume_ml"] - measurements.total_volume_ml
            ),
            "prediction_total_blood_volume_ml": evidence["measurements"]["total_volume_ml"],
            "reference_total_blood_volume_ml": measurements.total_volume_ml,
            "prediction_unassigned_blood_volume_ml": (
                evidence["measurements"]["unassigned_voxels"] * measurements.voxel_volume_ml
            ),
            "reference_unassigned_blood_volume_ml": measurements.unassigned_voxels * measurements.voxel_volume_ml,
            "regional_volume_differences": [
                {"region_id": p["region_id"],
                 "prediction_blood_volume_ml": p["blood_volume_ml"],
                 "reference_blood_volume_ml": r["blood_volume_ml"],
                 "difference_ml": p["blood_volume_ml"] - r["blood_volume_ml"]}
                for p, r in zip(predicted_rows, reference_rows, strict=True)
            ],
            "artifacts": _snapshot_files(list(destination.rglob("*json")) +
                                         [Path(evidence["artifacts"]["localization"]["path"])]),
        })
    except Exception as error:
        record.update(status="failed", failure_code=type(error).__name__, failure_detail=str(error))
    record["downstream_replay_seconds"] = time.perf_counter() - started
    return record


def run(cohort_path: Path, replication_directory: Path, atlas_directory: Path,
        output_directory: Path) -> list[dict[str, Any]]:
    cohort_path = cohort_path.resolve()
    replication_directory, atlas_directory, output_directory = (
        path.resolve() for path in (replication_directory, atlas_directory, output_directory)
    )
    if output_directory.exists():
        raise FileExistsError("choose an immutable fresh output directory")
    cohort, cohort_hash = _read_snapshot(cohort_path)
    source_spec, spec_hash = _read_snapshot(replication_directory / "run_spec.json")
    upstream_records, records_hash = _read_snapshot(replication_directory / "records.json")
    source_payload = {key: value for key, value in source_spec.items() if key != "run_spec_sha256"}
    if source_spec.get("run_spec_sha256") != canonical_sha256(source_payload):
        raise ValueError("replication run specification checksum mismatch")
    if source_spec.get("checkpoint_sha256") != CHECKPOINT_SHA256:
        raise ValueError("replication checkpoint mismatch")
    cases = _index(cohort.get("cases"), "cohort cases")
    source_cases = _index(source_spec.get("cases"), "replication cases")
    upstream = _index(upstream_records, "replication records")
    if not cases or set(cases) != set(source_cases):
        raise ValueError("cohort must contain exactly the frozen replication case denominator")
    if set(upstream) - set(source_cases):
        raise ValueError("replication records contain unknown cases")
    for item in cases.values():
        for key in ("image", "reference"):
            if item.get(key):
                path = Path(item[key])
                item[key] = str((cohort_path.parent / path).resolve())
    package_root = Path(pipeline.__file__).resolve().parent
    source_files = _snapshot_files(
        list(package_root.rglob("*.py")) +
        [Path(__file__), Path(__file__).with_name("benchmark_contracts.py")]
    )
    source_files.update({
        str(cohort_path): cohort_hash,
        str(replication_directory / "run_spec.json"): spec_hash,
        str(replication_directory / "records.json"): records_hash,
    })
    atlas_paths = [
        atlas_directory / "template_2mm.nii.gz", atlas_directory / "hijdra_regions_2mm.nii.gz",
    ]
    if (atlas_directory / "manifest.json").exists():
        atlas_paths.append(atlas_directory / "manifest.json")
    versions = {}
    for name in ("autohijdra", "numpy", "scipy", "nibabel", "SimpleITK"):
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[name] = None
    spec = {
        **CLAIMS, "schema_version": "1.0",
        "checkpoint_sha256": CHECKPOINT_SHA256, "replication_directory": str(replication_directory),
        "atlas_directory": str(atlas_directory), "output_directory": str(output_directory),
        "source_files_sha256": source_files, "atlas_files_sha256": _snapshot_files(atlas_paths),
        "replication_spec": source_spec, "replication_records_snapshot": upstream_records,
        "cases": list(cases.values()), "denominator": len(cases),
        "versions": versions, "platform": platform.platform(),
        "anatomy_policy": "prediction_localization_once_reference_reuses_exact_saved_territories",
        "limitations": [
            "Training overlap unknown; not independent validation.",
            "Imported segmentation replay; no model inference or CT-only throughput measurement.",
            "Reference is binary blood, not expert Hijdra grades; no Hijdra accuracy endpoints.",
            "Binary Swin provides no ventricular anatomy refinement; registered atlas remains provisional.",
            "Geometry QC is not qualified anatomical validation.",
            "Missing/failed upstream cases and downstream failures remain in the full denominator.",
        ],
    }
    spec["run_spec_sha256"] = canonical_sha256(spec)
    output_directory.mkdir(parents=True, exist_ok=False)
    _write_new(output_directory / "run_spec.json", spec)  # Freeze BEFORE any case.
    records = []
    for case_id, item in cases.items():
        record = _case(item, upstream.get(case_id), source_cases[case_id], spec, output_directory)
        _write_new(output_directory / f"{case_id}.record.json", record)
        records.append(record)
    _write_new(output_directory / "records.json", records)
    completed = [record for record in records if record["status"] == "completed"]
    _write_new(output_directory / "summary.json", {
        **CLAIMS, "run_spec_sha256": spec["run_spec_sha256"],
        "denominator": len(records), "completed": len(completed), "failed": len(records) - len(completed),
        "prediction_exact14_available_cases": sum(r["exact14_proposals_available"] for r in records),
        "reference_exact14_available_cases": sum(r["reference_exact14_proposals_available"] for r in records),
        "prediction_exact14_available_fraction_all_cases": (
            sum(r["exact14_proposals_available"] for r in records) / len(records)
        ),
        "prediction_abstained_cases_completed": sum(r["proposal_abstention"] for r in completed),
        "reference_abstained_cases_completed": sum(r["reference_proposal_abstention"] for r in completed),
        "not_evaluated_cases": len(records) - len(completed),
        "records_sha256": pipeline.file_sha256(output_directory / "records.json"),
    })
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cohort", required=True, type=Path)
    parser.add_argument("--replication-dir", required=True, type=Path)
    parser.add_argument("--atlas-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    records = run(args.cohort, args.replication_dir, args.atlas_dir, args.output_dir)
    print(json.dumps({"denominator": len(records),
                      "completed": sum(r["status"] == "completed" for r in records),
                      **CLAIMS}, indent=2))
    if any(r["status"] != "completed" for r in records):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
