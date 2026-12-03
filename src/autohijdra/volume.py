"""In-memory medical image volume with explicit spatial geometry."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt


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

    def validate_mask(self, mask: "Volume", *, atol: float = 1e-5) -> None:
        if mask.shape != self.shape:
            raise ValueError(f"mask shape {mask.shape} does not match image {self.shape}")
        if not np.allclose(mask.affine, self.affine, atol=atol, rtol=0):
            raise ValueError("mask affine does not match image geometry")
