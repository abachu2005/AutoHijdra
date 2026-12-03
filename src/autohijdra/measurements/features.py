"""Measurements computed on the source voxel grid."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


def voxel_volume_ml(affine: NDArray[np.float64]) -> float:
    """Return physical voxel volume from a millimetre affine."""
    matrix = np.asarray(affine, dtype=float)
    if matrix.shape != (4, 4):
        raise ValueError("affine must be 4x4")
    volume = abs(float(np.linalg.det(matrix[:3, :3]))) / 1000.0
    if not np.isfinite(volume) or volume <= 0:
        raise ValueError("affine must define a finite, nonzero voxel volume")
    return volume


@dataclass(frozen=True, slots=True)
class MeasurementSet:
    voxel_volume_ml: float
    total_volume_ml: float
    regional_volume_ml: dict[int, float]
    regional_fraction: dict[int, float]
    territory_volume_ml: dict[int, float]
    territory_fraction: dict[int, float]
    slice_count: dict[int, int]
    superior_inferior_extent_mm: dict[int, float]
    posterior_fraction: dict[int, float]
    foreground_voxels: int
    assigned_voxels: int
    unassigned_voxels: int
    conserved: bool


def measure_regions(
    foreground: NDArray[np.bool_],
    region_labels: NDArray[np.int_],
    affine: NDArray[np.float64],
) -> MeasurementSet:
    """Measure exclusive regional burden and report conservation explicitly."""
    foreground = np.asarray(foreground, dtype=bool)
    labels = np.asarray(region_labels)
    if foreground.shape != labels.shape or foreground.ndim != 3:
        raise ValueError("foreground and region_labels must be matching 3D arrays")
    if np.any(labels < 0):
        raise ValueError("region labels must be nonnegative")
    voxel_ml = voxel_volume_ml(affine)
    ids = sorted(int(value) for value in np.unique(labels[foreground]) if value != 0)
    regional_voxels = {region_id: int(np.count_nonzero(foreground & (labels == region_id))) for region_id in ids}
    foreground_voxels = int(np.count_nonzero(foreground))
    assigned_voxels = sum(regional_voxels.values())
    regional_volume = {region_id: count * voxel_ml for region_id, count in regional_voxels.items()}
    territory_voxels = {
        region_id: int(np.count_nonzero(labels == region_id))
        for region_id in sorted(int(value) for value in np.unique(labels) if value != 0)
    }
    territory_volume = {
        region_id: count * voxel_ml for region_id, count in territory_voxels.items()
    }
    territory_fraction = {
        region_id: regional_voxels.get(region_id, 0) / count if count else 0.0
        for region_id, count in territory_voxels.items()
    }
    slice_count: dict[int, int] = {}
    extent: dict[int, float] = {}
    posterior_fraction: dict[int, float] = {}
    affine = np.asarray(affine, dtype=float)
    for region_id in territory_voxels:
        regional = foreground & (labels == region_id)
        occupied = np.argwhere(regional)
        slice_count[region_id] = int(np.unique(occupied[:, 2]).size) if occupied.size else 0
        if occupied.size:
            world = occupied @ affine[:3, :3].T + affine[:3, 3]
            voxel_si_footprint = float(np.sum(np.abs(affine[2, :3])))
            extent[region_id] = float(np.ptp(world[:, 2]) + voxel_si_footprint)
        else:
            extent[region_id] = 0.0
        count = int(np.count_nonzero(regional))
        territory_points = np.argwhere(labels == region_id)
        if count and territory_points.size:
            territory_world_y = (
                territory_points @ affine[:3, :3].T + affine[:3, 3]
            )[:, 1]
            midpoint_y = float((territory_world_y.min() + territory_world_y.max()) / 2)
            posterior_fraction[region_id] = float(np.count_nonzero(world[:, 1] < midpoint_y)) / count
        else:
            posterior_fraction[region_id] = 0.0
    denominator = foreground_voxels or 1
    return MeasurementSet(
        voxel_volume_ml=voxel_ml,
        total_volume_ml=foreground_voxels * voxel_ml,
        regional_volume_ml=regional_volume,
        regional_fraction={region_id: count / denominator for region_id, count in regional_voxels.items()},
        territory_volume_ml=territory_volume,
        territory_fraction=territory_fraction,
        slice_count=slice_count,
        superior_inferior_extent_mm=extent,
        posterior_fraction=posterior_fraction,
        foreground_voxels=foreground_voxels,
        assigned_voxels=assigned_voxels,
        unassigned_voxels=foreground_voxels - assigned_voxels,
        conserved=(assigned_voxels + (foreground_voxels - assigned_voxels))
        == foreground_voxels,
    )
