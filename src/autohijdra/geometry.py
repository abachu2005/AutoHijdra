"""Voxel-grid geometry: classification, physical grid matching and working grids.

Pure numpy/scipy. Nothing here reads files or depends on SimpleITK.

A *working grid* is an orthogonal voxel grid derived deterministically from a
native grid whose voxel axes are not mutually orthogonal (gantry tilt stores a
sheared affine). Tools that require orthonormal direction cosines, or that
compute morphology in voxel-index space with per-axis spacing, run on the
working grid; label results are mapped back to the native grid by nearest
neighbour. The native affine always remains the single source of truth.

Round-trip guarantee for labels (native -> working -> native, order 0):

* ``identity`` and ``snapped`` grids never resample, so labels are returned
  unchanged (the same array object).
* ``resampled`` grids whose two finest axes are already mutually orthogonal
  (the gantry-tilt case: only the stacking axis is replaced) map every native
  slice onto exactly one working slice by an in-plane translation. The working
  grid is the bounding box of the native volume, so no native voxel is lost and
  the round trip reproduces every native voxel exactly. Half-voxel shifts are
  rounded consistently in both directions (``NEAREST_TIE_NUDGE_VOXELS``).
* For a general shear (the two finest axes are not orthogonal either) nearest
  neighbour is no longer a bijection: a native voxel can read back the value
  of an in-plane neighbour, so single-voxel boundary differences are expected.
"""

from __future__ import annotations

from dataclasses import dataclass
import itertools
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import affine_transform

if TYPE_CHECKING:
    from autohijdra.volume import Volume


#: Largest |cosine| between two voxel axes still treated as orthogonal.
ORTHOGONALITY_ATOL = 1e-6
#: Largest deviation of a direction cosine from a signed world axis that is
#: still treated as axis-aligned (the estimator's historical tolerance).
AXIS_ALIGNMENT_ATOL = 1e-6
#: Two grids match when no corner voxel centre moves by more than this fraction
#: of the smallest voxel spacing.
GRID_MATCH_VOXEL_FRACTION = 0.01
#: A non-orthogonal grid is orthogonalised in place (no resampling) when that
#: moves no corner by more than this fraction of the smallest voxel spacing.
SNAP_VOXEL_FRACTION = 0.05
#: Spacings closer than this (mm) are ties when ordering axes for Gram-Schmidt.
SPACING_TIE_MM = 1e-6

#: Interpolation orders used by the working-grid helpers.
CT_INTERPOLATION_ORDER = 1
LABEL_INTERPOLATION_ORDER = 0

#: Nearest-neighbour sample coordinates are moved by this many voxels, in
#: opposite directions for native->working and working->native, so that an
#: exact half-voxel shift is rounded consistently and the round trip stays exact.
NEAREST_TIE_NUDGE_VOXELS = 1e-6

_BOX_EPSILON = 1e-6


def _affine(affine: Any) -> NDArray[np.float64]:
    matrix = np.asarray(affine, dtype=np.float64)
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        raise ValueError("affine must be a finite 4x4 matrix")
    return matrix


def _shape(shape: Any) -> tuple[int, int, int]:
    values = tuple(int(value) for value in shape)
    if len(values) != 3 or any(value < 1 for value in values):
        raise ValueError("grid shape must be three positive integers")
    return values  # type: ignore[return-value]


def _spacing(matrix: NDArray[np.float64]) -> NDArray[np.float64]:
    with np.errstate(over="ignore", invalid="ignore", under="ignore"):
        spacing = np.linalg.norm(matrix[:3, :3], axis=0)
    if not np.isfinite(spacing).all() or np.any(spacing <= 0):
        raise ValueError("affine geometry is singular or non-finite")
    return spacing


@dataclass(frozen=True, slots=True)
class GridGeometry:
    """Scale-free description of the three voxel axes of an affine."""

    spacing: tuple[float, float, float]
    orthogonality_error: float
    shear_angle_degrees: float
    axis_alignment_error: float
    kind: str

    @property
    def orthogonal(self) -> bool:
        return self.kind != "sheared"

    def as_dict(self) -> dict[str, Any]:
        return {
            "grid_kind": self.kind,
            "spacing_mm": [round(value, 6) for value in self.spacing],
            "shear_angle_degrees": round(self.shear_angle_degrees, 6),
            "orthogonality_error": float(f"{self.orthogonality_error:.6g}"),
            "axis_alignment_error": float(f"{self.axis_alignment_error:.6g}"),
        }


