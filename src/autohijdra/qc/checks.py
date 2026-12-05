"""Simple composable QC records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping

import numpy as np
from numpy.typing import NDArray


#: A ``case`` check invalidates every region; a ``region`` check invalidates
#: only the regions it lists in ``details["invalid_regions"]``.
CASE_SCOPE = "case"
REGION_SCOPE = "region"
REGION_ABSENT_REASON = "Region is absent from the localized anatomy"
REGION_OVERSIZED_REASON = "Region territory exceeds the volume bound"

#: Top of the 12-bit CT number scale (-1024 to 3071 HU). Metal and scanners
#: with an extended scale exceed it in a few voxels; a scan that exceeds it in
#: a large share of its voxels is not stored in Hounsfield units (typically an
#: unsigned or wrapped export).
CT_SCALE_MAXIMUM_HU = 3071.0
#: Largest share of voxels allowed above the CT scale. No head contains this
#: much metal; the bound is physical and is not fitted to any cohort.
MAX_FRACTION_ABOVE_CT_SCALE = 0.05
#: Largest plausible median of the central third of a head CT. Brain, CSF and
#: blood lie between about 0 and 100 HU; a median this high means the values
#: carry an offset (typically an export without its rescale intercept).
MAX_CENTRAL_MEDIAN_HU = 300.0


@dataclass(frozen=True, slots=True)
class QCCheck:
    name: str
    passed: bool
    message: str
    details: Mapping[str, Any] | None = None
    scope: str = CASE_SCOPE


def case_checks_passed(checks: Iterable[Mapping[str, Any]]) -> bool:
    """Case validity of serialised checks; a missing ``scope`` means ``case``.

    Evidence written before per-region availability has no ``scope`` key, so
    every one of its checks still gates the whole case, as it did then.
    """
    return all(
        check.get("passed") is True
        for check in checks
        if check.get("scope", CASE_SCOPE) != REGION_SCOPE
    )


@dataclass(frozen=True, slots=True)
class QCReport:
    checks: tuple[QCCheck, ...]
    #: Per-region validity from region-scope checks (empty when not evaluated).
    region_valid: Mapping[int, bool] = field(default_factory=dict)
    #: Specific human-readable reason for every invalid region.
    region_reasons: Mapping[int, str] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        """Every check passed, whatever its scope."""
        return bool(self.checks) and all(check.passed for check in self.checks)

    @property
    def case_passed(self) -> bool:
        """Every case-scope check passed; regions may still be individually invalid."""
        return bool(self.checks) and all(
            check.passed for check in self.checks if check.scope != REGION_SCOPE
        )

    @property
    def failures(self) -> tuple[QCCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)


def ct_intensity_qc(data: NDArray[Any]) -> QCCheck:
    """Case-scope check that a CT is plausibly stored in Hounsfield units.

    Blood evidence and atlas registration both read intensities as HU. Only
    the upper end of the scale is tested: padding values far below air are
    common and harmless, and brain-extracted inputs legitimately contain no air.
    """
    array = np.asarray(data)
    if not array.size or not np.isfinite(array).all():
        return QCCheck(
            "ct_intensity_domain", False,
            "CT is empty or contains non-finite intensities.",
        )
    fraction = float(np.count_nonzero(array > CT_SCALE_MAXIMUM_HU)) / array.size
    central = array[tuple(
        slice(size // 3, max(size // 3 + 1, size - size // 3)) for size in array.shape
    )]
    central_median = float(np.median(central))
    advice = " Re-export the scan with its rescale slope and intercept applied."
    if fraction > MAX_FRACTION_ABOVE_CT_SCALE:
        passed, message = False, (
            f"Intensities are not in Hounsfield units: {fraction:.1%} of voxels exceed "
            f"{CT_SCALE_MAXIMUM_HU:.0f} HU (at most {MAX_FRACTION_ABOVE_CT_SCALE:.0%} is "
            "plausible)." + advice
        )
    elif central_median > MAX_CENTRAL_MEDIAN_HU:
        passed, message = False, (
            "Intensities are not in Hounsfield units: the median of the central third of "
            f"the volume is {central_median:.0f} (soft tissue is 0 to 100 HU; at most "
            f"{MAX_CENTRAL_MEDIAN_HU:.0f} is plausible)." + advice
        )
    else:
        passed, message = True, "Intensities are consistent with Hounsfield units."
    return QCCheck(
        "ct_intensity_domain",
        passed,
        message,
        {
            "fraction_above_ct_scale": fraction,
            "ct_scale_maximum_hu": CT_SCALE_MAXIMUM_HU,
            "maximum_fraction": MAX_FRACTION_ABOVE_CT_SCALE,
            "central_third_median": central_median,
            "maximum_central_median_hu": MAX_CENTRAL_MEDIAN_HU,
            "minimum": float(array.min()),
            "maximum": float(array.max()),
        },
    )


def localization_qc(
    labels: NDArray[np.int_],
    *,
    expected_ids: tuple[int, ...] = tuple(range(1, 15)),
    max_region_fraction: float = 0.20,
) -> QCReport:
    """Geometry-only checks that do not claim anatomical correctness.

    Structural checks are case-scope. Presence and size are judged per region,
    so one region outside the field of view does not invalidate the others.
    """
    array = np.asarray(labels)
    checks: list[QCCheck] = [
        QCCheck("three_dimensional", array.ndim == 3, "Label image must be 3D."),
        QCCheck(
            "nonnegative_labels",
            not np.any(array < 0),
            "Label IDs must be nonnegative.",
        ),
    ]
    if array.ndim != 3:
        return QCReport(
            tuple(checks),
            region_valid={region_id: False for region_id in expected_ids},
            region_reasons={
                region_id: "Label image is not three-dimensional" for region_id in expected_ids
            },
        )
    present = set(int(value) for value in np.unique(array) if value)
    expected = set(expected_ids)
    unexpected = sorted(present - expected)
    missing = sorted(expected - present)
    checks.append(
        QCCheck(
            "no_unexpected_labels",
            not unexpected,
            "Only the expected provisional region IDs may appear.",
            {"unexpected": unexpected},
        )
    )
    checks.append(
        QCCheck(
            "expected_regions_present",
            not missing,
            "Every provisional region must be present by ID.",
            {"missing": missing, "invalid_regions": missing},
            REGION_SCOPE,
        )
    )
    total = array.size
    fractions = {
        region_id: float(np.count_nonzero(array == region_id)) / total
        for region_id in expected_ids
    }
    out_of_bounds = sorted(
        region_id for region_id, fraction in fractions.items()
        if not 0 < fraction <= max_region_fraction
    )
    checks.append(
        QCCheck(
            "region_volume_bounds",
            not out_of_bounds,
            "Each normalized territory must be nonempty and bounded.",
            {
                "fractions": fractions,
                "maximum": max_region_fraction,
                "invalid_regions": out_of_bounds,
            },
            REGION_SCOPE,
        )
    )
    reasons: dict[int, str] = {}
    for region_id in expected_ids:
        if region_id in missing:
            reasons[region_id] = REGION_ABSENT_REASON
        elif fractions[region_id] > max_region_fraction:
            reasons[region_id] = (
                f"{REGION_OVERSIZED_REASON} ({fractions[region_id]:.3f} of the volume; "
                f"maximum {max_region_fraction:.3f})"
            )
    return QCReport(
        tuple(checks),
        region_valid={region_id: region_id not in reasons for region_id in expected_ids},
        region_reasons=reasons,
    )


def perturbation_stability(
    reference: NDArray[np.int_],
    perturbed: NDArray[np.int_],
    *,
    minimum_dice: float = 0.75,
) -> QCCheck:
    """Report the worst per-label stability after a small perturbation."""
    left = np.asarray(reference)
    right = np.asarray(perturbed)
    if left.shape != right.shape:
        return QCCheck("perturbation_stability", False, "Perturbed labels changed grid shape.")
    label_ids = sorted(set(int(value) for value in np.unique(left) if value) |
                       set(int(value) for value in np.unique(right) if value))
    per_label: dict[int, float] = {}
    for label_id in label_ids:
        label_left = left == label_id
        label_right = right == label_id
        denominator = int(label_left.sum() + label_right.sum())
        per_label[label_id] = (
            1.0
            if denominator == 0
            else 2 * int(np.count_nonzero(label_left & label_right)) / denominator
        )
    dice = min(per_label.values(), default=1.0)
    return QCCheck(
        "perturbation_stability",
        dice >= minimum_dice,
        "Worst per-region Dice under a small transform perturbation.",
        {"minimum_dice": dice, "per_label_dice": per_label, "required": minimum_dice},
    )
