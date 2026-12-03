"""Mutually exclusive region ownership with explicit QC."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True, slots=True)
class RegionAssignment:
    labels: NDArray[np.int_]
    region_ids: tuple[int, ...]
    overlap_voxels: int
    unassigned_foreground_voxels: int

    @property
    def passes_qc(self) -> bool:
        return self.overlap_voxels == 0 and self.unassigned_foreground_voxels == 0


def assign_regions(
    foreground: NDArray[np.bool_],
    region_masks: Mapping[int, NDArray[np.bool_]],
    *,
    precedence: tuple[int, ...] | None = None,
) -> RegionAssignment:
    """Assign each foreground voxel to at most one region.

    Overlap is measured before deterministic precedence resolves ownership.
    """
    foreground = np.asarray(foreground, dtype=bool)
    order = precedence or tuple(sorted(region_masks))
    if set(order) != set(region_masks) or len(order) != len(set(order)) or 0 in order:
        raise ValueError("precedence must contain each nonzero region id exactly once")
    stack: list[NDArray[np.bool_]] = []
    for region_id in order:
        mask = np.asarray(region_masks[region_id], dtype=bool)
        if mask.shape != foreground.shape:
            raise ValueError(f"Region {region_id} shape does not match foreground")
        stack.append(mask & foreground)
    ownership_count = np.sum(np.stack(stack), axis=0) if stack else np.zeros_like(foreground, dtype=int)
    labels = np.zeros(foreground.shape, dtype=int)
    for region_id, mask in zip(order, stack, strict=True):
        labels[(labels == 0) & mask] = region_id
    return RegionAssignment(
        labels=labels,
        region_ids=order,
        overlap_voxels=int(np.count_nonzero(ownership_count > 1)),
        unassigned_foreground_voxels=int(np.count_nonzero(foreground & (labels == 0))),
    )