def classify_grid(affine: Any) -> GridGeometry:
    """Classify voxel axes as ``axis_aligned``, ``oblique`` or ``sheared``.

    ``sheared`` means the voxel axes are not mutually orthogonal. A grid that
    is axis-aligned within :data:`AXIS_ALIGNMENT_ATOL` is always reported as
    ``axis_aligned`` so everything previously accepted as such is unchanged.
    """
    matrix = _affine(affine)
    spacing = _spacing(matrix)
    direction = matrix[:3, :3] / spacing
    gram = direction.T @ direction
    cosines = np.abs(gram[np.triu_indices(3, k=1)])
    orthogonality_error = float(cosines.max())
    shear_angle = float(np.degrees(np.arcsin(np.clip(cosines.max(), 0.0, 1.0))))
    dominant = np.argmax(np.abs(direction), axis=0)
    aligned = np.zeros((3, 3))
    aligned[dominant, np.arange(3)] = np.sign(direction[dominant, np.arange(3)])
    axis_alignment_error = float(np.abs(direction - aligned).max())
    if len(set(dominant.tolist())) == 3 and axis_alignment_error <= AXIS_ALIGNMENT_ATOL:
        kind = "axis_aligned"
    elif orthogonality_error <= ORTHOGONALITY_ATOL:
        kind = "oblique"
    else:
        kind = "sheared"
    return GridGeometry(
        spacing=tuple(float(value) for value in spacing),  # type: ignore[arg-type]
        orthogonality_error=orthogonality_error,
        shear_angle_degrees=shear_angle,
        axis_alignment_error=axis_alignment_error,
        kind=kind,
    )


def _corner_indices(shape: tuple[int, int, int]) -> NDArray[np.float64]:
    return np.array(
        list(itertools.product(*((0.0, float(size - 1)) for size in shape))),
        dtype=np.float64,
    )


def corner_displacement_mm(shape: Any, affine_a: Any, affine_b: Any) -> float:
    """Largest distance (mm) between the eight corner voxel centres of a grid
    of ``shape`` placed in the world by ``affine_a`` and by ``affine_b``."""
    corners = _corner_indices(_shape(shape))
    first, second = _affine(affine_a), _affine(affine_b)
    with np.errstate(over="ignore", invalid="ignore"):
        delta = corners @ (first[:3, :3] - second[:3, :3]).T + (first[:3, 3] - second[:3, 3])
        distance = float(np.sqrt(np.sum(delta * delta, axis=1)).max())
    if not np.isfinite(distance):
        raise ValueError("corner displacement is not finite")
    return distance


def quaternion_approximation(affine: Any) -> NDArray[np.float64]:
    """Orthogonal grid that NIfTI quaternion storage keeps of ``affine``.

    A qform cannot encode shear. The NIfTI reference implementation
    (``nifti_mat44_to_quatern``) stores the rotation closest to the unit voxel
    axes (their polar factor) with the axis lengths as spacings and the origin
    unchanged. Software that saves a mask through a quaternion therefore
    writes this grid for a mask drawn on a gantry-tilted image.
    """
    matrix = _affine(affine)
    spacing = _spacing(matrix)
    left, _, right = np.linalg.svd(matrix[:3, :3] / spacing)
    result = matrix.copy()
    result[:3, :3] = (left @ right) * spacing
    return result


#: ``GridMatch.basis`` values.
MATCH_CORNER = "corner_displacement"
MATCH_ELEMENTWISE = "elementwise"
MATCH_QUATERNION = "quaternion_storage_of_sheared_grid"


@dataclass(frozen=True, slots=True)
class GridMatch:
    matched: bool
    displacement_mm: float | None
    tolerance_mm: float | None
    reason: str
    #: Rule that established the match; ``None`` when the grids do not match.
    basis: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "matched": self.matched,
            "displacement_mm": self.displacement_mm,
            "tolerance_mm": self.tolerance_mm,
            "reason": self.reason,
            "basis": self.basis,
        }


def _quaternion_storage_displacement(
    shape: tuple[int, int, int], first: NDArray[np.float64], second: NDArray[np.float64],
) -> float | None:
    """Corner displacement between the orthogonal grid and the quaternion
    approximation of the sheared one, when exactly one of the two is sheared."""
    sheared = [not classify_grid(matrix).orthogonal for matrix in (first, second)]
    if sheared[0] == sheared[1]:
        return None
    tilted, stored = (first, second) if sheared[0] else (second, first)
    return corner_displacement_mm(shape, quaternion_approximation(tilted), stored)


