"""Explicit, artifact-bound activation of unvalidated research estimates.

Estimates change proposals, never physician decisions. The strict evidence and
any finalized revisions remain available for audit.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np

from autohijdra.domain import Region
from autohijdra.io import load_nifti
from autohijdra.pipeline import (
    evidence_header_policy,
    region_validity,
    verify_evidence_artifacts,
)
from autohijdra.qc import case_checks_passed, localization_qc
from autohijdra.review import ReviewSession, ReviewStatus

if TYPE_CHECKING:
    from autohijdra.scoring.estimates import EstimateConfig


def _estimate_dependency(estimates: dict[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(estimates, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        "result_sha256": hashlib.sha256(encoded.encode()).hexdigest(),
        **{key: deepcopy(value) for key, value in estimates.items()
           if key not in {"regions", "totals", "limitations"}},
    }


def verify_estimate_provenance(document: dict[str, Any]) -> None:
    """Reject a saved estimate whose bound evidence/dependency was changed."""
    evidence = json.loads(json.dumps(document.get("evidence", {}), allow_nan=False))
    estimates = evidence.get("estimates")
    if estimates is None:
        if "estimates" in evidence.get("dependencies", {}):
            raise ValueError("estimate dependency has no estimate evidence")
        return
    session = ReviewSession.from_dict(document)
    if session.artifact_metadata != evidence:
        raise ValueError("case evidence does not match bound review artifacts")
    if "strict_proposals" not in evidence:
        raise ValueError("estimates have no preserved strict proposals")
    if evidence.get("dependencies", {}).get("estimates") != _estimate_dependency(estimates):
        raise ValueError("estimate provenance checksum mismatch")
    for region in Region:
        if session.regions[region.value].proposed_grade != estimates["regions"][region.value]["grade"]:
            raise ValueError("active proposal does not match estimate evidence")


def apply_estimates(
    document: dict[str, Any], *, config: EstimateConfig | None = None
) -> dict[str, Any]:
    """Return a new estimate-enabled document; caller must explicitly persist it.

    All file-backed inputs must be present, checksum-verified and on the CT grid.
    Import the optional scorer only at invocation so strict review still works
    without it. Never use a previous estimate as a strict scorer input.
    """
    result = deepcopy(document)
    evidence = result["evidence"] = json.loads(json.dumps(result["evidence"], allow_nan=False))
    verify_evidence_artifacts(evidence)
    session = ReviewSession.from_dict(result)
    if session.artifact_metadata != evidence:
        raise ValueError("case evidence does not match bound review artifacts")
    verify_estimate_provenance(result)
    artifacts = evidence["artifacts"]
    blood_key = "mask" if "mask" in artifacts else "segmentation"
    if any(name not in artifacts for name in ("image", blood_key, "localization")):
        raise ValueError("research estimates require image, blood mask and localization artifacts")
    # Resolve header geometry exactly as when the case was created.
    policy = evidence_header_policy(evidence)
    image = load_nifti(Path(artifacts["image"]["path"]), header_policy=policy)
    mask = load_nifti(Path(artifacts[blood_key]["path"]), header_policy=policy)
    territories = load_nifti(Path(artifacts["localization"]["path"]), header_policy=policy)
    image.validate_mask(mask)
    image.validate_mask(territories)
    if not np.isfinite(mask.data).all() or not np.equal(mask.data, np.floor(mask.data)).all():
        raise ValueError("blood mask must contain finite integer labels")
    if not np.isin(territories.data, range(15)).all():
        raise ValueError("anatomical labels must be integers 0 through 14")
    blood_labels = evidence.get("segmentation", {}).get("blood_labels")
    if blood_labels is None:
        if not np.isin(mask.data, [0, 1]).all():
            raise ValueError("multiclass segmentation requires explicit blood_labels metadata")
        blood_labels = [1]
    if (
        not isinstance(blood_labels, (list, tuple)) or not blood_labels
        or any(type(label) is not int or label <= 0 for label in blood_labels)
    ):
        raise ValueError("blood_labels must specify positive integer labels")
    strict = deepcopy(evidence.get("strict_proposals", evidence.get("proposals", {})))
    if set(strict) != {region.value for region in Region}:
        raise ValueError("research estimates require strict proposals for all 14 regions")
    localization = evidence.get("localization", {})
    checks = localization.get("qc", [])
    qc = localization_qc(territories.data)
    # Case-scope failures withdraw every region. Checks saved before scopes
    # existed have no ``scope`` and keep gating the whole case.
    localization_valid = qc.case_passed and case_checks_passed(checks)
    region_valid, region_reasons = region_validity(
        qc, localization.get("region_availability"))

    from autohijdra.scoring.estimates import estimate_case

    estimates = estimate_case(
        image, np.isin(mask.data, blood_labels), territories.data.astype(np.uint8), strict,
        localization_valid=localization_valid, region_valid=region_valid,
        region_reasons=region_reasons, config=config,
    )
    if estimates.get("status") != "research_unvalidated":
        raise ValueError("estimate scorer must declare research_unvalidated status")
    for region in Region:
        grade = estimates["regions"][region.value]["grade"]
        if grade is not None and (type(grade) is not int or not 0 <= grade <= 3):
            raise ValueError("estimate grades must be integers 0 through 3 or unknown")
    dependency = _estimate_dependency(estimates)
    result.setdefault("evidence_history", []).append(deepcopy(evidence))
    evidence["strict_proposals"] = strict
    evidence["estimates"] = deepcopy(estimates)
    evidence["proposals"] = deepcopy(estimates["regions"])
    evidence.setdefault("dependencies", {})["estimates"] = dependency
    session.update_dependencies({
        "previous_dependency": session.dependency_fingerprint,
        "evidence_dependencies": evidence["dependencies"],
    })
    session.set_artifact_metadata(evidence)
    for name, review in session.regions.items():
        grade = estimates["regions"][name]["grade"]
        review.proposed_grade = grade
        if review.status is ReviewStatus.ACCEPTED and review.reviewed_grade != grade:
            session._record("proposal_replaced_requires_review", {
                "region_id": name, "previous_reviewed_grade": review.reviewed_grade,
                "new_proposed_grade": grade,
            })
            review.status = ReviewStatus.PENDING
            review.reviewed_grade = None
            review.reviewed_dependency_fingerprint = None
    session._undo.clear()
    session._redo.clear()
    session._record("research_estimates_generated", dependency)
    result.update(session.to_dict())
    return result
