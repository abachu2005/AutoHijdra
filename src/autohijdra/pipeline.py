"""Shared end-to-end services used by the CLI and desktop reviewer."""

from __future__ import annotations

from dataclasses import asdict
import hashlib
from pathlib import Path
import threading
from typing import Any

import numpy as np
from numpy.typing import NDArray

from autohijdra.anatomy import HIJDRA_LABELS, HybridPatientAtlas
from autohijdra.domain import Region
from autohijdra.geometry import classify_grid
from autohijdra.io import inspect_nifti_geometry, load_nifti
from autohijdra.io import save_nifti
from autohijdra.measurements import measure_regions
from autohijdra.qc import QCReport, ct_intensity_qc, localization_qc
from autohijdra.review import ReviewSession
from autohijdra.runtime import FailureCode, PipelineFailure
from autohijdra.scoring import ProvisionalHijdraScorer
from autohijdra.segmentation import ImportedMaskBackend, NnUNetBackend, SegmentationResult
from autohijdra.volume import Volume


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ArtifactIntegrityError(ValueError):
    """A persisted source or generated artifact is missing or changed."""


def input_geometry(
    image_path: Path, *, header_policy: str | None = None,
    mask_path: Path | None = None,
) -> dict[str, Any]:
    """Header facts of the source files, recorded so every later load of the
    same artifacts resolves their geometry with the same policy."""
    image = inspect_nifti_geometry(image_path, header_policy=header_policy)
    geometry: dict[str, Any] = {"header_policy": image["header_policy"], "image_header": image}
    if mask_path is not None:
        geometry["mask_header"] = inspect_nifti_geometry(mask_path, header_policy=header_policy)
    return geometry


def evidence_header_policy(evidence: dict[str, Any]) -> str | None:
    """Header policy a case was created with (``None`` for older evidence)."""
    geometry = evidence.get("geometry")
    policy = geometry.get("header_policy") if isinstance(geometry, dict) else None
    return policy if isinstance(policy, str) else None


def run_manual_case(
    image_path: Path, *, case_id: str, header_policy: str | None = None,
) -> tuple[ReviewSession, dict[str, Any]]:
    """Create a CT-backed review with no implied automated measurements."""
    # Validate source dimensionality and affine.
    load_nifti(image_path, header_policy=header_policy)
    digest = file_sha256(image_path)
    dependencies = {"image_sha256": digest, "mode": "manual_review"}
    session = ReviewSession.from_proposals(
        {region.value: None for region in Region}, dependencies, case_id=case_id)
    evidence = {
        "schema_version": "1.0", "case_id": case_id,
        "artifacts": {"image": {"path": str(image_path.resolve()), "sha256": digest}},
        "dependencies": dependencies, "proposals": {},
        "geometry": input_geometry(image_path, header_policy=header_policy),
        "limitations": [
            "Manual research review; no automatic segmentation or anatomical localization.",
            "Regional grades must be entered by the reviewer; missing is not zero.",
        ],
    }
    session.set_artifact_metadata(evidence)
    return session, evidence


def verify_evidence_artifacts(evidence: dict[str, Any]) -> None:
    artifacts = evidence.get("artifacts")
    if not isinstance(artifacts, dict):
        raise ArtifactIntegrityError("evidence has no structured artifact manifest")
    for name, item in artifacts.items():
        if not isinstance(item, dict) or not item.get("path") or not item.get("sha256"):
            raise ArtifactIntegrityError(f"artifact metadata is incomplete: {name}")
        path = Path(item["path"])
        if not path.is_file():
            raise ArtifactIntegrityError(f"artifact is missing: {name}")
        actual = file_sha256(path)
        if actual != item["sha256"]:
            raise ArtifactIntegrityError(f"artifact checksum mismatch: {name}")


def run_imported_mask_case(
    image_path: Path,
    mask_path: Path,
    *,
    case_id: str,
    blood_labels: tuple[int, ...] | None = None,
    ventricle_labels: tuple[int, ...] | None = None,
    atlas_directory: Path | None = None,
    artifact_directory: Path | None = None,
    header_policy: str | None = None,
) -> tuple[ReviewSession, dict[str, Any]]:
    """Measure an imported binary/multiclass blood mask on provisional regions.

    ``ventricle_labels`` names the mask labels that mark a ventricle or blood
    inside one. They refine the ventricular regions. Without them no label
    of the mask is read as a ventricle, whatever its number.
    """
    image = load_nifti(image_path, header_policy=header_policy)
    mask_volume = load_nifti(mask_path, header_policy=header_policy)
    segmentation = ImportedMaskBackend().segment(
        image,
        mask_volume,
        foreground_labels=blood_labels,
        ventricle_labels=ventricle_labels,
    )
    blood = segmentation.mask

    return _run_segmented_case(image, segmentation, case_id=case_id, dependencies={
        "image_sha256": file_sha256(image_path),
        "mask_sha256": file_sha256(mask_path),
    }, artifacts={
        "image": {"path": str(image_path.resolve()), "sha256": file_sha256(image_path)},
        "mask": {"path": str(mask_path.resolve()), "sha256": file_sha256(mask_path)},
    }, atlas_directory=atlas_directory, artifact_directory=artifact_directory,
        geometry=input_geometry(image_path, header_policy=header_policy, mask_path=mask_path))