def grids_match(
    shape_a: Any,
    affine_a: Any,
    shape_b: Any,
    affine_b: Any,
    *,
    fraction: float = GRID_MATCH_VOXEL_FRACTION,
) -> GridMatch:
    """Compare two voxel grids physically.

    Grids match when their shapes are equal and no corner voxel centre is
    displaced by more than ``fraction`` of the smallest voxel spacing of
    either grid. A sheared grid also matches the orthogonal grid that
    quaternion storage keeps of it (:func:`quaternion_approximation`), held to
    the same tolerance: both headers then describe one voxel array, and the
    sheared one is the geometry. Nothing is resampled; a mismatch is reported,
    never repaired.
    """
    if not np.isfinite(fraction) or fraction < 0:
        raise ValueError("grid match fraction must be finite and nonnegative")
    first_shape, second_shape = tuple(shape_a), tuple(shape_b)
    if first_shape != second_shape:
        return GridMatch(
            False, None, None, f"grid shapes differ: {first_shape} versus {second_shape}"
        )
    try:
        first, second = _affine(affine_a), _affine(affine_b)
        tolerance = float(fraction * min(_spacing(first).min(), _spacing(second).min()))
        displacement = corner_displacement_mm(first_shape[:3], first, second)
    except ValueError as error:
        return GridMatch(False, None, None, str(error))
    if displacement <= tolerance:
        return GridMatch(
            True, displacement, tolerance,
            f"corner displacement {displacement:.6g} mm is within tolerance {tolerance:.6g} mm",
            MATCH_CORNER,
        )
    try:
        stored = _quaternion_storage_displacement(first_shape[:3], first, second)
    except ValueError:
        stored = None
    if stored is not None and stored <= tolerance:
        return GridMatch(
            True, displacement, tolerance,
            "one header is the quaternion (shear-free) storage of the other's sheared grid: "
            f"residual {stored:.6g} mm is within tolerance {tolerance:.6g} mm",
            MATCH_QUATERNION,
        )
    return GridMatch(
        False, displacement, tolerance,
        f"corner displacement {displacement:.6g} mm exceeds tolerance {tolerance:.6g} mm",
    )


@dataclass(frozen=True, eq=False)
class WorkingGrid:
    """Native grid plus the orthogonal grid computations run on.

    ``mode`` is ``identity`` (native grid already orthogonal; the working grid
    *is* the native grid), ``snapped`` (orthogonalised affine, same voxels, no
    resampling) or ``resampled`` (orthogonal bounding grid; data is resampled).
    Working voxel axis ``i`` corresponds to native voxel axis ``i``.
    """

    native_shape: tuple[int, int, int]
    native_affine: NDArray[np.float64]
    working_shape: tuple[int, int, int]
    working_affine: NDArray[np.float64]
    mode: str
    kind: str
    shear_angle_degrees: float
    #: Largest corner movement (mm) caused by orthogonalising the native affine
    #: in place. Zero for ``identity``.
    corner_displacement_mm: float
    #: Gram-Schmidt order: (kept axis, orthogonalised axis, replaced axis).
    axis_order: tuple[int, int, int]
    #: True when only the last axis in ``axis_order`` changed direction, so
    #: every native slice along it maps onto exactly one working slice.
    slice_preserving: bool

    @property
    def native_spacing(self) -> NDArray[np.float64]:
        return np.linalg.norm(self.native_affine[:3, :3], axis=0)

    @property
    def working_spacing(self) -> NDArray[np.float64]:
        return np.linalg.norm(self.working_affine[:3, :3], axis=0)

    @property
    def resampled(self) -> bool:
        return self.mode == "resampled"

    def provenance(self) -> dict[str, Any]:
        """JSON-serialisable record of the conversion."""
        def rounded(matrix: NDArray[np.float64]) -> list[list[float]]:
            return [[round(float(value), 6) for value in row] for row in matrix]

        return {
            "mode": self.mode,
            "grid_kind": self.kind,
            "shear_angle_degrees": round(self.shear_angle_degrees, 6),
            "corner_displacement_mm": round(self.corner_displacement_mm, 6),
            "native_shape": list(self.native_shape),
            "native_affine": rounded(self.native_affine),
            "native_spacing_mm": [round(float(v), 6) for v in self.native_spacing],
            "working_shape": list(self.working_shape),
            "working_affine": rounded(self.working_affine),
            "working_spacing_mm": [round(float(v), 6) for v in self.working_spacing],
            "axis_order": list(self.axis_order),
            "slice_preserving": self.slice_preserving,
            "resampled": self.resampled,
            "interpolation": {
                "ct_to_working_order": CT_INTERPOLATION_ORDER,
                "labels_to_working_order": LABEL_INTERPOLATION_ORDER,
                "labels_to_native_order": LABEL_INTERPOLATION_ORDER,
                "ct_padding": "volume minimum",
                "label_padding": 0,
            },
            "snap_voxel_fraction": SNAP_VOXEL_FRACTION,
            "orthogonality_atol": ORTHOGONALITY_ATOL,
        }


