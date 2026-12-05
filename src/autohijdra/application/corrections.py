"""Versioned, source-grid mask corrections for research review.

No reference labels enter this path. Corrections are user supplied, not clinical
validation. The caller persists the returned document using the case store.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np

from autohijdra.anatomy import HIJDRA_LABELS
from autohijdra.domain import Region
from autohijdra.io import load_nifti, save_nifti
from autohijdra.measurements import measure_regions
from autohijdra.pipeline import (
    evidence_header_policy,
    file_sha256,
    region_unavailable_reason,
    verify_evidence_artifacts,
)
from autohijdra.qc import localization_qc
from autohijdra.review import ReviewSession, ReviewStatus
from autohijdra.scoring import ProvisionalHijdraScorer
from autohijdra.volume import Volume


#: Largest |cosine| between two in-plane voxel axes still painted as a disk.
PLANE_ORTHOGONALITY_ATOL = 1e-5


class MaskEditor:
    """Bounded sparse undo history; brush coordinates are SOURCE voxel indices."""

    def __init__(self, data: np.ndarray, affine: np.ndarray, *, max_label: int = 1,
                 history_bytes: int = 64 * 1024 * 1024):
        volume = Volume(np.asarray(data), affine)
        if not np.isfinite(data).all() or not np.isin(data, range(max_label + 1)).all():
            raise ValueError("mask contains invalid labels")
        # A planar brush on the plane of constant voxel ``axis`` is a physical
        # disk whenever the two in-plane voxel axes are orthogonal to each
        # other. Gantry tilt shears only the stacking axis, so the acquired
        # slices stay editable; a plane that is itself sheared is refused.
        axes = volume.affine[:3, :3]
        self.spacing = np.linalg.norm(axes, axis=0)
        directions = axes / self.spacing
        gram = directions.T @ directions
        self.editable_axes = tuple(
            axis for axis in range(3)
            if abs(float(gram[tuple(i for i in range(3) if i != axis)])) <= PLANE_ORTHOGONALITY_ATOL
        )
        if not self.editable_axes:
            raise ValueError(
                "sheared geometry is not supported for editing: no voxel plane has "
                "orthogonal in-plane axes"
            )
        self.data = np.array(data, dtype=np.uint8, copy=True)
        self.affine = volume.affine.copy()
        self.max_label = max_label
        self.history_bytes = history_bytes
        self._undo: list[tuple[np.ndarray, np.ndarray, int]] = []
        self._redo: list[tuple[np.ndarray, np.ndarray, int]] = []

    def paint(self, center: tuple[float, float, float], *, axis: int,
              radius_mm: float, label: int) -> int:
        if axis not in (0, 1, 2) or type(label) is not int or not 0 <= label <= self.max_label:
            raise ValueError("invalid plane or label")
        if axis not in self.editable_axes:
            raise ValueError(
                f"the plane of constant voxel axis {axis} is sheared (its in-plane axes are "
                "not orthogonal); paint on a plane with orthogonal axes, such as the "
                f"acquired slices (editable axes: {list(self.editable_axes)})"
            )
        if not np.isfinite(radius_mm) or radius_mm <= 0:
            raise ValueError("brush radius must be positive")
        point = np.asarray(center, dtype=float)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError("invalid brush center")
        index = int(round(point[axis]))
        if not 0 <= index < self.data.shape[axis]:
            raise ValueError("slice outside volume")
        other = [i for i in range(3) if i != axis]
        ranges = [
            np.arange(max(0, int(np.floor(point[i] - radius_mm / self.spacing[i]))),
                      min(self.data.shape[i], int(np.ceil(point[i] + radius_mm / self.spacing[i])) + 1))
            for i in other
        ]
        a, b = np.meshgrid(*ranges, indexing="ij")
        inside = ((a - point[other[0]]) * self.spacing[other[0]]) ** 2
        inside += ((b - point[other[1]]) * self.spacing[other[1]]) ** 2
        keep = inside <= radius_mm ** 2
        coordinates = [None, None, None]
        coordinates[axis] = np.full(np.count_nonzero(keep), index, dtype=int)
        coordinates[other[0]], coordinates[other[1]] = a[keep], b[keep]
        indices = np.ravel_multi_index(tuple(coordinates), self.data.shape)
        indices = indices[self.data.ravel()[indices] != label]
        if not indices.size:
            return 0
        old = self.data.ravel()[indices].copy()
        if indices.nbytes + old.nbytes > self.history_bytes:
            raise ValueError("stroke exceeds undo memory budget; reduce brush size")
        self._undo.append((indices, old, label))
        self._redo.clear()
        while sum(i.nbytes + v.nbytes for i, v, _ in self._undo) > self.history_bytes:
            self._undo.pop(0)
        self.data.ravel()[indices] = label
        return int(indices.size)

    def undo(self) -> bool:
        if not self._undo:
            return False
        indices, old, label = self._undo.pop()
        self.data.ravel()[indices] = old
        self._redo.append((indices, old, label))
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        indices, old, label = self._redo.pop()
        self.data.ravel()[indices] = label
        self._undo.append((indices, old, label))
        return True


def apply_corrections(document: dict[str, Any], blood: Volume,
                      regions: Volume | None, output_directory: Path) -> dict[str, Any]:
    """Return a new document with immutable mask artifacts and stale review.

    Original artifacts and finalized revisions are preserved. Output files can
    remain orphaned on a failed case save, but never overwrite prior evidence.
    """
    result = deepcopy(document)
    evidence = result["evidence"]
    verify_evidence_artifacts(evidence)
    policy = evidence_header_policy(evidence)
    image = load_nifti(Path(evidence["artifacts"]["image"]["path"]), header_policy=policy)
    image.validate_mask(blood)
    if not np.isin(blood.data, [0, 1]).all():
        raise ValueError("corrected blood must be binary")
    regions_supplied = regions is not None
    if regions is not None:
        image.validate_mask(regions)
        if not np.isin(regions.data, range(15)).all():
            raise ValueError("anatomical labels must be integers 0 through 14")
        if "localization" not in evidence["artifacts"]:
            raise ValueError("cannot invent anatomical regions for a manual-only case")
    elif "localization" in evidence["artifacts"]:
        regions = load_nifti(
            Path(evidence["artifacts"]["localization"]["path"]), header_policy=policy
        )
        image.validate_mask(regions)

    destination = Path(output_directory) / f"correction-{uuid4().hex}"
    destination.mkdir(parents=True, exist_ok=False)
    result.setdefault("evidence_history", []).append(deepcopy(evidence))
    artifacts = evidence["artifacts"]
    for key in ("mask", "segmentation"):
        artifacts.pop(key, None)
    for name, volume in (("mask", blood), ("localization", regions)):
        if volume is None:
            continue
        path = destination / f"{name}.nii.gz"
        save_nifti(Volume(volume.data.astype(np.uint8), volume.affine), path)
        artifacts[name] = {"path": str(path.resolve()), "sha256": file_sha256(path)}
    scorer = ProvisionalHijdraScorer()
    proposals: dict[str, int | None] = {r.value: None for r in Region}
    details: dict[str, Any] = {}
    if regions is not None:
        measurements = measure_regions(blood.data.astype(bool), regions.data, image.affine)
        qc = localization_qc(regions.data)
        # Registration-time availability (why a region is missing) still
        # describes territories the reviewer did not edit.
        recorded = (
            {} if regions_supplied
            else evidence.get("localization", {}).get("region_availability") or {}
        )
        region_qc: dict[str, dict[str, Any]] = {}
        for label, name in HIJDRA_LABELS.items():
            # A region the reviewer left empty abstains alone, as in the pipeline.
            valid = qc.case_passed and qc.region_valid.get(label, False)
            reason = (
                region_unavailable_reason(qc.region_reasons.get(label), recorded.get(name))
                if qc.case_passed and not valid else None
            )
            region_qc[name] = {"valid": valid, "reason": reason}
            proposal = scorer.propose(
                Region(name), territory_fraction=measurements.territory_fraction.get(label),
                localization_valid=valid, measurement_valid=measurements.conserved,
                posterior_fraction=measurements.posterior_fraction.get(label),
                unavailable_reason=reason)
            proposals[name] = proposal.grade
            details[name] = asdict(proposal)
        evidence["measurements"] = asdict(measurements)
        evidence["localization"] = {
            **evidence.get("localization", {}), "method": "reviewer_corrected_territories",
            "provisional": True, "qc": [asdict(c) for c in qc.checks],
            "case_qc_passed": qc.case_passed, "region_qc": region_qc}
        if regions_supplied:
            # Registration-time availability no longer describes edited territories.
            evidence["localization"].pop("region_availability", None)
    else:
        evidence.pop("measurements", None)
    # Corrections produce fresh strict proposals. Prior heuristic estimates
    # remain only in evidence_history/finalized revisions, never as live totals.
    estimates_disabled = evidence.pop("estimates", None) is not None
    evidence.pop("strict_proposals", None)
    evidence.get("dependencies", {}).pop("estimates", None)
    evidence["proposals"] = details
    evidence["segmentation"] = {"backend": "reviewer_corrected", "blood_labels": [1],
                                "available_labels": [0, 1]}
    dependencies = {
        **evidence.get("dependencies", {}),
        "correction_id": destination.name,
        "corrected_artifacts": deepcopy(artifacts), "scorer": scorer.version}
    evidence["dependencies"] = dependencies
    session = ReviewSession.from_dict(result)
    session.update_dependencies(dependencies)
    session.set_artifact_metadata(evidence)
    for name, grade in proposals.items():
        region = session.regions[name]
        region.proposed_grade = grade
        # An accepted old proposal cannot be labeled acceptance of a changed
        # proposal. Its original decision is retained in audit/revisions.
        if region.status is ReviewStatus.ACCEPTED and region.reviewed_grade != grade:
            session._record("proposal_replaced_requires_review", {
                "region_id": name, "previous_reviewed_grade": region.reviewed_grade,
                "new_proposed_grade": grade})
            region.status = ReviewStatus.PENDING
            region.reviewed_grade = None
            region.reviewed_dependency_fingerprint = None
    # Dependency undo alone cannot restore the matching masks, so do not expose
    # grade-history undo across this artifact transaction.
    session._undo.clear()
    session._redo.clear()
    if estimates_disabled:
        session._record("research_estimates_invalidated", {
            "reason": "Mask corrections require explicit estimate regeneration."})
    session._record("masks_corrected", {"correction_id": destination.name,
                                       "artifacts": deepcopy(artifacts)})
    result.update(session.to_dict())
    # Return the same JSON representation that reopening the case will use
    # (measurement/QC label-map keys are serialized as strings).
    result["evidence"] = session.artifact_metadata
    return result