def require_hounsfield_units(image: Volume) -> dict[str, Any]:
    """Refuse a CT that is not plausibly stored in Hounsfield units.

    Segmentation, atlas registration and blood evidence all read intensities
    as HU, so a wrapped or offset export is rejected with the measured values
    instead of producing regions and grades from it. Returns the passed check.
    """
    check = ct_intensity_qc(image.data)
    if not check.passed:
        raise PipelineFailure(FailureCode.INVALID_INPUT, check.message, dict(check.details or {}))
    return asdict(check)


def run_local_model_case(
    image_path: Path,
    backend: NnUNetBackend,
    *,
    case_id: str,
    artifact_directory: Path | None = None,
    atlas_directory: Path | None = None,
    cancel_event: threading.Event | None = None,
    header_policy: str | None = None,
) -> tuple[ReviewSession, dict[str, Any]]:
    """Run configured local inference and the shared downstream pipeline."""
    image = load_nifti(image_path, header_policy=header_policy)
    require_hounsfield_units(image)  # before inference, which can take minutes
    segmentation = backend.segment(
        image, artifact_directory=artifact_directory, cancel_event=cancel_event
    )
    artifacts = {
        "image": {"path": str(image_path.resolve()), "sha256": file_sha256(image_path)}
    }
    prediction_path = segmentation.metadata.get("prediction_path")
    if prediction_path:
        prediction = Path(str(prediction_path))
        artifacts["segmentation"] = {
            "path": str(prediction.resolve()),
            "sha256": file_sha256(prediction),
        }
    return _run_segmented_case(
        image,
        segmentation,
        case_id=case_id,
        dependencies={
            "image_sha256": file_sha256(image_path),
            "backend": backend.name,
            "model": backend.provenance(),
        },
        artifacts=artifacts,
        atlas_directory=atlas_directory,
        artifact_directory=artifact_directory,
        geometry=input_geometry(image_path, header_policy=header_policy),
    )


def localization_evidence(
    segmentation: SegmentationResult, atlas: HybridPatientAtlas
) -> NDArray[np.uint8]:
    """The segmentation as localization reads it, from declared meanings only.

    Localization refines the ventricular regions from voxels carrying its own
    ventricle label and keeps registered territory off every other labelled
    voxel. Each voxel is therefore translated to one of three values: the
    atlas's ventricle label where the segmentation declares a ventricle or
    intraventricular blood, 1 for any other labelled voxel, and 0 where
    nothing is labelled. A label number is never interpreted by its value,
    so a mask that uses 2 or 3 for other classes is not misread.
    """
    labels = np.asarray(segmentation.labels)
    # The smallest positive value that localization does not read as a
    # ventricle (1 with the default labels, so a binary mask passes unchanged).
    other = next(value for value in (1, 2, 3)
                 if value not in (atlas.ventricle_label, atlas.ivh_label))
    evidence = np.where(labels != 0, other, 0).astype(np.uint8)
    declared = segmentation.ventricle_labels
    if declared:
        evidence[np.isin(labels, declared)] = atlas.ventricle_label
    return evidence


