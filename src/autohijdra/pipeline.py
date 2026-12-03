"""Shared end-to-end services used by the CLI and desktop reviewer."""

from __future__ import annotations

from dataclasses import asdict
import hashlib
from pathlib import Path
import threading
from typing import Any

from autohijdra.anatomy import HIJDRA_LABELS, HybridPatientAtlas
from autohijdra.domain import Region
from autohijdra.io import load_nifti
from autohijdra.io import save_nifti
from autohijdra.measurements import measure_regions
from autohijdra.qc import localization_qc
from autohijdra.review import ReviewSession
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


def run_manual_case(
    image_path: Path, *, case_id: str,
) -> tuple[ReviewSession, dict[str, Any]]:
    """Create a CT-backed review with no implied automated measurements."""
    load_nifti(image_path)  # Validate source dimensionality and affine.
    digest = file_sha256(image_path)
    dependencies = {"image_sha256": digest, "mode": "manual_review"}
    session = ReviewSession.from_proposals(
        {region.value: None for region in Region}, dependencies, case_id=case_id)
    evidence = {
        "schema_version": "1.0", "case_id": case_id,
        "artifacts": {"image": {"path": str(image_path.resolve()), "sha256": digest}},
        "dependencies": dependencies, "proposals": {},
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
    atlas_directory: Path | None = None,
    artifact_directory: Path | None = None,
) -> tuple[ReviewSession, dict[str, Any]]:
    """Measure an imported binary/multiclass blood mask on provisional regions."""
    image = load_nifti(image_path)
    mask_volume = load_nifti(mask_path)
    segmentation = ImportedMaskBackend().segment(
        image,
        mask_volume,
        foreground_labels=blood_labels,
    )
    blood = segmentation.mask

    return _run_segmented_case(image, segmentation, case_id=case_id, dependencies={
        "image_sha256": file_sha256(image_path),
        "mask_sha256": file_sha256(mask_path),
    }, artifacts={
        "image": {"path": str(image_path.resolve()), "sha256": file_sha256(image_path)},
        "mask": {"path": str(mask_path.resolve()), "sha256": file_sha256(mask_path)},
    }, atlas_directory=atlas_directory, artifact_directory=artifact_directory)


def run_local_model_case(
    image_path: Path,
    backend: NnUNetBackend,
    *,
    case_id: str,
    artifact_directory: Path | None = None,
    atlas_directory: Path | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[ReviewSession, dict[str, Any]]:
    """Run configured local inference and the shared downstream pipeline."""
    image = load_nifti(image_path)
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
    )


def _run_segmented_case(
    image: Volume,
    segmentation: SegmentationResult,
    *,
    case_id: str,
    dependencies: dict[str, Any],
    artifacts: dict[str, dict[str, str]] | None = None,
    atlas_directory: Path | None = None,
    artifact_directory: Path | None = None,
) -> tuple[ReviewSession, dict[str, Any]]:
    blood = segmentation.mask
    localization = HybridPatientAtlas(atlas_directory=atlas_directory).localize(
        image, segmentation.labels
    )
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
    for region_id, region_name in HIJDRA_LABELS.items():
        proposal = scorer.propose(
            region_by_value[region_name],
            territory_fraction=measurements.territory_fraction.get(region_id),
            localization_valid=qc.passed,
            measurement_valid=measurements.conserved,
            posterior_fraction=measurements.posterior_fraction.get(region_id),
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
        },
        "localization": {
            "method": localization.method,
            "provisional": localization.provisional,
            "metadata": dict(localization.metadata),
            "qc": [asdict(check) for check in qc.checks],
        },
        "measurements": asdict(measurements),
        "proposals": proposal_details,
        "limitations": [
            "Regional localization uses unvalidated normalized territories.",
            "Suggested grades are unvalidated engineering rules.",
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
) -> tuple[ReviewSession, dict[str, Any]]:
    """Run the shared downstream stages for an already-produced prediction."""
    return _run_segmented_case(
        image,
        segmentation,
        case_id=case_id,
        dependencies=dependencies,
        artifacts=artifacts,
        atlas_directory=atlas_directory,
        artifact_directory=artifact_directory,
    )