def _frozen(matrix: NDArray[np.float64]) -> NDArray[np.float64]:
    result = np.array(matrix, dtype=np.float64, copy=True)
    result.setflags(write=False)
    return result


def working_grid(shape: Any, affine: Any) -> WorkingGrid:
    """Derive the orthogonal working grid of a native grid by Gram-Schmidt.

    Axes are ordered by (spacing ascending, voxel count descending, axis index
    ascending). The first keeps its direction and length exactly, the second
    is orthogonalised against it, and the third is replaced by the unit normal
    of the first two, oriented along the original third axis. Each working
    spacing is the projection of the native axis on its working direction, so
    for gantry tilt the acquired slices stay intact and only their stacking
    axis becomes the slice normal.
    """
    native_shape = _shape(shape)
    native = _affine(affine)
    geometry = classify_grid(native)
    spacing = np.asarray(geometry.spacing)
    order = tuple(sorted(
        range(3),
        key=lambda axis: (round(spacing[axis] / SPACING_TIE_MM), -native_shape[axis], axis),
    ))
    if geometry.orthogonal:
        frozen = _frozen(native)
        return WorkingGrid(
            native_shape=native_shape, native_affine=frozen,
            working_shape=native_shape, working_affine=frozen,
            mode="identity", kind=geometry.kind,
            shear_angle_degrees=geometry.shear_angle_degrees,
            corner_displacement_mm=0.0, axis_order=order,  # type: ignore[arg-type]
            slice_preserving=True,
        )
    first, second, third = order
    columns = native[:3, :3]
    unit_first = columns[:, first] / spacing[first]
    residual = columns[:, second] - np.dot(columns[:, second], unit_first) * unit_first
    second_spacing = float(np.linalg.norm(residual))
    if not np.isfinite(second_spacing) or second_spacing <= 1e-12 * spacing[second]:
        raise ValueError("affine geometry is singular or non-finite")
    unit_second = residual / second_spacing
    normal = np.cross(unit_first, unit_second)
    normal /= np.linalg.norm(normal)
    third_spacing = float(np.dot(columns[:, third], normal))
    if third_spacing < 0:
        normal, third_spacing = -normal, -third_spacing
    if not np.isfinite(third_spacing) or third_spacing <= 1e-12 * spacing[third]:
        raise ValueError("affine geometry is singular or non-finite")
    orthogonal = native.copy()
    orthogonal[:3, second] = unit_second * second_spacing
    orthogonal[:3, third] = normal * third_spacing
    in_plane_cosine = abs(float(np.dot(columns[:, second], unit_first))) / spacing[second]
    slice_preserving = bool(in_plane_cosine <= ORTHOGONALITY_ATOL)
    displacement = corner_displacement_mm(native_shape, native, orthogonal)
    working_spacing = np.linalg.norm(orthogonal[:3, :3], axis=0)
    if displacement <= SNAP_VOXEL_FRACTION * float(min(spacing.min(), working_spacing.min())):
        return WorkingGrid(
            native_shape=native_shape, native_affine=_frozen(native),
            working_shape=native_shape, working_affine=_frozen(orthogonal),
            mode="snapped", kind=geometry.kind,
            shear_angle_degrees=geometry.shear_angle_degrees,
            corner_displacement_mm=displacement, axis_order=order,  # type: ignore[arg-type]
            slice_preserving=slice_preserving,
        )
    # Bounding box, in working voxel coordinates, of the native corner centres.
    native_to_working = np.linalg.inv(orthogonal) @ native
    corners = _corner_indices(native_shape)
    mapped = corners @ native_to_working[:3, :3].T + native_to_working[:3, 3]
    lower = np.floor(mapped.min(axis=0) + _BOX_EPSILON)
    upper = np.ceil(mapped.max(axis=0) - _BOX_EPSILON)
    working_shape = tuple(int(value) for value in (upper - lower + 1))
    working = orthogonal.copy()
    working[:3, 3] = orthogonal[:3, :3] @ lower + orthogonal[:3, 3]
    return WorkingGrid(
        native_shape=native_shape, native_affine=_frozen(native),
        working_shape=working_shape, working_affine=_frozen(working),  # type: ignore[arg-type]
        mode="resampled", kind=geometry.kind,
        shear_angle_degrees=geometry.shear_angle_degrees,
        corner_displacement_mm=displacement, axis_order=order,  # type: ignore[arg-type]
        slice_preserving=slice_preserving,
    )