def _run_segmented_case(
    image: Volume,
    segmentation: SegmentationResult,
    *,
    case_id: str,
    dependencies: dict[str, Any],
    artifacts: dict[str, dict[str, str]] | None = None,
    atlas_directory: Path | None = None,
    artifact_directory: Path | None = None,
    geometry: dict[str, Any] | None = None,
) -> tuple[ReviewSession, dict[str, Any]]:
    intensity_check = require_hounsfield_units(image)
    blood = segmentation.mask
    atlas = HybridPatientAtlas(atlas_directory=atlas_directory)
    localization = atlas.localize(image, localization_evidence(segmentation, atlas))
    destination = artifact_directory
    if destination is None and artifacts is not None and "segmentation" in artifacts:
        destination = Path(artifacts["segmentation"]["path"]).parent
    if artifacts is not None and destination is not None:
        destination.mkdir(parents=True, exist_ok=True)
        localization_path = destination / "localization.nii.gz"
        save_nifti(
            Volume(localization.labels.astype("uint8"), localization.affine),
            localization_path,
        )
        artifacts["localization"] = {
            "path": str(localization_path.resolve()),
            "sha256": file_sha256(localization_path),
        }
    qc = localization_qc(localization.labels)
    # Localization labels describe the complete territory denominator. Passing
    # blood-clipped labels here would make every nonempty region look 100% full.
    measurements = measure_regions(blood, localization.labels, image.affine)
    scorer = ProvisionalHijdraScorer()
    proposals: dict[str, int | None] = {}
    proposal_details: dict[str, dict[str, Any]] = {}
    region_by_value = {region.value: region for region in Region}
    availability = localization.metadata.get("region_availability", {})
    region_qc: dict[str, dict[str, Any]] = {}
    for region_id, region_name in HIJDRA_LABELS.items():
        # One region outside the field of view abstains by itself; only a
        # case-scope failure withdraws every region.
        region_valid = qc.case_passed and qc.region_valid.get(region_id, False)
        reason = region_unavailable_reason(
            qc.region_reasons.get(region_id), availability.get(region_name)
        ) if qc.case_passed and not region_valid else None
        region_qc[region_name] = {"valid": region_valid, "reason": reason}
        proposal = scorer.propose(
            region_by_value[region_name],
            territory_fraction=measurements.territory_fraction.get(region_id),
            localization_valid=region_valid,
            measurement_valid=measurements.conserved,
            posterior_fraction=measurements.posterior_fraction.get(region_id),
            unavailable_reason=reason,
        )
        proposals[region_name] = proposal.grade
        proposal_details[region_name] = asdict(proposal)

    dependencies = {
        **dependencies,
        "localization": localization.method,
        "atlas": dict(localization.metadata),
        "scorer": scorer.version,
        "segmentation_backend": segmentation.backend,
        "segmentation_labels": dict(segmentation.metadata),
    }
    session = ReviewSession.from_proposals(proposals, dependencies, case_id=case_id)
    evidence = {
        "schema_version": "1.0",
        "case_id": case_id,
        "artifacts": dict(artifacts or {}),
        "dependencies": dependencies,
        "segmentation": {
            "backend": segmentation.backend,
            "available_labels": list(segmentation.metadata["available_labels"]),
            "blood_labels": list(segmentation.metadata["foreground_labels"]),
            "ventricle_labels": list(segmentation.ventricle_labels),
        },
        "localization": {
            "method": localization.method,
            "provisional": localization.provisional,
            "metadata": dict(localization.metadata),
            "qc": [asdict(check) for check in qc.checks],
            "case_qc_passed": qc.case_passed,
            "region_qc": region_qc,
            "region_availability": dict(availability),
        },
        "geometry": {**(geometry or {}), "grid": classify_grid(image.affine).as_dict()},
        "input_qc": [intensity_check],
        "measurements": asdict(measurements),
        "proposals": proposal_details,
        "limitations": [
            "Regional localization registers a project-derived atlas to the scan and "
            "refines it on the patient image; the regions are not anatomically validated.",
            "Suggested grades come from unvalidated engineering rules.",
            "Every final grade requires explicit physician review.",
        ],
    }
    session.set_artifact_metadata(evidence)
    return session, evidence


def run_segmented_case(
    image: Volume,
    segmentation: SegmentationResult,
    *,
    case_id: str,
    dependencies: dict[str, Any],
    artifacts: dict[str, dict[str, str]] | None = None,
    atlas_directory: Path | None = None,
    artifact_directory: Path | None = None,
    geometry: dict[str, Any] | None = None,
) -> tuple[ReviewSession, dict[str, Any]]:
    """Run the shared downstream stages for an already-produced prediction.

    ``geometry`` is optional caller-recorded input geometry (for example
    :func:`input_geometry`); it is stored in the evidence unchanged.
    """
    return _run_segmented_case(
        image,
        segmentation,
        case_id=case_id,
        dependencies=dependencies,
        artifacts=artifacts,
        atlas_directory=atlas_directory,
        artifact_directory=artifact_directory,
        geometry=geometry,
    )


def region_unavailable_reason(
    qc_reason: str | None, availability: Any = None,
) -> str:
    """Specific reason for one unavailable region: the QC finding plus, when
    localization recorded one, why the region is missing from the scan."""
    reason = qc_reason or "Region localization QC did not pass"
    detail = availability.get("reason") if isinstance(availability, dict) else None
    return f"{reason} ({detail})." if detail else f"{reason}."


def region_validity(
    qc: QCReport, availability: Any = None,
) -> tuple[dict[str, bool], dict[str, str]]:
    """Region-scope QC by region name, as ``estimate_case`` expects it.

    Returns ``(region_valid, region_reasons)``. ``availability`` is the
    recorded ``region_availability`` of the same anatomy, if any; it only
    adds detail to the reasons. Case-scope validity is ``qc.case_passed``.
    """
    recorded = availability if isinstance(availability, dict) else {}
    valid: dict[str, bool] = {}
    reasons: dict[str, str] = {}
    for region_id, region_name in HIJDRA_LABELS.items():
        valid[region_name] = bool(qc.region_valid.get(region_id, False))
        if not valid[region_name]:
            reasons[region_name] = region_unavailable_reason(
                qc.region_reasons.get(region_id), recorded.get(region_name)
            )
    return valid, reasons
