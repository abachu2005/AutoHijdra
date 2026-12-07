"""Opt-in hybrid estimated Hijdra scores, for research only.

Nothing imports or enables this module automatically. Call :func:`estimate_case`
explicitly, keeping its output separate from source-linked/reviewed scores.
All cutoffs below are UNCALIBRATED engineering choices, not source Hijdra
thresholds. No expert labels or outcome data were used to choose them.

The input masks must already be aligned to ``image``. Bare arrays cannot carry
independent affines, so callers must verify their provenance/alignment upstream.
Morphology is computed in voxel-index space with per-axis spacing, which is
valid on any orthogonal grid: axis-aligned and oblique grids are used as they
are, and a sheared (gantry-tilt) grid is first resampled by nearest neighbour
onto its orthogonal working grid (:mod:`autohijdra.geometry`).
Territories are localization support, NOT measured CSF compartments or filling
denominators. This estimator deliberately does not grade occupancy fractions.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from numbers import Real
from typing import Any, Mapping

import numpy as np
from scipy.ndimage import distance_transform_edt, find_objects

from autohijdra.domain import CISTERN_REGIONS, VENTRICLE_REGIONS, Region
from autohijdra.geometry import to_working, working_grid
from autohijdra.volume import Volume


# v2: oblique and sheared grids are estimated on an orthogonal working grid and
# regions can be individually unavailable. Axis-aligned results are unchanged.
ESTIMATE_VERSION = "hybrid-estimated-hijdra-research-v2"
REGION_QC_REASON = "Localization QC did not pass for this region."
# Compare normalized direction cosines, not platform-dependent argmax ties.
# This covers floating-point roundoff at 45 degrees without rejecting ordinary
# non-tie oblique orientations.
_DIRECTION_TIE_ATOL = 1e-12
# Fail closed if the strict scorer's contract changes. Do not infer eligibility
# from fuzzy reason substrings: missing measurements must never become estimates.
_STRICT_VERSION = "source-linked-hijdra-v2"
_QUALITATIVE_REASONS = {
    "cistern": (
        "Positive cisternal blood requires an explicit small, moderate, or "
        "complete qualitative category."
    ),
    "ventricle": (
        "Positive ventricular blood is not classifiable as sedimentation; "
        "partly versus completely filled requires an explicit category."
    ),
}
_STRICT_REASONS = {
    "No target blood was detected in a valid compartment.": (0,),
    "Source rubric category supplied explicitly; occupancy thirds are not used.": (1, 2, 3),
    "Posterior ventricular sedimentation with less than 25% filling.": (1,),
    "Source rubric ventricular category supplied explicitly.": (2, 3),
}


@dataclass(frozen=True, slots=True)
class EstimateConfig:
    """UNCALIBRATED cutoffs shared across regions, pending blinded calibration.

    Grade 2: thick blood OR (extent AND slice coverage AND peak slice area).
    Grade 3: all four higher cutoffs met. Otherwise positive blood is grade 1.
    The ventricular fallback has a grade-2 floor: its strict abstention already
    excludes the source-linked grade-1 sedimentation decision.

    Thickness is twice the maximum voxel-center EDT distance, with zero padding;
    it is a resolution-dependent *proxy*, not a subvoxel anatomical measurement.
    Increasing blood on fixed anatomy cannot decrease any grading feature.
    """

    thickness_grade2_mm: float = 3.0
    thickness_grade3_mm: float = 6.0
    extent_grade2_mm: float = 10.0
    extent_grade3_mm: float = 20.0
    slice_coverage_grade2: float = 0.25
    slice_coverage_grade3: float = 0.60
    peak_slice_area_grade2_mm2: float = 10.0
    peak_slice_area_grade3_mm2: float = 30.0
    min_region_voxels: int = 8
    min_region_volume_ml: float = 0.01
    max_roi_voxels: int = 8_000_000
    sensitivity_fraction: float = 0.15

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if name in {"min_region_voxels", "max_roi_voxels"}:
                if type(value) is not int or value < 1:
                    raise ValueError(f"{name} must be a positive integer")
            elif isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
                raise ValueError(f"{name} must be finite and numeric")
            elif value <= 0:
                raise ValueError(f"{name} must be positive")
            else:
                # Normalize 3 and 3.0 to identical serialized configurations.
                object.__setattr__(self, name, float(value))
        for lower, upper in (
            ("thickness_grade2_mm", "thickness_grade3_mm"),
            ("extent_grade2_mm", "extent_grade3_mm"),
            ("slice_coverage_grade2", "slice_coverage_grade3"),
            ("peak_slice_area_grade2_mm2", "peak_slice_area_grade3_mm2"),
        ):
            if getattr(self, lower) >= getattr(self, upper):
                raise ValueError(f"{lower} must be smaller than {upper}")
        if self.slice_coverage_grade3 > 1:
            raise ValueError("slice coverage must be at most 1")
        if self.sensitivity_fraction >= 1:
            raise ValueError("sensitivity_fraction must be between 0 and 1")
        if self.max_roi_voxels < self.min_region_voxels:
            raise ValueError("max_roi_voxels must cover min_region_voxels")

    @property
    def config_hash(self) -> str:
        """SHA-256 of canonical JSON containing algorithm version and config."""
        payload = {"version": ESTIMATE_VERSION, "config": asdict(self)}
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _unavailable(reason: str, features: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"grade": None, "method": "unavailable", "reason": reason, "features": features or {}}


@dataclass(frozen=True, slots=True)
class _Grid:
    """Arrays and spacing of the orthogonal grid the morphology runs on."""

    blood: np.ndarray
    territories: np.ndarray
    spacing: np.ndarray
    slice_axis: int


def _geometry(
    image: Volume, blood: np.ndarray, territories: np.ndarray, localization_valid: bool,
) -> tuple[str | None, _Grid | None, dict[str, Any] | None]:
    """Validate inputs and place them on an orthogonal grid.

    Returns (unavailable reason, grid, JSON geometry block).
    """
    if not isinstance(localization_valid, (bool, np.bool_)) or not localization_valid:
        return "Localization QC did not pass.", None, None
    data = np.asarray(image.data)
    if (
        data.ndim != 3 or not data.size
        or not isinstance(blood, np.ndarray) or not isinstance(territories, np.ndarray)
        or blood.shape != data.shape or territories.shape != data.shape
    ):
        return "Image, blood, and territories must be nonempty matching 3D arrays.", None, None
    if data.dtype.kind not in "iuf" or not np.isfinite(data).all():
        return "Image contains non-finite or unsupported values.", None, None
    if blood.dtype != np.bool_:
        return "Blood mask must have boolean dtype; implicit conversion is not allowed.", None, None
    if territories.dtype.kind not in "iu" or np.any(territories > 14) or np.any(territories < 0):
        return "Territories must have integer labels 0 through 14.", None, None
    affine = np.asarray(image.affine, dtype=float)
    if (
        affine.shape != (4, 4) or not np.isfinite(affine).all()
        or not np.allclose(affine[3], [0, 0, 0, 1], atol=1e-8, rtol=0)
    ):
        return "Invalid or non-finite affine geometry.", None, None
    with np.errstate(over="ignore", invalid="ignore", under="ignore"):
        spacing = np.linalg.norm(affine[:3, :3], axis=0)
        voxel_mm3 = float(np.prod(spacing))
    if not np.isfinite(spacing).all() or np.any(spacing <= 0) or not 0 < voxel_mm3 < math.inf:
        return "Affine spacing is singular or non-finite.", None, None
    try:
        grid = working_grid(data.shape, affine)
    except ValueError:
        return "Affine spacing is singular or non-finite.", None, None
    if grid.mode != "identity":
        # Orthogonalised axes: each spacing is the native step projected on
        # its working direction, so their product is still the voxel volume.
        with np.errstate(over="ignore", invalid="ignore", under="ignore"):
            spacing = np.linalg.norm(grid.working_affine[:3, :3], axis=0)
            voxel_mm3 = float(np.prod(spacing))
        if not np.isfinite(spacing).all() or np.any(spacing <= 0) or not 0 < voxel_mm3 < math.inf:
            return "Affine spacing is singular or non-finite.", None, None
    direction = grid.working_affine[:3, :3] / spacing
    absolute_direction = np.abs(direction)
    axes = np.argmax(absolute_direction, axis=0)
    geometry: dict[str, Any] = {
        "grid_kind": grid.kind,
        "mode": grid.mode,
        "shear_angle_degrees": round(grid.shear_angle_degrees, 6),
        "slice_axis": None,
        "working_shape": list(grid.working_shape),
        "working_spacing_mm": [float(value) for value in spacing],
        "label_interpolation_order": 0,
    }
    ordered = np.sort(absolute_direction, axis=0)
    dominant = ordered[-1]
    angle = float(np.degrees(np.arccos(np.clip(dominant.min(), 0.0, 1.0))))
    if np.any(ordered[-1] - ordered[-2] <= _DIRECTION_TIE_ATOL):
        return (
            "Grid is too oblique to identify a slice axis: voxel-axis dominant world "
            "directions are tied within 1e-12 (direction cosines; "
            f"largest angle from a world axis: {angle:.1f} degrees).",
            None, geometry,
        )
    if len(set(axes.tolist())) != 3:
        return (
            "Grid is too oblique to identify a slice axis: two voxel axes share the same "
            f"dominant world axis (largest angle from a world axis: {angle:.1f} degrees).",
            None, geometry,
        )
    # The slice axis is the voxel axis that runs most nearly superior-inferior.
    slice_axis = int(np.argmax(np.abs(direction[2])))
    geometry["slice_axis"] = slice_axis
    if grid.resampled:
        blood = to_working(blood, grid, order=0, cval=0)
        territories = to_working(territories.astype(np.uint8, copy=False), grid, order=0, cval=0)
    return None, _Grid(blood, territories, spacing, slice_axis), geometry


def _morphology(
    regional_blood: np.ndarray, support: np.ndarray, spacing: np.ndarray, slice_axis: int,
) -> dict[str, Any]:
    """Compute on one territory ROI; EDT uses a further blood bounding box."""
    count = int(np.count_nonzero(regional_blood))
    reduce_axes = tuple(axis for axis in range(3) if axis != slice_axis)
    support_slices = np.any(support, axis=reduce_axes)
    blood_per_slice = np.count_nonzero(regional_blood, axis=reduce_axes)
    features: dict[str, Any] = {
        "blood_voxels": count,
        "blood_volume_ml": float(count * np.prod(spacing) / 1000),
        "territory_proxy_slice_count": int(np.count_nonzero(support_slices)),
        "blood_slice_count": int(np.count_nonzero(blood_per_slice)),
        "territory_proxy_slice_coverage": float(
            np.count_nonzero(blood_per_slice) / np.count_nonzero(support_slices)
        ),
        "peak_blood_slice_area_mm2": float(blood_per_slice.max() * np.prod(spacing[list(reduce_axes)])),
        "max_blood_thickness_proxy_mm": 0.0,
        "blood_bbox_extent_mm": 0.0,
        "blood_bbox_spans_mm": [0.0, 0.0, 0.0],
    }
    if count:
        box = find_objects(regional_blood, max_label=1)[0]
        cropped = regional_blood[box]
        distances = distance_transform_edt(np.pad(cropped, 1), sampling=spacing)
        spans = np.asarray(cropped.shape) * spacing
        features.update(
            max_blood_thickness_proxy_mm=float(2 * distances.max()),
            blood_bbox_extent_mm=float(spans.max()),
            blood_bbox_spans_mm=[float(value) for value in spans],
        )
    return features


def _morphology_grade(
    features: dict[str, Any], config: EstimateConfig, ventricular: bool, scale: float = 1.0,
) -> int:
    thickness = features["max_blood_thickness_proxy_mm"]
    extent = features["blood_bbox_extent_mm"]
    coverage = features["territory_proxy_slice_coverage"]
    area = features["peak_blood_slice_area_mm2"]
    moderate = thickness >= config.thickness_grade2_mm * scale or (
        extent >= config.extent_grade2_mm * scale
        and coverage >= min(1.0, config.slice_coverage_grade2 * scale)
        and area >= config.peak_slice_area_grade2_mm2 * scale
    )
    high = (
        thickness >= config.thickness_grade3_mm * scale
        and extent >= config.extent_grade3_mm * scale
        and coverage >= min(1.0, config.slice_coverage_grade3 * scale)
        and area >= config.peak_slice_area_grade3_mm2 * scale
    )
    return 3 if high else (2 if moderate or ventricular else 1)


def estimate_case(
    image: Volume,
    blood: np.ndarray,
    territories: np.ndarray,
    strict_proposals: dict[str, dict[str, Any]],
    *,
    localization_valid: bool,
    region_valid: Mapping[str, bool] | None = None,
    region_reasons: Mapping[str, str] | None = None,
    config: EstimateConfig | None = None,
) -> dict[str, Any]:
    """Return 14 hybrid research slots, never silently replacing missingness.

    ``strict_proposals`` is region-name -> ``asdict(RegionalProposal)`` (JSON
    round-tripped enum strings also work). Labels 1..14 follow ``Region`` order,
    matching ``HIJDRA_LABELS``. Only v2 qualitative abstentions permit fallback.
    Valid strict grades win after global and regional input checks. Unknown,
    malformed, failed-QC or missing strict decisions remain unavailable.

    ``localization_valid`` is the case-level gate: when false every region is
    unavailable. ``region_valid`` (region name -> bool) withdraws individual
    regions: a region mapped to ``False`` is unavailable with its entry in
    ``region_reasons``, and the other regions proceed.

    Returned keys: version, config, config_hash, status, regions, totals,
    estimated_region_count, geometry, limitations. Each region has grade/
    method/reason/features. Totals are null unless every slot in that
    compartment is available.
    ``estimated_region_count`` counts morphology fallbacks, not preserved grades.
    Sensitivity ranges are engineering perturbations, NOT confidence intervals.
    """
    config = EstimateConfig() if config is None else config
    if not isinstance(config, EstimateConfig):
        raise TypeError("config must be an EstimateConfig or None")
    regions: dict[str, dict[str, Any]] = {}
    result: dict[str, Any] = {
        "version": ESTIMATE_VERSION,
        "config": asdict(config),
        "config_hash": config.config_hash,
        "status": "research_unvalidated",
        "regions": regions,
        "totals": {"cistern": None, "ventricle": None, "total": None},
        "estimated_region_count": 0,
        "geometry": None,
        "limitations": [
            "Research only; not clinically validated or suitable for clinical decisions.",
            "UNCALIBRATED engineering cutoffs, not source Hijdra thresholds; no expert labels or outcomes used.",
            "Territories are anatomy-localization proxies, not actual CSF or ventricular filling denominators.",
            "Thickness uses voxel-center EDT; spread uses a bounding box, including gaps. Both depend on resolution and segmentation.",
            "Axis-aligned and oblique grids are used as stored; sheared (gantry-tilt) grids are resampled by nearest neighbour onto an orthogonal working grid first. A grid too oblique to identify a slice axis is unavailable; arrays must already share the image grid.",
            "Array shape checks cannot verify independent mask affines or anatomical correctness; upstream alignment/QC is required.",
            "Small/missing structures and unsupported strict decisions remain unavailable; incomplete totals remain null.",
            "Sensitivity and strict-disagreement flags are diagnostics, not calibrated uncertainty or evidence of reviewer error.",
            "Blinded expert calibration and independent validation are required before clinical interpretation or outcome modeling.",
        ],
    }
    error, grid, result["geometry"] = _geometry(image, blood, territories, localization_valid)
    if error:
        regions.update({region.value: _unavailable(error) for region in Region})
        return result
    assert grid is not None
    # From here on, arrays and spacing describe the orthogonal working grid.
    blood, territories = grid.blood, grid.territories
    spacing, slice_axis = grid.spacing, grid.slice_axis
    voxel_ml = float(np.prod(spacing) / 1000)
    # One label scan, no fourteen full-volume masks or CT copies.
    boxes = find_objects(territories, max_label=14)
    for label, region in enumerate(Region, start=1):
        name = region.value
        if isinstance(region_valid, Mapping) and region_valid.get(name) is False:
            specific = region_reasons.get(name) if isinstance(region_reasons, Mapping) else None
            regions[name] = _unavailable(
                specific if isinstance(specific, str) and specific else REGION_QC_REASON
            )
            continue
        box = boxes[label - 1]
        if box is None:
            regions[name] = _unavailable("Anatomy territory is absent.")
            continue
        roi_shape = tuple(part.stop - part.start for part in box)
        # Include padding in the allocation bound before any EDT is attempted.
        if math.prod(size + 2 for size in roi_shape) > config.max_roi_voxels:
            regions[name] = _unavailable("Territory ROI exceeds the configured computation bound.")
            continue
        support = territories[box] == label
        support_count = int(np.count_nonzero(support))
        features: dict[str, Any] = {
            "territory_proxy_voxels": support_count,
            "territory_proxy_volume_ml": float(support_count * voxel_ml),
        }
        if not math.isfinite(features["territory_proxy_volume_ml"]):
            regions[name] = _unavailable("Non-finite anatomy territory measurements.")
            continue
        if support_count < config.min_region_voxels or support_count * voxel_ml < config.min_region_volume_ml:
            regions[name] = _unavailable("Anatomy territory is too small for estimation.", features)
            continue
        proposal = strict_proposals.get(name) if isinstance(strict_proposals, dict) else None
        if not isinstance(proposal, dict):
            regions[name] = _unavailable("Strict proposal is missing or malformed.", features)
            continue
        if proposal.get("region") != name or proposal.get("ruleset_version") != _STRICT_VERSION:
            regions[name] = _unavailable("Strict proposal region or version is unsupported.", features)
            continue
        grade, status, reason = proposal.get("grade"), proposal.get("status"), proposal.get("reason")
        ventricular = region in VENTRICLE_REGIONS
        eligible = (
            grade is None and status == "abstained"
            and reason == _QUALITATIVE_REASONS["ventricle" if ventricular else "cistern"]
        )
        valid_strict = (
            type(grade) is int and status == "unvalidated"
            and isinstance(reason, str) and grade in _STRICT_REASONS.get(reason, ())
            and (
                grade == 0
                or (ventricular and reason in (
                    "Posterior ventricular sedimentation with less than 25% filling.",
                    "Source rubric ventricular category supplied explicitly.",
                ))
                or (not ventricular and reason ==
                    "Source rubric category supplied explicitly; occupancy thirds are not used.")
            )
        )
        if not eligible and not valid_strict:
            regions[name] = _unavailable(
                "Strict decision is missing, invalid, failed QC, or not an eligible qualitative abstention.",
                features,
            )
            continue
        features.update(_morphology(blood[box] & support, support, spacing, slice_axis))
        if not all(
            math.isfinite(value) for value in features.values() if isinstance(value, (int, float))
        ) or not all(math.isfinite(value) for value in features["blood_bbox_spans_mm"]):
            regions[name] = _unavailable("Non-finite morphology measurements.")
            continue
        positive = features["blood_voxels"] > 0
        if (eligible and not positive) or (valid_strict and (grade > 0) != positive):
            regions[name] = _unavailable("Strict decision conflicts with observed blood presence.", features)
            continue
        candidate = _morphology_grade(features, config, ventricular) if positive else 0
        low = _morphology_grade(features, config, ventricular, 1 - config.sensitivity_fraction) if positive else 0
        high = _morphology_grade(features, config, ventricular, 1 + config.sensitivity_fraction) if positive else 0
        features.update(
            morphology_candidate_grade=candidate,
            sensitivity_grade_range=[min(low, high), max(low, high)],
            threshold_sensitive=low != high,
            strict_morphology_disagreement=bool(valid_strict and grade != candidate),
        )
        if valid_strict:
            regions[name] = {
                "grade": grade, "method": "strict_preserved", "reason": reason, "features": features,
            }
        else:
            regions[name] = {
                "grade": candidate,
                "method": "morphology_estimate",
                "reason": (
                    "Strict qualitative abstention; UNCALIBRATED thickness/extent/slice-coverage/"
                    "peak-area proxy rule. Not a source Hijdra threshold."
                    + (" Ventricular fallback has a grade-2 floor." if ventricular else "")
                ),
                "features": features,
            }
            result["estimated_region_count"] += 1
    for compartment, members in (("cistern", CISTERN_REGIONS), ("ventricle", VENTRICLE_REGIONS)):
        grades = [regions[region.value]["grade"] for region in members]
        if all(grade is not None for grade in grades):
            result["totals"][compartment] = sum(grades)
    totals = result["totals"]
    if totals["cistern"] is not None and totals["ventricle"] is not None:
        totals["total"] = totals["cistern"] + totals["ventricle"]
    return result
