"""Simple composable QC records."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class QCCheck:
    name: str
    passed: bool
    message: str
    details: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class QCReport:
    checks: tuple[QCCheck, ...]

    @property
    def passed(self) -> bool:
        return bool(self.checks) and all(check.passed for check in self.checks)

    @property
    def failures(self) -> tuple[QCCheck, ...]:
        return tuple(check for check in self.checks if not check.passed)


def localization_qc(
    labels: NDArray[np.int_],
    *,
    expected_ids: tuple[int, ...] = tuple(range(1, 15)),
    max_region_fraction: float = 0.20,
) -> QCReport:
    """Geometry-only checks that do not claim anatomical correctness."""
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
        return QCReport(tuple(checks))
    present = set(int(value) for value in np.unique(array) if value)
    expected = set(expected_ids)
    checks.append(
        QCCheck(
            "expected_regions_present",
            present == expected,
            "Every provisional region must be present exactly by ID.",
            {"missing": sorted(expected - present), "unexpected": sorted(present - expected)},
        )
    )
    total = array.size
    fractions = {
        region_id: float(np.count_nonzero(array == region_id)) / total
        for region_id in expected_ids
    }
    checks.append(
        QCCheck(
            "region_volume_bounds",
            all(0 < fraction <= max_region_fraction for fraction in fractions.values()),
            "Each normalized territory must be nonempty and bounded.",
            {"fractions": fractions, "maximum": max_region_fraction},
        )
    )
    return QCReport(tuple(checks))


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
