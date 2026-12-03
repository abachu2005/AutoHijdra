"""Frozen public-CT technical evaluation; never a clinical Hijdra validation."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import re
import time
from typing import Any

import numpy as np

from autohijdra.application import atomic_write_json
from autohijdra.domain import CISTERN_REGIONS, Region, VENTRICLE_REGIONS
from autohijdra.io import load_nifti, save_nifti
from autohijdra.pipeline import file_sha256, run_segmented_case, verify_evidence_artifacts
from autohijdra.qc import localization_qc
from autohijdra.scoring.estimates import EstimateConfig, estimate_case
from autohijdra.segmentation import NnUNetBackend, NnUNetConfig, SegmentationResult
from autohijdra.volume import Volume


ROUTES = {"imported_reference_workflow", "saved_prediction_replay", "nnunet_inference"}
TARGETS = {"SAH", "IVH", "SAH_IVH", "ALL_ICH", "ICH_PARTIAL_COVERAGE"}
BLOOD_CLASSES = {"SAH", "IVH", "IPH", "SDH", "EDH"}
METRIC_NAMES = ("dice", "precision", "recall", "volume_error_ml",
                "absolute_volume_error_ml", "relative_volume_error")


def canonical_sha256(value: Any) -> str:
    return hashlib.sha256(json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()).hexdigest()


def _read(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return value


def _digest(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("Expected a lowercase SHA-256 digest")
    return value


def _artifact(path: Path) -> dict[str, str]:
    return {"path": str(path.resolve()), "sha256": file_sha256(path)}


def _verify_inventory(inventory: dict[str, Any]) -> None:
    if not inventory:
        raise ValueError("Artifact inventory must not be empty")
    for name, item in inventory.items():
        path = Path(item["path"])
        if not path.is_file() or file_sha256(path) != item["sha256"]:
            raise ValueError(f"Artifact checksum mismatch or missing file: {name}")


def _file_map(value: Any, *, required: bool = False) -> dict[str, str]:
    if not isinstance(value, dict) or (required and not value):
        raise ValueError("Expected a nonempty path-to-SHA256 map")
    return {str(Path(path).resolve()): _digest(digest) for path, digest in value.items()}


def _verify_files(files: dict[str, str]) -> None:
    for path, expected in files.items():
        if file_sha256(Path(path)) != expected:
            raise ValueError(f"Frozen dependency checksum mismatch: {path}")


def validate_semantics(semantics: Any, mapping: Any) -> None:
    """Require documented, explicit target and labels, not score-derived meaning."""
    if not isinstance(semantics, dict) or semantics.get("target") not in TARGETS:
        raise ValueError("Explicit reference/prediction target is required")
    if not isinstance(semantics.get("source"), str) or not semantics["source"].strip():
        raise ValueError("Label semantics require a documentation source")
    if not isinstance(mapping, dict):
        raise ValueError("label_mapping must be an object")
    for key in ("allowed_labels", "foreground_labels"):
        labels = mapping.get(key)
        if (not isinstance(labels, list) or not labels
                or any(type(v) is not int or v < 0 for v in labels)
                or len(labels) != len(set(labels))):
            raise ValueError(f"{key} must be unique nonnegative integer labels")
    allowed, foreground = set(mapping["allowed_labels"]), set(mapping["foreground_labels"])
    if 0 not in allowed or 0 in foreground or not foreground <= allowed:
        raise ValueError("Foreground must exclude background and use allowed labels")
    if mapping.get("kind") not in {"binary", "subtype_union", "blood_union"}:
        raise ValueError("Mapping kind must be binary, subtype_union, or blood_union")
    if mapping["kind"] == "binary" and (allowed != {0, 1} or foreground != {1}):
        raise ValueError("Binary masks must explicitly map background 0 and blood 1")
    subtypes = mapping.get("subtypes", {})
    if not isinstance(subtypes, dict) or not set(subtypes) <= {"SAH", "IVH"}:
        raise ValueError("Only documented SAH/IVH subtype mappings are supported")
    selected: set[int] = set()
    for labels in subtypes.values():
        if (not isinstance(labels, list) or not labels
                or any(type(v) is not int or v <= 0 for v in labels)
                or len(set(labels)) != len(labels)
                or not set(labels) <= foreground or selected & set(labels)):
            raise ValueError("Subtype labels must be disjoint subsets of foreground")
        selected.update(labels)
    target = semantics["target"]
    if mapping["kind"] == "subtype_union":
        expected = {"SAH", "IVH"} if target == "SAH_IVH" else {target}
        if set(subtypes) != expected or selected != foreground:
            raise ValueError("Subtype union must exactly represent its declared target")
    if mapping["kind"] == "binary" and subtypes:
        raise ValueError("Binary union does not establish subtype truth")
    if mapping["kind"] == "blood_union":
        if target not in {"ALL_ICH", "ICH_PARTIAL_COVERAGE"} or subtypes:
            raise ValueError("blood_union requires an ICH target without subtype metrics")
        names = mapping.get("class_names")
        if (not isinstance(names, dict) or set(names) != {str(v) for v in allowed}
                or any(not isinstance(v, str) or not v.strip() for v in names.values())):
            raise ValueError("blood_union requires class_names for every allowed label")
        blood_labels = {int(label) for label, name in names.items()
                        if _class_name(name) in BLOOD_CLASSES}
        if blood_labels != foreground:
            raise ValueError("blood_union foreground must exactly match documented blood class_names")
    if target == "ICH_PARTIAL_COVERAGE":
        if mapping["kind"] != "blood_union":
            raise ValueError("ICH_PARTIAL_COVERAGE requires a documented blood_union mapping")
        covered = _class_list(semantics.get("covered_classes"), "covered_classes")
        missing = _class_list(semantics.get("missing_classes"), "missing_classes")
        if (semantics.get("complete_target") is not False or covered & missing
                or covered | missing != BLOOD_CLASSES):
            raise ValueError("Partial coverage requires complete_target false and disjoint covered/missing classes")
        mapped = {_class_name(mapping["class_names"][str(v)]) for v in foreground}
        if mapped != covered:
            raise ValueError("Partial covered_classes must match foreground class_names")


def _class_name(name: str) -> str:
    return {"ICH": "IPH", "IPH/ICH": "IPH"}.get(name.upper(), name.upper())


def _class_list(value: Any, field: str) -> set[str]:
    if (not isinstance(value, list) or not value
            or any(not isinstance(v, str) for v in value)):
        raise ValueError(f"Partial overlap requires documented {field}")
    classes = {_class_name(v) for v in value}
    if len(classes) != len(value) or not classes <= BLOOD_CLASSES:
        raise ValueError(f"Invalid hemorrhage classes in {field}")
    return classes


def _partial_overlap_contract(item: dict[str, Any], prediction_spec: dict[str, Any],
                              allow: bool) -> dict[str, Any] | None:
    if not allow:
        return None
    semantics = prediction_spec["semantics"]
    if (item["reference_semantics"]["target"] != "ALL_ICH"
            or semantics["target"] != "ICH_PARTIAL_COVERAGE"):
        raise ValueError("Partial overlap opt-in requires ALL_ICH truth and ICH_PARTIAL_COVERAGE prediction")
    validate_semantics(semantics, prediction_spec["label_mapping"])
    reference_classes = _class_list(
        item["reference_semantics"].get("included_classes"), "reference included_classes")
    covered = _class_list(semantics.get("covered_classes"), "covered_classes")
    missing = _class_list(semantics.get("missing_classes"), "missing_classes")
    if reference_classes != covered | missing:
        raise ValueError("Reference included_classes must equal covered plus missing classes")
    return {
        "complete_target": False, "all_ich_segmentation_correctness": False,
        "covered_classes": sorted(covered), "missing_classes": sorted(missing),
        "reference_included_classes": sorted(reference_classes),
        "has_EDH_class": "EDH" in covered,
        "source": semantics["source"], "reference_source": item["reference_semantics"]["source"],
        "interpretation": "Partial-coverage transfer overlap against full ALL_ICH truth; "
                          "not complete ALL_ICH segmentation accuracy. Missing classes have no model output class.",
    }


def _labels(volume: Volume, mapping: dict[str, Any]) -> np.ndarray:
    data = np.asarray(volume.data)
    if (not np.isfinite(data).all() or not np.equal(data, np.floor(data)).all()
            or not set(np.unique(data)) <= set(mapping["allowed_labels"])):
        raise ValueError("Mask contains noninteger, nonfinite, or undeclared labels")
    return np.isin(data, mapping["foreground_labels"])


def _geometry(image: Volume, mask: Volume | None = None) -> None:
    """No resampling, clipping, or invalid-source-geometry escape hatch."""
    affine = np.asarray(image.affine)
    if (not image.data.size or not np.isfinite(image.data).all()
            or not np.allclose(affine[3], [0, 0, 0, 1], atol=1e-8, rtol=0)
            or abs(float(np.linalg.det(affine[:3, :3]))) < 1e-8):
        raise ValueError("Invalid source geometry or intensities")
    if mask is not None:
        image.validate_mask(mask, atol=1e-5)


def binary_metrics(reference: np.ndarray, prediction: np.ndarray,
                   voxel_ml: float) -> dict[str, Any]:
    """Empty-empty is perfect; undefined zero-denominator ratios remain null."""
    if reference.shape != prediction.shape or reference.dtype != bool or prediction.dtype != bool:
        raise ValueError("Metrics require matching boolean masks")
    ref, pred = int(reference.sum()), int(prediction.sum())
    intersection = int(np.count_nonzero(reference & prediction))
    difference = (pred - ref) * voxel_ml
    return {
        "dice": 2 * intersection / (ref + pred) if ref + pred else 1.0,
        "precision": intersection / pred if pred else (1.0 if not ref else None),
        "recall": intersection / ref if ref else (1.0 if not pred else None),
        "reference_empty": ref == 0, "prediction_empty": pred == 0,
        "reference_voxels": ref, "prediction_voxels": pred,
        "reference_volume_ml": ref * voxel_ml, "prediction_volume_ml": pred * voxel_ml,
        "volume_error_ml": difference, "absolute_volume_error_ml": abs(difference),
        "relative_volume_error": (pred - ref) / ref if ref else None,
    }


def segmentation_metrics(reference: Volume, prediction: Volume, item: dict[str, Any],
                         prediction_spec: dict[str, Any], *,
                         allow_partial_target_overlap: bool = False) -> dict[str, Any]:
    ref_map, pred_map = item["label_mapping"], prediction_spec["label_mapping"]
    ref = _labels(reference, ref_map)
    pred = _labels(prediction, pred_map)
    ref_target = item["reference_semantics"]["target"]
    pred_target = prediction_spec["semantics"]["target"]
    boundary = _partial_overlap_contract(item, prediction_spec, allow_partial_target_overlap)
    if boundary is not None:
        voxel_ml = abs(float(np.linalg.det(prediction.affine[:3, :3]))) / 1000
        return {
            "status": "available_transfer_overlap", "target": pred_target,
            "reference_target": ref_target, "prediction_target": pred_target,
            "coverage_boundary": boundary,
            "union": binary_metrics(ref, pred, voxel_ml),
            "subtypes": {name: {"status": "unavailable", "metrics": None,
                               "reason": "binary_all_ich_reference_has_no_subtype_truth"}
                         for name in ("SAH", "IVH")},
        }
    if pred_target == "ICH_PARTIAL_COVERAGE" and ref_target == pred_target:
        return {"status": "unavailable", "reason": "partial_coverage_requires_explicit_transfer_contract",
                "union": None, "subtypes": {}}
    if ref_target != pred_target:
        return {"status": "unavailable", "reason": "reference_prediction_target_mismatch",
                "reference_target": ref_target, "prediction_target": pred_target,
                "union": None, "subtypes": {
                    name: {"status": "unavailable", "metrics": None,
                           "reason": "target_mismatch"} for name in ("SAH", "IVH")}}
    voxel_ml = abs(float(np.linalg.det(prediction.affine[:3, :3]))) / 1000
    subtypes = {}
    for name in ("SAH", "IVH"):
        ref_labels, pred_labels = (mapping.get("subtypes", {}).get(name)
                                   for mapping in (ref_map, pred_map))
        subtypes[name] = (
            {"status": "available", "metrics": binary_metrics(
                np.isin(reference.data, ref_labels), np.isin(prediction.data, pred_labels), voxel_ml)}
            if ref_labels and pred_labels else
            {"status": "unavailable", "metrics": None, "reason": "subtype_truth_or_prediction_missing"}
        )
    return {"status": "available", "target": ref_target,
            "union": binary_metrics(ref, pred, voxel_ml), "subtypes": subtypes}


def backend_from(config: dict[str, Any]) -> NnUNetBackend:
    model = config["model"]
    settings = dict(model["config"])
    for key in ("extra_args", "allowed_labels"):
        if key in settings:
            settings[key] = tuple(settings[key])
    return NnUNetBackend(NnUNetConfig(**settings), model["files"])


def _strict_summary(proposals: dict[str, Any]) -> dict[str, Any]:
    grades = {}
    for region in Region:
        row = proposals.get(region.value, {})
        grade = row.get("grade")
        grades[region.value] = (grade if type(grade) is int and 0 <= grade <= 3
                                and row.get("status") == "unvalidated"
                                and row.get("ruleset_version") == "source-linked-hijdra-v2"
                                else None)
    totals = {}
    for name, members in (("cistern", CISTERN_REGIONS), ("ventricle", VENTRICLE_REGIONS)):
        values = [grades[r.value] for r in members]
        totals[name] = sum(values) if all(v is not None for v in values) else None
    totals["total"] = (totals["cistern"] + totals["ventricle"]
                       if all(v is not None for v in totals.values()) else None)
    return {"grades": grades, "totals": totals,
            "available_region_count": sum(v is not None for v in grades.values()),
            "complete": totals["total"] is not None, "clinician_confirmed": False}


def _downstream(image: Volume, segmentation: SegmentationResult, config: dict[str, Any],
                item: dict[str, Any], case_dir: Path, artifacts: dict[str, Any]) -> dict[str, Any]:
    settings = config.get("downstream", {})
    if not settings.get("enabled"):
        return {"status": "not_requested"}
    # All-ICH foreground cannot be relabeled SAH/IVH for regional Hijdra scoring.
    target = (item["reference_semantics"]["target"] if config["route"] == "imported_reference_workflow"
              else config["prediction"]["semantics"]["target"])
    if target != "SAH_IVH":
        return {"status": "unavailable", "reason": "downstream_requires_SAH_IVH_semantics"}
    try:
        session, evidence = run_segmented_case(
            image, segmentation, case_id=item["case_id"],
            dependencies={"run_spec_sha256": config["_spec_sha256"]},
            artifacts=dict(artifacts), atlas_directory=Path(settings["atlas_directory"]),
            artifact_directory=case_dir / "downstream",
        )
        verify_evidence_artifacts(evidence)
        atomic_write_json(case_dir / "session.json", session.to_dict())
        atomic_write_json(case_dir / "evidence.json", evidence)
        artifacts.update(evidence["artifacts"])
        artifacts["session"] = _artifact(case_dir / "session.json")
        artifacts["evidence"] = _artifact(case_dir / "evidence.json")
        strict = _strict_summary(evidence["proposals"])
        result = {"status": "completed", "strict": strict, "estimates": None}
        if settings.get("estimate"):
            anatomy = load_nifti(Path(evidence["artifacts"]["localization"]["path"]))
            _geometry(image, anatomy)
            estimate = estimate_case(
                image, segmentation.mask, anatomy.data, evidence["proposals"],
                localization_valid=localization_qc(anatomy.data).passed,
                config=EstimateConfig(**settings.get("estimate_config", {})),
            )
            result["estimates"] = {
                "result": estimate, "complete": estimate["totals"]["total"] is not None,
                "available_region_count": sum(row["grade"] is not None
                                              for row in estimate["regions"].values()),
                "morphology_region_count": estimate["estimated_region_count"],
            }
        return result
    except Exception as error:
        return {"status": "failed", "failure_code": type(error).__name__,
                "failure_detail": str(error)}


def _input_inventory(item: dict[str, Any], route: str) -> dict[str, Any]:
    keys = ["image", "reference"]
    if route == "saved_prediction_replay":
        keys.append("prediction")
    return {key: {"path": str(Path(item[key]).resolve()), "sha256": item[key + "_sha256"]}
            for key in keys}


def run_case(item: dict[str, Any], config: dict[str, Any], output: Path,
             *, backend: Any = None) -> dict[str, Any]:
    """One terminal attempt; segmentation and downstream have independent status."""
    case_dir = output / "cases" / item["case_id"]
    case_dir.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    route = config["route"]
    record: dict[str, Any] = {
        "case_id": item["case_id"], "dataset_id": item["dataset_id"], "route": route,
        "run_spec_sha256": config["_spec_sha256"], "attempt": 1,
        "status": "failed", "segmentation_status": "not_attempted",
        "segmentation_metrics": None, "downstream": {"status": "not_attempted"},
        "ct_only_success": False, "artifacts": {},
        "integrity": {"before": "not_checked", "after": "not_checked"},
        "reference_semantics": item["reference_semantics"],
        "domain_shift": item["input_domain"] != config["eligibility"]["model_input_domain"],
    }
    inputs = _input_inventory(item, route)
    try:
        _verify_inventory(inputs)
        _verify_files(config["_dependencies"])
        record["integrity"]["before"] = "verified"
        image, reference = load_nifti(Path(item["image"])), load_nifti(Path(item["reference"]))
        _geometry(image)
        _geometry(image, reference)
        reference_blood = _labels(reference, item["label_mapping"])
        record["geometry"] = {"status": "matched", "affine_atol": 1e-5,
                              "shape": list(image.shape), "affine": image.affine.tolist(),
                              "reference_clipped": False}
        record["artifacts"].update(inputs)
        if route == "imported_reference_workflow":
            mapping = item["label_mapping"]
            record["segmentation_status"] = "reference_imported_not_prediction"
            record["segmentation_metrics"] = {
                "status": "not_applicable", "reason": "reference_workflow_is_not_prediction",
                "union": None,
            }
            record["reference_measurement"] = {
                "blood_volume_ml": int(reference_blood.sum())
                * abs(float(np.linalg.det(image.affine[:3, :3]))) / 1000,
            }
            segmentation = SegmentationResult(
                reference.data, reference.affine, "imported-reference-workflow",
                {"available_labels": mapping["allowed_labels"],
                 "foreground_labels": mapping["foreground_labels"]},
            )
        else:
            mapping = config["prediction"]["label_mapping"]
            if route == "saved_prediction_replay":
                prediction = load_nifti(Path(item["prediction"]))
            else:
                configured_backend = backend if backend is not None else backend_from(config)
                inferred = configured_backend.segment(image, artifact_directory=case_dir / "inference")
                prediction = Volume(np.asarray(inferred.labels), np.asarray(inferred.affine))
            _geometry(image, prediction)
            _labels(prediction, mapping)
            # Persist the actual native-grid prediction independently of anatomy.
            prediction_path = case_dir / "prediction.nii.gz"
            save_nifti(prediction, prediction_path)
            record["artifacts"]["evaluated_prediction"] = _artifact(prediction_path)
            segmentation = SegmentationResult(
                prediction.data, prediction.affine, route,
                {"available_labels": mapping["allowed_labels"],
                 "foreground_labels": mapping["foreground_labels"]},
            )
            record["segmentation_metrics"] = segmentation_metrics(
                reference, prediction, item, config["prediction"],
                allow_partial_target_overlap=config.get("allow_partial_target_overlap", False))
            record["segmentation_status"] = "completed"
        # Verify and persist segmentation before any optional anatomical processing.
        _verify_inventory(inputs)
        _verify_files(config["_dependencies"])
        record["integrity"]["after"] = "verified"
        atomic_write_json(case_dir / "segmentation_result.json", {
            key: record[key] for key in ("segmentation_status", "segmentation_metrics",
                                        "geometry", "integrity")
        })
        record["artifacts"]["segmentation_result"] = _artifact(case_dir / "segmentation_result.json")
        record["downstream"] = _downstream(
            image, segmentation, config, item, case_dir, record["artifacts"])
        # Include backend provenance and partial downstream diagnostics too.
        for path in sorted(case_dir.rglob("*")):
            if path.is_file() and path.name != "record.json":
                record["artifacts"]["generated:" + str(path.relative_to(case_dir))] = _artifact(path)
        _verify_inventory(record["artifacts"])
        _verify_files(config["_dependencies"])
        record["status"] = "completed"
        record["ct_only_success"] = (
            route == "nnunet_inference" and record["segmentation_status"] == "completed")
    except Exception as error:
        record.update(failure_code=type(error).__name__, failure_detail=str(error))
        record["segmentation_status"] = "failed"
        record["segmentation_metrics"] = None
        record["ct_only_success"] = False
        # Post-integrity failure invalidates derived results, never zero-imputes them.
        if record["integrity"]["before"] == "verified":
            record["integrity"]["after"] = "failed"
            record["downstream"] = {"status": "invalidated", "reason": str(error)}
        else:
            record["integrity"]["before"] = "failed"
    record["runtime_seconds"] = time.perf_counter() - start
    atomic_write_json(case_dir / "record.json", record)
    return record


def _freeze(config: dict[str, Any], manifest: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    route = config.get("route")
    if route not in ROUTES:
        raise ValueError(f"route must be one of {sorted(ROUTES)}")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("Manifest requires a nonempty cases list")
    eligibility = config["eligibility"]
    if (not eligibility.get("description") or not eligibility.get("dataset_ids")
            or not eligibility.get("input_domains") or not eligibility.get("model_input_domain")):
        raise ValueError("Prespecified dataset/domain eligibility and rationale are required")
    model = config.get("model", {})
    model_files = _file_map(model.get("files", {}), required=route != "imported_reference_workflow")
    source_files = _file_map(config["source_files"], required=True)
    # Freeze the whole application source, not only a user-selected favorable subset.
    source_root = Path(__file__).resolve().parents[2] / "src" / "autohijdra"
    actual_sources = {str(p.resolve()): file_sha256(p) for p in sorted(source_root.rglob("*"))
                      if p.is_file() and p.suffix in {".py", ".json"}}
    actual_sources[str(Path(__file__).resolve())] = file_sha256(Path(__file__).resolve())
    _verify_files(source_files)
    _verify_files(model_files)
    if route != "imported_reference_workflow":
        validate_semantics(config["prediction"]["semantics"], config["prediction"]["label_mapping"])
    if type(config.get("allow_partial_target_overlap", False)) is not bool:
        raise ValueError("allow_partial_target_overlap must be boolean")
    if route == "imported_reference_workflow" and config.get("allow_partial_target_overlap"):
        raise ValueError("Reference workflow cannot enable prediction transfer overlap")
    downstream = config.get("downstream", {})
    atlas_files = _file_map(downstream.get("atlas_files", {}), required=bool(downstream.get("enabled")))
    if downstream.get("enabled") and not downstream.get("atlas_directory"):
        raise ValueError("Downstream processing requires an explicit existing atlas")
    if downstream.get("estimate"):
        EstimateConfig(**downstream.get("estimate_config", {}))
    identifiers = []
    for item in cases:
        identifier = item.get("case_id")
        if not isinstance(identifier, str) or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]*", identifier):
            raise ValueError("case_id must be a safe single path component")
        identifiers.append(identifier)
        validate_semantics(item.get("reference_semantics"), item.get("label_mapping"))
        if route != "imported_reference_workflow":
            _partial_overlap_contract(item, config["prediction"],
                                      config.get("allow_partial_target_overlap", False))
        for key in ("image", "reference") + (("prediction",) if route == "saved_prediction_replay" else ()):
            if not isinstance(item.get(key), str) or not item[key]:
                raise ValueError(f"{identifier}: missing {key} path")
            _digest(item.get(key + "_sha256"))
        if (item.get("dataset_id") not in eligibility["dataset_ids"]
                or item.get("input_domain") not in eligibility["input_domains"]
                or not item.get("input_domain_source")):
            raise ValueError(f"{identifier}: case outside prespecified documented eligibility")
        if not isinstance(item["input_domain"], str) or not item["input_domain"].startswith("CT"):
            raise ValueError("This protocol accepts documented CT domains only")
        if item["input_domain"] != eligibility["model_input_domain"]:
            shift = eligibility.get("domain_shift_experiment", {})
            if not shift.get("enabled") or not shift.get("rationale"):
                raise ValueError("Distribution transfer needs a prespecified domain-shift experiment")
    if len(set(identifiers)) != len(identifiers):
        raise ValueError("Duplicate case IDs")
    _verify_files(atlas_files)
    if downstream.get("enabled"):
        root = Path(downstream["atlas_directory"]).resolve()
        actual_atlas = {str(p.resolve()) for p in root.rglob("*") if p.is_file()}
        if not actual_atlas or not actual_atlas <= set(atlas_files):
            raise ValueError("All existing atlas files must be pinned")
    dependencies = {**actual_sources, **source_files, **model_files, **atlas_files}
    versions = {name: importlib.metadata.version(name) for name in
                ("numpy", "nibabel", "scipy", "pydantic", "SimpleITK")}
    spec = {
        "schema_version": "public-ct-technical-v1", "config": config,
        "config_sha256": canonical_sha256(config), "manifest": manifest,
        "manifest_sha256": canonical_sha256(manifest), "denominator": len(cases),
        "case_ids": identifiers, "source_files": {**actual_sources, **source_files},
        "source_sha256": canonical_sha256({**actual_sources, **source_files}),
        "model_files": model_files, "model_sha256": canonical_sha256(model_files),
        "atlas_files": atlas_files, "package_versions": versions,
        "clinical_validation": False, "reference_masks_used_for_tuning": False,
        "manual_fallback": False, "resume_policy": "verify_terminal_records_no_automatic_retry",
    }
    runtime = {**config, "_dependencies": dependencies, "_spec_sha256": canonical_sha256(spec)}
    return spec, runtime


def summarize(records: list[dict[str, Any]], denominator: int) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "denominator": denominator, "attempted": len(records),
        "completed": sum(r["status"] == "completed" for r in records),
        "failed": sum(r["status"] == "failed" for r in records),
        "segmentation_completed": sum(r["segmentation_status"] == "completed" for r in records),
        "imported_reference_workflows": sum(
            r["segmentation_status"] == "reference_imported_not_prediction" for r in records),
        "ct_only_successes": sum(r["ct_only_success"] for r in records),
        "downstream_failed": sum(r["downstream"]["status"] == "failed" for r in records),
        "strict_complete": sum(r["downstream"].get("strict", {}).get("complete", False) for r in records),
        "estimated_complete": sum(
            (r["downstream"].get("estimates") or {}).get("complete", False) for r in records),
        "clinical_validation": False, "metrics_by_dataset_target": {},
        "transfer_overlap_count": 0, "transfer_overlap_by_dataset_target": {},
    }
    # Do not pool incompatible targets/datasets or turn unavailable ratios into zero.
    for record in records:
        metrics = record["segmentation_metrics"] or {}
        status = metrics.get("status")
        if status not in {"available", "available_transfer_overlap"}:
            continue
        key = record["dataset_id"] + ":" + metrics["target"]
        collection = "metrics_by_dataset_target"
        if status == "available_transfer_overlap":
            summary["transfer_overlap_count"] += 1
            collection = "transfer_overlap_by_dataset_target"
        group = summary[collection].setdefault(
            key, {"cases_with_metrics": 0, "metrics": {name: [] for name in METRIC_NAMES}})
        if status == "available_transfer_overlap":
            group["coverage_boundary"] = metrics["coverage_boundary"]
        group["cases_with_metrics"] += 1
        for name in METRIC_NAMES:
            value = metrics["union"][name]
            if value is not None:
                group["metrics"][name].append(value)
    for group in [*summary["metrics_by_dataset_target"].values(),
                  *summary["transfer_overlap_by_dataset_target"].values()]:
        group["metrics"] = {
            name: {"available_count": len(values),
                   "mean": float(np.mean(values)) if values else None,
                   "median": float(np.median(values)) if values else None}
            for name, values in group["metrics"].items()
        }
    return summary


def run(config_path: Path, *, backend: Any = None) -> dict[str, Any]:
    """Freeze before processing; resume only hash-verified terminal records."""
    config = _read(config_path)
    manifest_path = Path(config["manifest"])
    if file_sha256(manifest_path) != _digest(config["manifest_sha256"]):
        raise ValueError("Manifest checksum mismatch")
    manifest = _read(manifest_path)
    spec, runtime = _freeze(config, manifest)
    output = Path(config["output"])
    output.mkdir(parents=True, exist_ok=True)
    spec_path = output / "run_spec.json"
    if spec_path.exists():
        if _read(spec_path) != spec:
            raise ValueError("Frozen run specification changed; use a new output directory")
    else:
        if any(output.iterdir()):
            raise ValueError("New run output must be empty")
        atomic_write_json(spec_path, spec)
    index_path = output / "record_index.json"
    index = _read(index_path) if index_path.exists() else {}
    records = []
    for item in manifest["cases"]:
        record_path = output / "cases" / item["case_id"] / "record.json"
        if item["case_id"] in index:
            if not record_path.is_file() or file_sha256(record_path) != index[item["case_id"]]:
                raise ValueError("Resumed record checksum mismatch")
            record = _read(record_path)
            if record["run_spec_sha256"] != runtime["_spec_sha256"]:
                raise ValueError("Resumed record has a different frozen specification")
            if record["status"] == "completed":
                _verify_inventory(record["artifacts"])
            # Failed attempts stay in the denominator and are not silently retried.
        elif record_path.exists():
            raise ValueError("Unindexed terminal record; explicit recovery/new run required")
        else:
            record = run_case(item, runtime, output, backend=backend)
            index[item["case_id"]] = file_sha256(record_path)
            atomic_write_json(index_path, index)
        records.append(record)
        atomic_write_json(output / "records.json", records)
    _verify_files(runtime["_dependencies"])
    summary = summarize(records, spec["denominator"])
    summary["run_spec_sha256"] = runtime["_spec_sha256"]
    summary["records_sha256"] = file_sha256(output / "records.json")
    atomic_write_json(output / "summary.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.config), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
