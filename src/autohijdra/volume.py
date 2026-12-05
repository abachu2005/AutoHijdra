"""In-memory medical image volume with explicit spatial geometry."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from autohijdra.geometry import (
    GRID_MATCH_VOXEL_FRACTION,
    MATCH_ELEMENTWISE,
    GridMatch,
    grids_match,
)


#: Historical elementwise affine tolerance; still sufficient on its own.
AFFINE_ELEMENTWISE_ATOL = 1e-5


def match_grids(
    shape_a: tuple[int, ...],
    affine_a: npt.NDArray[np.float64],
    shape_b: tuple[int, ...],
    affine_b: npt.NDArray[np.float64],
    *,
    atol: float | None = None,
    fraction: float | None = None,
) -> GridMatch:
    """Grid equality rule shared by every mask/image check.

    Grids match when shapes are equal and EITHER the affines agree elementwise
    within ``atol`` (default 1e-5) OR no corner voxel centre is displaced by
    more than ``fraction`` (default 0.01) of the smallest voxel spacing OR one
    header is the quaternion storage of the other's sheared grid.
    """
    physical = grids_match(
        shape_a, affine_a, shape_b, affine_b,
        fraction=GRID_MATCH_VOXEL_FRACTION if fraction is None else fraction,
    )
    if physical.matched or tuple(shape_a) != tuple(shape_b):
        return physical
    elementwise = AFFINE_ELEMENTWISE_ATOL if atol is None else atol
    if np.allclose(affine_b, affine_a, atol=elementwise, rtol=0):
        return GridMatch(
            True, physical.displacement_mm, physical.tolerance_mm,
            f"affines agree elementwise within {elementwise:g}",
            MATCH_ELEMENTWISE,
        )
    return physical


@dataclass(frozen=True, slots=True)
class Volume:
    data: npt.NDArray[np.generic]
    affine: npt.NDArray[np.float64]

    def __post_init__(self) -> None:
        if self.data.ndim != 3:
            raise ValueError("volume data must be three-dimensional")
        affine = np.asarray(self.affine, dtype=np.float64)
        if affine.shape != (4, 4) or not np.isfinite(affine).all():
            raise ValueError("affine must be a finite 4x4 matrix")
        if abs(float(np.linalg.det(affine[:3, :3]))) < 1e-8:
            raise ValueError("affine geometry is singular")
        object.__setattr__(self, "affine", affine)

    @property
    def shape(self) -> tuple[int, int, int]:
        return self.data.shape

    def validate_mask(
        self, mask: "Volume", *, atol: float | None = None, fraction: float | None = None,
    ) -> GridMatch:
        """Require ``mask`` on this image's grid; the image affine stays authoritative.

        Nothing is resampled: a mismatch beyond tolerance raises. Returns the
        measured :class:`~autohijdra.geometry.GridMatch` for provenance.
        """
        if mask.shape != self.shape:
            raise ValueError(f"mask shape {mask.shape} does not match image {self.shape}")
        match = match_grids(
            self.shape, self.affine, mask.shape, mask.affine, atol=atol, fraction=fraction,
        )
        if not match.matched:
            raise ValueError(f"mask affine does not match image geometry ({match.reason})")
        return match