def _resample(
    data: Any,
    source_affine: NDArray[np.float64],
    target_affine: NDArray[np.float64],
    target_shape: tuple[int, int, int],
    *,
    order: int,
    cval: float,
    tie_nudge: float = 0.0,
) -> NDArray[Any]:
    """``tie_nudge`` (source voxels) is added to every nearest-neighbour sample
    coordinate so that a centre exactly half way between two voxels resolves
    the same way in both directions of a round trip."""
    if order not in (0, 1):
        raise ValueError("only nearest-neighbour (0) and linear (1) resampling are supported")
    array = np.asarray(data)
    if array.ndim != 3:
        raise ValueError("resampling requires a three-dimensional array")
    boolean = array.dtype == np.bool_
    source = array.view(np.uint8) if boolean else array
    if order == 0 or source.dtype.kind == "f":
        output_dtype = source.dtype
    else:
        # Linear interpolation of integer intensities must not truncate.
        output_dtype = np.dtype(np.float32)
    # Target voxel index -> source voxel index.
    transform = np.linalg.inv(source_affine) @ target_affine
    result = affine_transform(
        source,
        matrix=transform[:3, :3],
        offset=transform[:3, 3] + (tie_nudge if order == 0 else 0.0),
        output_shape=target_shape,
        output=output_dtype,
        order=order,
        # ``grid-constant`` keeps the half voxel beyond each edge voxel centre,
        # so nearest neighbour never drops a boundary voxel.
        mode="grid-constant",
        cval=cval,
        prefilter=False,
    )
    return result.astype(np.bool_) if boolean else result


def to_working(data: Any, grid: WorkingGrid, *, order: int, cval: float = 0) -> NDArray[Any]:
    """Resample a native-grid array onto the working grid.

    ``identity`` and ``snapped`` grids return ``data`` itself. Use ``order=1``
    for CT intensities and ``order=0`` for labels and booleans (dtype kept).
    """
    array = np.asarray(data)
    if array.shape != grid.native_shape:
        raise ValueError(
            f"array shape {array.shape} does not match native grid {grid.native_shape}"
        )
    if not grid.resampled:
        return data  # type: ignore[no-any-return]
    return _resample(
        array, grid.native_affine, grid.working_affine, grid.working_shape,
        order=order, cval=cval, tie_nudge=NEAREST_TIE_NUDGE_VOXELS,
    )


def to_native(data: Any, grid: WorkingGrid, *, order: int = 0, cval: float = 0) -> NDArray[Any]:
    """Map a working-grid array (labels by default) back onto the native grid."""
    array = np.asarray(data)
    if array.shape != grid.working_shape:
        raise ValueError(
            f"array shape {array.shape} does not match working grid {grid.working_shape}"
        )
    if not grid.resampled:
        return data  # type: ignore[no-any-return]
    return _resample(
        array, grid.working_affine, grid.native_affine, grid.native_shape,
        order=order, cval=cval, tie_nudge=-NEAREST_TIE_NUDGE_VOXELS,
    )


def ct_to_working(volume: "Volume", grid: WorkingGrid) -> "Volume":
    """Place a CT volume on the working grid (linear; padded with its minimum).

    ``identity`` returns ``volume`` itself; ``snapped`` shares its voxel data.
    """
    from autohijdra.volume import Volume

    if grid.mode == "identity":
        return volume
    data = np.asarray(volume.data)
    if not grid.resampled:
        return Volume(volume.data, np.array(grid.working_affine, copy=True))
    padding = float(data.min()) if data.size else 0.0
    return Volume(
        to_working(data, grid, order=CT_INTERPOLATION_ORDER, cval=padding),
        np.array(grid.working_affine, copy=True),
    )
