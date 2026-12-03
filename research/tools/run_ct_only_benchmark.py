"""Resumable, manifest-driven CT-only technical benchmark."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from pathlib import Path
from typing import Any

import numpy as np

from autohijdra.application import atomic_write_json
from autohijdra.evaluation import evaluate_binary_segmentation
from autohijdra.io import load_nifti
from autohijdra.measurements import voxel_volume_ml
from autohijdra.pipeline import (
    file_sha256,
    run_local_model_case,
    run_segmented_case,
    verify_evidence_artifacts,
)
from autohijdra.segmentation import NnUNetBackend, NnUNetConfig, SegmentationResult
from research.tools.benchmark_contracts import reference_blood_mask, validate_case_contract


def _canonical_sha256(value: Any) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_config(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("benchmark configuration must be an object")
    return value


def backend_from(config: dict[str, Any]) -> NnUNetBackend:
    model = config["model"]
    checkpoint = Path(model["checkpoint"])
    return NnUNetBackend(
        NnUNetConfig(
            executable=model["executable"],
            dataset=str(model["dataset"]),
            configuration=model["configuration"],
            fold=str(model["fold"]),
            checkpoint_name=model["checkpoint_name"],
            trainer=model.get("trainer"),
            plans=model.get("plans"),
            extra_args=tuple(model.get("extra_args", ())),
            environment={str(k): str(v) for k, v in model["environment"].items()},
            timeout_seconds=float(model.get("timeout_seconds", 7200)),
        ),
        {checkpoint: model["checkpoint_sha256"]},
    )


def _regional_rows(evidence: dict[str, Any]) -> list[dict[str, Any]]:
    measurements = evidence["measurements"]
    rows: list[dict[str, Any]] = []
    for region_id, proposal in evidence["proposals"].items():
        numeric_id = next(
            key for key, name in __import__(
                "autohijdra.anatomy", fromlist=["HIJDRA_LABELS"]
            ).HIJDRA_LABELS.items() if name == region_id
        )
        rows.append({
            "region_id": region_id,
            "region_group": "ventricle" if region_id.endswith("ventricle") else "cistern",
            "status": proposal["status"],
            "proposed_grade": proposal["grade"],
            "blood_volume_ml": measurements["regional_volume_ml"].get(numeric_id, 0.0),
            "compartment_volume_ml": measurements["territory_volume_ml"].get(numeric_id),
            "territory_fraction": measurements["territory_fraction"].get(numeric_id),
            "qc_reason": proposal["reason"],
        })
    return rows


def _regional_sensitivity(
    predicted: list[dict[str, Any]], reference: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    reference_by_id = {row["region_id"]: row for row in reference}
    rows: list[dict[str, Any]] = []
    for row in predicted:
        baseline = reference_by_id[row["region_id"]]
        proposed = row.get("proposed_grade")
        reference_proposed = baseline.get("proposed_grade")
        rows.append({
            "region_id": row["region_id"],
            "region_group": row["region_group"],
            "model_blood_volume_ml": row.get("blood_volume_ml"),
            "reference_blood_volume_ml": baseline.get("blood_volume_ml"),
            "blood_volume_difference_ml": (
                float(row["blood_volume_ml"]) - float(baseline["blood_volume_ml"])
                if row.get("blood_volume_ml") is not None
                and baseline.get("blood_volume_ml") is not None else None
            ),
            "model_proposed_grade": proposed,
            "reference_proposed_grade": reference_proposed,
            "proposal_difference": (
                int(proposed) - int(reference_proposed)
                if type(proposed) is int and type(reference_proposed) is int else None
            ),
            "proposal_changed": (
                proposed != reference_proposed
                if type(proposed) is int and type(reference_proposed) is int else None
            ),
        })
    return rows


def run_case(
    item: dict[str, Any], config: dict[str, Any], output: Path
) -> dict[str, Any]:
    validate_case_contract(item, config["model"])
    case_id = str(item["case_id"])
    image_path = Path(item["image"])
    reference_path = Path(item["reference"]) if item.get("reference") else None
    case_dir = output / "cases" / case_id
    record_path = case_dir / "record.json"
    expected_input_hash = str(item["image_sha256"])
    run_spec_sha256 = _canonical_sha256(config)
    previous_attempts: list[dict[str, Any]] = []
    if record_path.is_file():
        record = json.loads(record_path.read_text(encoding="utf-8"))
        if record.get("run_spec_sha256") != run_spec_sha256:
            raise ValueError(f"{case_id}: existing record has a different run specification")
        if record.get("status") == "completed":
            artifacts = record.get("artifacts", {})
            if not isinstance(artifacts, dict) or not artifacts:
                raise ValueError(f"{case_id}: completed record has no artifact inventory")
            for required in (case_dir / "session.json", case_dir / "evidence.json"):
                if not required.is_file():
                    raise ValueError(f"{case_id}: completed run file is missing: {required.name}")
            for artifact in artifacts.values():
                if isinstance(artifact, dict) and artifact.get("path"):
                    path = Path(artifact["path"])
                    if not path.is_file() or file_sha256(path) != artifact.get("sha256"):
                        raise ValueError(f"{case_id}: completed artifact is missing or changed")
            return record
        previous_attempts = list(record.get("attempts", []))
        previous_attempts.append({
            key: record.get(key)
            for key in ("status", "failure_code", "failure_detail", "runtime_seconds", "platform")
        })

    started = time.perf_counter()
    record: dict[str, Any] = {
        "patient_id": item.get("patient_id", case_id),
        "case_id": case_id,
        "run_id": config["benchmark_id"],
        "cohort": item["cohort"],
        "input_route": "ct_only",
        "input_sha256": expected_input_hash,
        "model_sha256": config["model"]["checkpoint_sha256"],
        "source_sha256": config["source_sha256"],
        "run_spec_sha256": run_spec_sha256,
        "reference_sha256": item.get("reference_sha256"),
        "input_domain": item["input_domain"],
        "input_domain_source": item["input_domain_source"],
        "reference_semantics": item.get("reference_semantics"),
        "software_version": config["software_version"],
        "model_id": config["model"]["id"],
        "anatomy_version": config["anatomy_version"],
        "ruleset_version": config["ruleset_version"],
        "status": "failed",
        "cache_state": "cold",
        "hardware": config.get("hardware", {}),
        "regions": [],
        "attempts": previous_attempts,
    }
    try:
        if file_sha256(image_path) != expected_input_hash:
            raise ValueError("input checksum mismatch")
        backend = backend_from(config)
        session, evidence = run_local_model_case(
            image_path, backend, case_id=case_id,
            artifact_directory=case_dir / "artifacts",
            atlas_directory=Path(config["atlas_directory"]),
        )
        verify_evidence_artifacts(evidence)
        prediction = load_nifti(
            Path(evidence["artifacts"]["segmentation"]["path"])
        )
        record["segmentation_metrics"] = None
        if reference_path is not None:
            if file_sha256(reference_path) != item["reference_sha256"]:
                raise ValueError("reference checksum mismatch")
            reference = load_nifti(reference_path)
            prediction.validate_mask(reference)
            reference_mask = reference_blood_mask(
                np.asarray(reference.data), item["reference_semantics"]
            )
            record["segmentation_metrics"] = evaluate_binary_segmentation(
                reference_mask,
                np.isin(prediction.data, tuple(evidence["segmentation"]["blood_labels"])),
                voxel_volume_ml=voxel_volume_ml(prediction.affine),
            )
            reference_segmentation = SegmentationResult(
                labels=reference_mask.astype(np.uint8),
                affine=reference.affine,
                backend="imported-reference-binary",
                metadata={"available_labels": (0, 1), "foreground_labels": (1,)},
            )
            _, reference_evidence = run_segmented_case(
                load_nifti(image_path), reference_segmentation,
                case_id=case_id,
                dependencies={
                    "image_sha256": expected_input_hash,
                    "reference_sha256": item["reference_sha256"],
                },
                artifacts={
                    "image": {"path": str(image_path), "sha256": expected_input_hash},
                    "mask": {"path": str(reference_path), "sha256": item["reference_sha256"]},
                },
                atlas_directory=Path(config["atlas_directory"]),
                artifact_directory=case_dir / "reference-artifacts",
            )
            record["reference_regions"] = _regional_rows(reference_evidence)
            record["regional_sensitivity"] = _regional_sensitivity(
                _regional_rows(evidence), record["reference_regions"]
            )
        record.update({
            "status": "completed",
            "model_sha256": config["model"]["checkpoint_sha256"],
            "regions": _regional_rows(evidence),
            "artifacts": evidence["artifacts"],
        })
        if evidence["localization"]["method"] != config["anatomy_version"]:
            raise ValueError("runtime anatomy version differs from frozen configuration")
        if evidence["dependencies"]["scorer"] != config["ruleset_version"]:
            raise ValueError("runtime ruleset version differs from frozen configuration")
        atomic_write_json(case_dir / "session.json", session.to_dict())
        atomic_write_json(case_dir / "evidence.json", evidence)
    except Exception as error:
        record["status"] = "failed"
        record["failure_code"] = type(error).__name__
        record["failure_detail"] = str(error)
    record["runtime_seconds"] = time.perf_counter() - started
    record["platform"] = platform.platform()
    atomic_write_json(record_path, record)
    return record


def run(config_path: Path) -> list[dict[str, Any]]:
    config = load_config(config_path)
    manifest_path = Path(config["cohort_manifest"])
    if file_sha256(manifest_path) != config["cohort_manifest_sha256"]:
        raise ValueError("cohort manifest checksum mismatch")
    atlas_manifest = Path(config["atlas_manifest"])
    if file_sha256(atlas_manifest) != config["atlas_manifest_sha256"]:
        raise ValueError("atlas manifest checksum mismatch")
    manifest = load_config(manifest_path)
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("cohort manifest must contain a nonempty cases list")
    identifiers = [str(item["case_id"]) for item in cases]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("cohort manifest contains duplicate case IDs")
    # Reject incompatible cohorts before any expensive inference is started.
    for item in cases:
        validate_case_contract(item, config["model"])
    output = Path(config["output"])
    output.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for item in cases:
        records.append(run_case(item, config, output))
        atomic_write_json(output / "records.json", records)
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    records = run(args.config)
    print(json.dumps({
        "attempted": len(records),
        "completed": sum(item["status"] == "completed" for item in records),
        "failed": sum(item["status"] == "failed" for item in records),
    }, indent=2))


if __name__ == "__main__":
    main()
