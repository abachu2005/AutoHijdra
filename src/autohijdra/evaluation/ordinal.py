from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class OccupancyCutpointModel:
    cutpoints: tuple[float, float, float]
    status: str = "calibrated-development-only"

    def predict(self, values: NDArray[np.float64]) -> NDArray[np.int_]:
        return np.digitize(np.asarray(values, dtype=float), self.cutpoints).astype(int)


def fit_occupancy_cutpoints(
    values: NDArray[np.float64],
    grades: NDArray[np.int_],
) -> OccupancyCutpointModel:
    """Fit monotone adjacent-grade midpoint cutpoints on development data."""
    x = np.asarray(values, dtype=float)
    y = np.asarray(grades, dtype=int)
    if x.ndim != 1 or y.shape != x.shape or x.size == 0:
        raise ValueError("values and grades must be nonempty matching vectors")
    if not np.isfinite(x).all() or np.any((y < 0) | (y > 3)):
        raise ValueError("invalid development observations")
    centers: list[float] = []
    for grade in range(4):
        observed = x[y == grade]
        if observed.size == 0:
            raise ValueError(f"development data has no grade {grade}")
        centers.append(float(np.median(observed)))
    if centers != sorted(centers):
        raise ValueError("feature is not monotone across observed grade medians")
    return OccupancyCutpointModel(
        tuple((centers[index] + centers[index + 1]) / 2 for index in range(3))
    )
