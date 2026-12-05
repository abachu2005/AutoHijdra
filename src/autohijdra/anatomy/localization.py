"""Provisional atlas localization primitives.

These utilities establish geometric plumbing only. They are not an anatomical
validation of an atlas, registration method, or clinical region protocol.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
import itertools
import json
import os
from pathlib import Path
import threading
from typing import Any, Iterator, Mapping, Protocol

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import (
    affine_transform,
    binary_fill_holes,
    distance_transform_edt,
    label as label_components,
)

from autohijdra.geometry import to_native, to_working, working_grid
from autohijdra.io import load_nifti
from autohijdra.runtime import array_and_affine, sha256_file

#: Atlas label IDs of the four ventricular regions.
VENTRICLE_LABEL_IDS = (11, 12, 13, 14)
#: Registration is unusable (the case fails) when fewer regions than this have
#: any voxel inside the scan grid. Regions beyond that abstain individually.
MIN_REGIONS_FOR_USABLE_REGISTRATION = 1
#: How far beyond the scan grid (mm, every side) a registered region is
#: searched for when measuring field-of-view coverage.
FOV_SEARCH_PADDING_MM = 150.0
#: Approximate sample spacing (mm) of the coverage search grid.
FOV_SAMPLE_SPACING_MM = 2.0
REASON_OUTSIDE_FOV = "outside the scan field of view"
REASON_NOT_FOUND = "not found near the scan after registration"
REASON_OCCUPIED_BY_VENTRICLE = (
    "registered territory is entirely occupied by the segmented ventricles"
)
#: A voxel the model segmented as ventricle (or intraventricular blood) takes
#: the label of the nearest registered atlas ventricle only within this
#: physical distance (mm) of it. In marked hydrocephalus (Evans index 0.5
#: against a normal upper limit of 0.3, inner skull width about 135 mm) each
#: lateral ventricular wall lies about 14 mm outside its normal position; a
#: few millimetres are added for registration error. Voxels farther away are
#: not evidence about that ventricle: they keep their registered label and
#: are counted in the registration record.
VENTRICLE_REFINEMENT_MAX_DISTANCE_MM = 20.0

# --- Atlas registration ------------------------------------------------------
# The atlas template is a skull-stripped CT: intracranial soft tissue on a zero
# background. The scan is therefore registered through a derived image of the
# same kind (see ``prepare_registration_image``); the stored CT is not changed.
#: Soft-tissue window (HU, exclusive bounds) of the registration image.
REGISTRATION_WINDOW_HU = (0.0, 100.0)
#: Stored values are limited to the CT scale before any averaging, so metal,
#: overflow and padding values cannot dominate a block mean.
REGISTRATION_CLAMP_HU = (-1024.0, 3071.0)
#: Isotropic spacing (mm) of the registration grid; the template's own spacing.
REGISTRATION_SPACING_MM = 2.0
#: Radius (mm) of the morphological opening that detaches the brain from
#: scalp, face and neck soft tissue reached through skull openings.
INTRACRANIAL_OPENING_MM = 4.0
#: Zero margin (mm) kept around the intracranial mask in the registration image.
REGISTRATION_MARGIN_MM = 20.0
#: Head pitch (degrees, about the left-right axis) of each rigid start. Gantry
#: tilt and neck flexion pitch a head by tens of degrees, which is beyond the
#: capture range of a single local optimisation.
REGISTRATION_PITCH_STARTS_DEGREES = (0.0, -20.0, 20.0, -40.0, 40.0)
REGISTRATION_HISTOGRAM_BINS = 32
#: Resolution levels, coarse to fine: (shrink factor of the registration grid,
#: Gaussian smoothing sigma in mm). With a 2 mm grid these are 8, 4 and 2 mm.
REGISTRATION_LEVELS = ((4, 4.0), (2, 2.0), (1, 0.0))
#: Number of leading (coarse) levels every pitch start is optimised on before
#: the best start alone continues.
REGISTRATION_MULTI_START_LEVELS = 2
#: Regular-step gradient descent. At each level the first step moves the
#: template by one voxel of that level; the step is halved whenever the metric
#: gradient reverses, and the level ends when the step is below this fraction
#: of a voxel or after the iteration limit. A level returns the iterate with
#: the best metric value it evaluated, so it can never end worse than it began.
REGISTRATION_MINIMUM_STEP_VOXELS = 0.01
REGISTRATION_STEP_RELAXATION = 0.5
REGISTRATION_ITERATIONS = {"rigid": 200, "affine": 200}
#: The metric is summed by one thread: a multi-threaded sum depends on how the
#: samples are split, which made results vary between runs and thread counts.
REGISTRATION_THREADS = 1
#: Refuse to build a registration grid beyond this many voxels (a head scan
#: needs about two million).
REGISTRATION_MAX_GRID_VOXELS = 64_000_000

# Plausibility bounds, derived from adult head-size variation and scan
# geometry and not from the outcome of any evaluated case (see
# ``plausibility_report``).
#: Allowed range of every singular value of the scan-to-template linear map:
#: no direction may be stretched or compressed by more than a factor 1.5.
PLAUSIBLE_SCALE_RANGE = (2.0 / 3.0, 1.5)
#: Largest rotation (degrees) between the scan and the template orientation.
PLAUSIBLE_MAX_ROTATION_DEGREES = 60.0
#: Smallest Dice overlap, inside the scan field of view, between the warped
#: template brain and the intracranial mask: the overlap two equal bodies have
#: when one is 1.5 times longer along one axis, 2 / (1 + 1.5). A misfit left
#: after registration may not be worth more than the scale bound itself.
PLAUSIBLE_MIN_OVERLAP_DICE = 0.8

HIJDRA_LABELS: dict[int, str] = {
    1: "interhemispheric_fissure",
    2: "left_lateral_sylvian_fissure",
    3: "right_lateral_sylvian_fissure",
    4: "left_basal_sylvian_fissure",
    5: "right_basal_sylvian_fissure",
    6: "left_suprasellar_cistern",
    7: "right_suprasellar_cistern",
    8: "left_ambient_cistern",
    9: "right_ambient_cistern",
    10: "quadrigeminal_cistern",
    11: "left_lateral_ventricle",
    12: "right_lateral_ventricle",
    13: "third_ventricle",
    14: "fourth_ventricle",
}


def voxel_to_voxel_transform(
    source_affine: NDArray[np.float64], target_affine: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Map source voxel coordinates to target voxel coordinates."""
    return np.linalg.inv(np.asarray(target_affine, dtype=float)) @ np.asarray(source_affine, dtype=float)


def apply_nearest_transform(
    source: NDArray[Any],
    source_affine: NDArray[np.float64],
    target_shape: tuple[int, int, int],
    target_affine: NDArray[np.float64],
    *,
    outside_value: int = 0,
) -> NDArray[Any]:
    """Resample discrete labels onto a target grid using nearest neighbors."""
    target_to_source = voxel_to_voxel_transform(target_affine, source_affine)
    return affine_transform(
        np.asarray(source),
        matrix=target_to_source[:3, :3],
        offset=target_to_source[:3, 3],
        output_shape=target_shape,
        order=0,
        mode="constant",
        cval=outside_value,
        prefilter=False,
    )


@dataclass(frozen=True, slots=True)
class LocalizationResult:
    labels: NDArray[np.int_]
    affine: NDArray[np.float64]
    method: str
    provisional: bool
    metadata: Mapping[str, Any] = field(default_factory=dict)


class AtlasLocalization(Protocol):
    def localize(self, volume: Any) -> LocalizationResult: ...


@dataclass(frozen=True, slots=True)
class SyntheticAtlas:
    """Generate deterministic geometric labels strictly for tests/prototyping."""

    axis: int = 0
    region_count: int = 2

    def localize(self, volume: Any) -> LocalizationResult:
        data, affine = array_and_affine(volume)
        if self.axis not in (0, 1, 2) or self.region_count < 1:
            raise ValueError("axis must be 0..2 and region_count must be positive")
        coordinates = np.arange(data.shape[self.axis])
        bands = np.minimum(
            (coordinates * self.region_count) // max(data.shape[self.axis], 1),
            self.region_count - 1,
        ) + 1
        reshape = [1, 1, 1]
        reshape[self.axis] = data.shape[self.axis]
        labels = np.broadcast_to(bands.reshape(reshape), data.shape).astype(int, copy=True)
        return LocalizationResult(
            labels=labels,
            affine=affine.copy(),
            method="synthetic-geometric-bands",
            provisional=True,
        )


@dataclass(frozen=True, slots=True)
class ProvisionalNormalizedAtlas:
    """Deterministic fourteen-territory scaffold for engineering review.

    This deliberately conservative normalized geometry is not a substitute for
    deformable registration or an anatomically verified Hijdra atlas. It exists
    to exercise native-space ownership, navigation, QC, and physician override.
    """

    def localize(self, volume: Any) -> LocalizationResult:
        data, affine = array_and_affine(volume)
        shape = np.asarray(data.shape, dtype=float)
        grid = np.indices(data.shape, dtype=float)
        coordinates = [(grid[index] + 0.5) / shape[index] for index in range(3)]
        x, y, z = coordinates
        labels = np.zeros(data.shape, dtype=int)

        def ellipsoid(cx: float, cy: float, cz: float, rx: float, ry: float, rz: float) -> NDArray[np.bool_]:
            return (
                ((x - cx) / rx) ** 2
                + ((y - cy) / ry) ** 2
                + ((z - cz) / rz) ** 2
                <= 1.0
            )

        candidates = {
            1: ellipsoid(0.50, 0.34, 0.58, 0.055, 0.19, 0.22),
            2: ellipsoid(0.30, 0.47, 0.54, 0.16, 0.12, 0.19),
            3: ellipsoid(0.70, 0.47, 0.54, 0.16, 0.12, 0.19),
            4: ellipsoid(0.35, 0.53, 0.39, 0.13, 0.12, 0.11),
            5: ellipsoid(0.65, 0.53, 0.39, 0.13, 0.12, 0.11),
            6: ellipsoid(0.45, 0.50, 0.40, 0.08, 0.10, 0.09),
            7: ellipsoid(0.55, 0.50, 0.40, 0.08, 0.10, 0.09),
            8: ellipsoid(0.42, 0.62, 0.40, 0.08, 0.11, 0.10),
            9: ellipsoid(0.58, 0.62, 0.40, 0.08, 0.11, 0.10),
            10: ellipsoid(0.50, 0.70, 0.43, 0.09, 0.10, 0.10),
            11: ellipsoid(0.43, 0.53, 0.58, 0.09, 0.16, 0.15),
            12: ellipsoid(0.57, 0.53, 0.58, 0.09, 0.16, 0.15),
            13: ellipsoid(0.50, 0.56, 0.50, 0.04, 0.09, 0.09),
            14: ellipsoid(0.50, 0.70, 0.32, 0.055, 0.08, 0.08),
        }
        # Smaller, central compartments own overlaps first.
        precedence = (13, 14, 6, 7, 8, 9, 10, 4, 5, 1, 11, 12, 2, 3)
        for region_id in precedence:
            labels[(labels == 0) & candidates[region_id]] = region_id
        return LocalizationResult(
            labels=labels,
            affine=affine.copy(),
            method="provisional-normalized-territories-v1",
            provisional=True,
        )


class RegistrationRejected(ValueError):
    """Registration ran, but its result is not anatomically plausible.

    ``diagnostics`` is the complete registration record and ``transform`` the
    rejected transform; both exist for research inspection only.
    """

    def __init__(
        self, message: str, diagnostics: Mapping[str, Any], transform: Any = None,
    ) -> None:
        super().__init__(message)
        self.diagnostics = diagnostics
        self.transform = transform


_RAS_TO_LPS = np.diag([-1.0, -1.0, 1.0])


def _sitk() -> Any:
    try:
        import SimpleITK as sitk
    except ImportError as error:
        raise RuntimeError("SimpleITK is required for registered anatomy") from error
    return sitk


def _as_sitk_image(data: NDArray[Any], affine: NDArray[np.float64]) -> Any:
    """In-memory ITK image of a RAS voxel array; a sheared grid keeps its shear."""
    sitk = _sitk()
    matrix = np.asarray(affine, dtype=float)[:3, :3]
    spacing = np.linalg.norm(matrix, axis=0)
    direction_ras = matrix / spacing
    image = sitk.GetImageFromArray(np.asarray(data).transpose(2, 1, 0))
    image.SetSpacing(tuple(float(value) for value in spacing))
    image.SetDirection(tuple((_RAS_TO_LPS @ direction_ras).ravel()))
    image.SetOrigin(tuple((_RAS_TO_LPS @ np.asarray(affine)[:3, 3]).tolist()))
    return image


def _file_identity(path: Path) -> dict[str, str]:
    """File name and content hash: identifies an atlas file without its location."""
    return {"file": path.name, "sha256": sha256_file(path)}


def _rounded(values: Any, digits: int = 3) -> list[float]:
    return [round(float(value), digits) for value in np.asarray(values, dtype=float).ravel()]


def _block_mean(
    data: NDArray[Any], factors: tuple[int, int, int], clamp: tuple[float, float],
) -> NDArray[np.float32]:
    """Mean of ``data`` (limited to ``clamp``) over blocks of ``factors`` voxels.

    A trailing block that the grid does not fill is averaged over the voxels
    it has. Works one slab at a time, so no full-size copy is made.
    """
    array = np.asarray(data)
    low, high = clamp
    starts = [np.arange(0, array.shape[axis], factors[axis]) for axis in range(3)]
    counts = [np.diff(np.append(starts[axis], array.shape[axis])) for axis in range(3)]
    result = np.empty(tuple(len(start) for start in starts), dtype=np.float32)
    in_plane = counts[1][:, None] * counts[2][None, :]
    for index, start in enumerate(starts[0]):
        slab = np.clip(array[start:start + factors[0]], low, high)
        plane = slab.sum(axis=0, dtype=np.float64)
        plane = np.add.reduceat(np.add.reduceat(plane, starts[1], axis=0), starts[2], axis=1)
        result[index] = plane / (counts[0][index] * in_plane)
    return result


@dataclass(frozen=True)
class RegistrationImage:
    """A scan prepared for atlas registration (see ``prepare_registration_image``)."""

    #: Registration intensities (float32), cropped around the intracranial mask.
    image: Any
    #: 1 where ``image`` lies inside the scan's own voxel grid (uint8).
    field_of_view: Any
    #: The whole registration grid (geometry only), before cropping.
    reference: Any
    #: Intracranial mask and scan field of view on ``reference``, indexed z, y, x.
    mask: NDArray[np.bool_]
    inside: NDArray[np.bool_]
    #: Centroid of the intracranial mask, ITK (LPS) physical coordinates in mm.
    centroid_lps: tuple[float, float, float]
    #: JSON-serialisable record of what was done.
    summary: dict[str, Any]


def prepare_registration_image(
    data: NDArray[Any], affine: NDArray[np.float64],
) -> RegistrationImage:
    """Derive from a head CT the image the atlas template is registered to.

    The template is intracranial soft tissue on a zero background, so the scan
    is reduced to the same content. Nothing here modifies ``data``.

    1. Values are limited to the CT scale and averaged over whole blocks of
       native voxels (no block edge exceeds the registration spacing), which
       suppresses noise and keeps thin bone a barrier between brain and scalp.
    2. The block means are resampled linearly onto an isotropic, scanner-axis
       aligned grid covering the scan. Thick slices, thin slices and oblique
       or sheared (gantry tilt) grids all arrive on the same kind of grid;
       grid points outside the scan are marked as outside its field of view.
    3. Soft-tissue candidates are the points strictly inside the soft-tissue
       window. An opening by ``INTRACRANIAL_OPENING_MM`` (erosion, largest
       connected component, dilation back within the candidates) keeps the
       brain and drops scalp, face, neck, head holder and table; enclosed
       holes (ventricles, calcification) are filled. An already skull-stripped
       scan passes through this unchanged apart from stray fragments.
    4. The registration image is the windowed intensity inside that mask and
       zero elsewhere, cropped to the mask plus a zero margin.
    """
    sitk = _sitk()
    array = np.asarray(data)
    matrix = np.asarray(affine, dtype=float)
    if array.ndim != 3:
        raise ValueError("registration requires a three-dimensional scan")
    spacing = np.linalg.norm(matrix[:3, :3], axis=0)
    step = REGISTRATION_SPACING_MM
    factors = tuple(
        int(value) for value in np.maximum(1, np.floor(step / spacing + 1e-6))
    )
    block = _block_mean(array, factors, REGISTRATION_CLAMP_HU)  # type: ignore[arg-type]
    to_native_index = np.eye(4)
    to_native_index[:3, :3] = np.diag(factors)
    to_native_index[:3, 3] = (np.asarray(factors) - 1) / 2.0
    block_affine = matrix @ to_native_index
    block_image = _as_sitk_image(block, block_affine)

    # Scanner-axis aligned bounding grid of the scan (voxel edges included).
    lps = np.eye(4)
    lps[:3, :3] = _RAS_TO_LPS @ block_affine[:3, :3]
    lps[:3, 3] = _RAS_TO_LPS @ block_affine[:3, 3]
    edges = np.array(list(itertools.product(
        *((-0.5, size - 0.5) for size in block.shape))))
    world = edges @ lps[:3, :3].T + lps[:3, 3]
    lower, upper = world.min(axis=0), world.max(axis=0)
    size = np.maximum(1, np.ceil((upper - lower) / step - 1e-6)).astype(int)
    if not np.isfinite(world).all() or int(np.prod(size, dtype=np.int64)) > REGISTRATION_MAX_GRID_VOXELS:
        raise ValueError(
            "scan extent is too large to prepare for registration: "
            f"{_rounded(upper - lower, 1)} mm"
        )
    origin = lower + step / 2.0
    reference = sitk.Image([int(value) for value in size], sitk.sitkUInt8)
    reference.SetSpacing((step, step, step))
    reference.SetOrigin(tuple(float(value) for value in origin))
    identity = sitk.Transform(3, sitk.sitkIdentity)
    intensity = sitk.GetArrayFromImage(sitk.Resample(
        block_image, reference, identity, sitk.sitkLinear,
        REGISTRATION_CLAMP_HU[0], sitk.sitkFloat32,
    ))
    ones = sitk.Image(block_image.GetSize(), sitk.sitkUInt8) + 1
    ones.CopyInformation(block_image)
    inside = sitk.GetArrayFromImage(sitk.Resample(
        ones, reference, identity, sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8,
    )) > 0

    low, high = REGISTRATION_WINDOW_HU
    candidate = inside & (intensity > low) & (intensity < high)
    if not candidate.any():
        raise ValueError(
            "no intracranial soft tissue found for registration: no part of the scan "
            f"lies strictly between {low:g} and {high:g} HU"
        )
    radius = INTRACRANIAL_OPENING_MM + 1e-3
    # Points outside the field of view are unknown, not background: the brain
    # is not eroded from a plane where the scan simply ends.
    support = candidate | ~inside
    if support.all():
        core = inside.copy()
    else:
        core = (distance_transform_edt(support, sampling=step) > radius) & inside
    components, count = label_components(core)
    if count == 0:
        raise ValueError(
            "no intracranial soft tissue found for registration: no soft-tissue region "
            f"of the scan is thicker than {2 * INTRACRANIAL_OPENING_MM:g} mm"
        )
    sizes = np.bincount(components.ravel())
    sizes[0] = 0
    largest = components == int(np.argmax(sizes))
    mask = (distance_transform_edt(~largest, sampling=step) <= radius) & candidate
    mask = binary_fill_holes(mask) & inside

    index = np.argwhere(mask)
    margin = int(np.ceil(REGISTRATION_MARGIN_MM / step))
    first = np.maximum(index.min(axis=0) - margin, 0)
    last = np.minimum(index.max(axis=0) + margin + 1, mask.shape)
    crop = tuple(slice(int(a), int(b)) for a, b in zip(first, last))
    values = np.where(mask, np.clip(intensity, low, high), 0.0).astype(np.float32)[crop]
    crop_origin = tuple(float(v) for v in origin + first[::-1] * step)
    image = sitk.GetImageFromArray(values)
    field_of_view = sitk.GetImageFromArray(inside[crop].astype(np.uint8))
    for item in (image, field_of_view):
        item.SetSpacing((step, step, step))
        item.SetOrigin(crop_origin)
    centroid_lps = origin + index.mean(axis=0)[::-1] * step
    voxel_ml = step ** 3 / 1000.0
    summary = {
        "method": "soft-tissue-window-intracranial-mask-v1",
        "window_hu": list(REGISTRATION_WINDOW_HU),
        "clamp_hu": list(REGISTRATION_CLAMP_HU),
        "native_spacing_mm": _rounded(spacing, 6),
        "block_factors": list(factors),
        "grid_spacing_mm": step,
        "grid_shape": [int(value) for value in size],
        "opening_radius_mm": INTRACRANIAL_OPENING_MM,
        "margin_mm": REGISTRATION_MARGIN_MM,
        "field_of_view_voxels": int(inside.sum()),
        "soft_tissue_voxels": int(candidate.sum()),
        "soft_tissue_components_after_erosion": int(count),
        "mask_voxels": int(mask.sum()),
        "mask_volume_ml": round(float(mask.sum()) * voxel_ml, 3),
        "mask_fraction_of_soft_tissue": round(float(mask.sum()) / float(candidate.sum()), 6),
        "mask_extent_mm": [float(value) for value in
                           (index.max(axis=0) - index.min(axis=0) + 1)[::-1] * step],
        "mask_centroid_ras_mm": _rounded(_RAS_TO_LPS @ centroid_lps),
        "image_shape": [int(value) for value in image.GetSize()],
    }
    return RegistrationImage(
        image=image, field_of_view=field_of_view, reference=reference, mask=mask,
        inside=inside, centroid_lps=tuple(float(v) for v in centroid_lps),  # type: ignore[arg-type]
        summary=summary,
    )


def _linear_map(transform: Any) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """``y = A x + b`` of a (composite) linear ITK transform, LPS millimetres."""
    offset = np.asarray(transform.TransformPoint((0.0, 0.0, 0.0)))
    matrix = np.column_stack([
        np.asarray(transform.TransformPoint(tuple(float(v) for v in unit))) - offset
        for unit in np.eye(3)
    ])
    return matrix, offset


def plausibility_report(
    singular_values: Any, determinant: float, rotation_degrees: float | None,
    overlap_dice: float,
) -> dict[str, Any]:
    """Judge a scan-to-template transform against bounds fixed beforehand.

    * Scale. Adult intracranial volume spans roughly 1.0 to 1.9 litres, a
      linear range of about +/-12 % around its middle, and skull shape
      (cephalic index) adds about +/-10 % per axis. A gantry-tilted series
      stored as an orthogonal stack (its header spaces the slices by the
      table increment along the tilted slice normal) is in truth sheared by
      the tilt angle t; undoing that takes singular values sqrt(1 +/- sin t),
      1.22 and 0.71 at 30 degrees. Compounded, 1.12 x 1.10 x 1.22 = 1.5, so
      every singular value must lie in ``PLAUSIBLE_SCALE_RANGE``, which is
      symmetric in the logarithm. (A 30 degree tilt of that kind together
      with a head clearly larger than the template falls below the lower
      bound and is rejected.)
    * Rotation. The header gives the patient orientation; gantry tilt (up to
      about 30 degrees) plus neck flexion or extension stay below
      ``PLAUSIBLE_MAX_ROTATION_DEGREES``. A mirrored transform is never valid.
    * Overlap. Inside the scan field of view the warped template brain must
      match the intracranial mask with Dice of at least
      ``PLAUSIBLE_MIN_OVERLAP_DICE`` = 2 / (1 + 1.5): the overlap of two
      equal bodies of which one is 1.5 times longer along one axis, that is,
      a residual misfit as large as the scale bound. For two equal spheres of
      brain size it corresponds to a displacement of about 2 cm, more than the
      size of the cisterns being localised. This catches results where the
      optimiser stopped short of an implausible scale, for example a head
      stored with a wrong slice spacing.

    None of these numbers was chosen from the outcome of an evaluated case.
    """
    values = sorted(float(value) for value in singular_values)
    low, high = PLAUSIBLE_SCALE_RANGE
    reasons: list[str] = []
    if not determinant > 0:
        reasons.append(f"the transform mirrors or collapses the anatomy (determinant {determinant:.3g})")
    if values[0] < low or values[-1] > high:
        reasons.append(
            "scale singular values (" + ", ".join(f"{value:.3f}" for value in values)
            + f") leave the plausible range [{low:.3f}, {high:.3f}]"
        )
    if rotation_degrees is not None and rotation_degrees > PLAUSIBLE_MAX_ROTATION_DEGREES:
        reasons.append(
            f"rotation of {rotation_degrees:.1f} degrees exceeds "
            f"{PLAUSIBLE_MAX_ROTATION_DEGREES:g} degrees"
        )
    if overlap_dice < PLAUSIBLE_MIN_OVERLAP_DICE:
        reasons.append(
            f"warped template brain overlaps the intracranial mask with Dice {overlap_dice:.3f}, "
            f"below {PLAUSIBLE_MIN_OVERLAP_DICE:g}"
        )
    return {
        "passed": not reasons,
        "reasons": reasons,
        "bounds": {
            "scale_singular_value_range": [low, high],
            "maximum_rotation_degrees": PLAUSIBLE_MAX_ROTATION_DEGREES,
            "minimum_overlap_dice": PLAUSIBLE_MIN_OVERLAP_DICE,
        },
    }


_ITK_THREAD_LOCK = threading.RLock()


@contextmanager
def _single_threaded_itk() -> Iterator[None]:
    """Run ITK with one thread, restoring the process-wide default afterwards.

    The registration metric takes its thread count from ITK's process-wide
    default (setting it on the registration object alone was measured not to
    be enough), so the default itself is lowered for the duration. The lock
    keeps two registrations in one process from restoring each other's value.
    """
    sitk = _sitk()
    with _ITK_THREAD_LOCK:
        previous = sitk.ProcessObject.GetGlobalDefaultNumberOfThreads()
        sitk.ProcessObject.SetGlobalDefaultNumberOfThreads(REGISTRATION_THREADS)
        try:
            yield
        finally:
            sitk.ProcessObject.SetGlobalDefaultNumberOfThreads(previous)


@dataclass(frozen=True, slots=True)
class HybridPatientAtlas:
    """Register a derived CT-space atlas and refine it with patient evidence."""

    atlas_directory: Path | None = None
    ventricle_label: int = 3
    ivh_label: int = 2

    def _paths(self) -> tuple[Path, Path]:
        root = self.atlas_directory
        if root is None:
            configured = os.environ.get("AUTOHIJDRA_ATLAS_DIR")
            root = Path(configured) if configured else None
        if root is None:
            raise ValueError(
                "No registered anatomy atlas configured; set AUTOHIJDRA_ATLAS_DIR"
            )
        template = root / "template_2mm.nii.gz"
        labels = root / "hijdra_regions_2mm.nii.gz"
        if not template.is_file() or not labels.is_file():
            raise ValueError("configured anatomy atlas is incomplete")
        return template, labels

    @staticmethod
    def _sitk_image(data: NDArray[Any], affine: NDArray[np.float64]) -> Any:
        return _as_sitk_image(data, affine)

    @staticmethod
    def _optimise(
        scan: RegistrationImage, moving: Any, initial: Any, stage: str,
        levels: tuple[tuple[int, float], ...],
    ) -> tuple[Any, list[dict[str, Any]]]:
        """Optimise ``initial`` by mutual information over ``levels``.

        Returns a transform of the same class as ``initial`` and one record
        per level.
        """
        sitk = _sitk()
        current = initial
        records: list[dict[str, Any]] = []
        for shrink, sigma in levels:
            voxel = shrink * REGISTRATION_SPACING_MM
            registration = sitk.ImageRegistrationMethod()
            registration.SetNumberOfThreads(REGISTRATION_THREADS)
            registration.SetMetricAsMattesMutualInformation(
                numberOfHistogramBins=REGISTRATION_HISTOGRAM_BINS)
            # Every grid point inside the scan field of view is used: there is
            # no random sampling, hence no seed. Points outside the scan are
            # unknown and are not counted as "no brain".
            registration.SetMetricSamplingStrategy(registration.NONE)
            registration.SetMetricFixedMask(scan.field_of_view)
            registration.SetInterpolator(sitk.sitkLinear)
            # Image gradients are central differences of the images being
            # compared. ITK's default (a Gaussian-derivative gradient image,
            # sigma one voxel, whatever the level) is not the gradient of the
            # metric at the unsmoothed level: with it the optimiser was
            # measured to walk away from the optimum.
            registration.SetMetricUseFixedImageGradientFilter(False)
            registration.SetMetricUseMovingImageGradientFilter(False)
            registration.SetOptimizerAsRegularStepGradientDescent(
                learningRate=voxel,
                minStep=voxel * REGISTRATION_MINIMUM_STEP_VOXELS,
                numberOfIterations=REGISTRATION_ITERATIONS[stage],
                relaxationFactor=REGISTRATION_STEP_RELAXATION,
                gradientMagnitudeTolerance=1e-10,
            )
            # Parameter steps are measured by the physical shift (mm) they cause.
            registration.SetOptimizerScalesFromPhysicalShift()
            registration.SetShrinkFactorsPerLevel([int(shrink)])
            registration.SetSmoothingSigmasPerLevel([float(sigma)])
            registration.SmoothingSigmasAreSpecifiedInPhysicalUnitsOn()
            registration.SetInitialTransform(current, inPlace=False)
            # The value reported at an iteration is the metric at the position
            # before that iteration's step, so values[k] belongs to
            # positions[k] and the position after the last step is unvalued.
            values: list[float] = []
            positions: list[tuple[float, ...]] = [tuple(current.GetParameters())]

            def record(
                registration: Any = registration,
                values: list[float] = values,
                positions: list[tuple[float, ...]] = positions,
            ) -> None:
                values.append(float(registration.GetMetricValue()))
                positions.append(tuple(registration.GetOptimizerPosition()))

            registration.AddCommand(sitk.sitkIterationEvent, record)
            try:
                result = registration.Execute(scan.image, moving)
            except RuntimeError as error:
                detail = " ".join(str(error).split())[-240:]
                raise ValueError(
                    f"{stage} registration could not be optimised at {voxel:g} mm: {detail}"
                ) from error
            if result.GetName() == "CompositeTransform":
                result = sitk.CompositeTransform(result).GetBackTransform()
            current = type(initial)(result)
            finite = [index for index, value in enumerate(values) if np.isfinite(value)]
            if not finite:
                raise ValueError(
                    f"{stage} registration could not be optimised at {voxel:g} mm: "
                    "the metric could not be evaluated"
                )
            best = min(finite, key=values.__getitem__)  # the earliest wins a tie
            current.SetParameters(positions[best])
            records.append({
                "voxel_mm": voxel,
                "smoothing_sigma_mm": float(sigma),
                "metric": values[best],
                "start_metric": values[0],
                "best_iteration": best,
                "iterations": int(registration.GetOptimizerIteration()),
                "stop_condition": registration.GetOptimizerStopConditionDescription(),
            })
        return current, records

    @classmethod
    def _register(
        cls,
        fixed_data: NDArray[Any],
        fixed_affine: NDArray[np.float64],
        moving_data: NDArray[Any],
        moving_affine: NDArray[np.float64],
    ) -> tuple[Any, dict[str, Any]]:
        """Register the atlas template (moving) to a head CT (fixed).

        Returns the physical transform that maps scan points to template
        points and a JSON-serialisable record. Raises ``RegistrationRejected``
        when the optimised transform is not anatomically plausible.
        """
        sitk = _sitk()
        if (
            np.asarray(fixed_data).shape == np.asarray(moving_data).shape
            and np.allclose(fixed_affine, moving_affine, atol=1e-6, rtol=0)
        ):
            return sitk.Transform(3, sitk.sitkIdentity), {
                "metric": None,
                "iterations": 0,
                "stop_condition": "identical physical grids",
            }
        if float(np.ptp(fixed_data)) == 0 or float(np.ptp(moving_data)) == 0:
            raise ValueError("registration requires non-constant fixed and moving images")
        low, high = REGISTRATION_WINDOW_HU
        template = np.asarray(moving_data)
        template_brain = template > low
        if not template_brain.any():
            raise ValueError(f"atlas template has no voxel above {low:g} HU")
        template_affine = np.asarray(moving_affine, dtype=float)
        moving = _as_sitk_image(np.clip(template, low, high).astype(np.float32), template_affine)
        moving_mask = _as_sitk_image(template_brain.astype(np.uint8), template_affine)
        template_centroid_ras = (
            template_affine[:3, :3] @ np.argwhere(template_brain).mean(axis=0)
            + template_affine[:3, 3]
        )
        template_centroid = _RAS_TO_LPS @ template_centroid_ras
        template_volume_ml = float(template_brain.sum()) * abs(
            float(np.linalg.det(template_affine[:3, :3]))) / 1000.0

        scan = prepare_registration_image(fixed_data, fixed_affine)
        centre = np.asarray(scan.centroid_lps)
        coarse = REGISTRATION_LEVELS[:REGISTRATION_MULTI_START_LEVELS]
        fine = REGISTRATION_LEVELS[REGISTRATION_MULTI_START_LEVELS:]
        with _single_threaded_itk():
            # Rigid stage, coarse levels, from every pitch start. The start with
            # the best metric at the last coarse level continues alone; the
            # first start wins a tie.
            starts: list[dict[str, Any]] = []
            best: tuple[Any, dict[str, Any]] | None = None
            for pitch in REGISTRATION_PITCH_STARTS_DEGREES:
                initial = sitk.Euler3DTransform()
                initial.SetCenter(tuple(float(v) for v in centre))
                initial.SetRotation(float(np.radians(pitch)), 0.0, 0.0)
                initial.SetTranslation(tuple(float(v) for v in template_centroid - centre))
                try:
                    candidate, levels = cls._optimise(scan, moving, initial, "rigid", coarse)
                except ValueError as error:
                    starts.append({"pitch_degrees": pitch, "error": str(error)})
                    continue
                record = {"pitch_degrees": pitch, "metric": levels[-1]["metric"], "levels": levels}
                starts.append(record)
                if best is None or record["metric"] < best[1]["metric"]:
                    best = (candidate, record)
            if best is None:
                raise ValueError(
                    "rigid registration failed from every start: "
                    + "; ".join(str(start["error"]) for start in starts)
                )
            rigid, selected = best
            rigid_levels = list(selected["levels"])
            if fine:
                rigid, fine_levels = cls._optimise(scan, moving, rigid, "rigid", fine)
                rigid_levels += fine_levels
            affine_initial = sitk.AffineTransform(3)
            affine_initial.SetMatrix(rigid.GetMatrix())
            affine_initial.SetTranslation(rigid.GetTranslation())
            affine_initial.SetCenter(rigid.GetCenter())
            transform, affine_levels = cls._optimise(
                scan, moving, affine_initial, "affine", REGISTRATION_LEVELS)
            warped = sitk.GetArrayFromImage(sitk.Resample(
                moving_mask, scan.reference, transform, sitk.sitkNearestNeighbor, 0,
                sitk.sitkUInt8,
            )) > 0
        rigid_record, affine_record = rigid_levels[-1], affine_levels[-1]

        matrix, offset = _linear_map(transform)
        left, singular, right = np.linalg.svd(matrix)
        determinant = float(np.linalg.det(matrix))
        rotation = left @ right
        rotation_degrees = (
            float(np.degrees(np.arccos(np.clip((np.trace(rotation) - 1) / 2, -1, 1))))
            if np.linalg.det(rotation) > 0 else None
        )
        warped_in_view = warped & scan.inside
        intersection = int(np.count_nonzero(warped_in_view & scan.mask))
        warped_voxels, mask_voxels = int(warped_in_view.sum()), int(scan.mask.sum())
        dice = 2.0 * intersection / (warped_voxels + mask_voxels) if warped_voxels + mask_voxels else 0.0
        grid_voxel_ml = REGISTRATION_SPACING_MM ** 3 / 1000.0
        warped_volume_ml = template_volume_ml / abs(determinant) if determinant else None
        plausibility = plausibility_report(singular, determinant, rotation_degrees, dice)
        diagnostics: dict[str, Any] = {
            "stages": ("rigid", "affine"),
            "rigid_metric": rigid_record["metric"],
            "metric": affine_record["metric"],
            "iterations": affine_record["iterations"],
            "stop_condition": affine_record["stop_condition"],
            "preparation": scan.summary,
            "template": {
                "nonzero_voxels": int(template_brain.sum()),
                "nonzero_volume_ml": round(template_volume_ml, 3),
                "centroid_ras_mm": _rounded(template_centroid_ras),
            },
            "initialisation": {
                "method": "intracranial-mask centroid onto template non-zero centroid",
                "translation_ras_mm": _rounded(_RAS_TO_LPS @ (template_centroid - centre)),
                "pitch_starts": starts,
                "selected_pitch_degrees": selected["pitch_degrees"],
            },
            "stage_metrics": {"rigid": rigid_levels, "affine": affine_levels},
            "metric_settings": {
                "metric": "Mattes mutual information",
                "histogram_bins": REGISTRATION_HISTOGRAM_BINS,
                "sampling": "all registration-grid points inside the scan field of view",
                "levels_shrink_factor_and_sigma_mm": [list(level) for level in REGISTRATION_LEVELS],
                "multi_start_levels": REGISTRATION_MULTI_START_LEVELS,
                "optimizer": "regular-step gradient descent",
                "image_gradients": "central differences (ITK Gaussian gradient filters off)",
                "level_result": "iterate with the best evaluated metric value",
                "first_step_voxels": 1.0,
                "minimum_step_voxels": REGISTRATION_MINIMUM_STEP_VOXELS,
                "step_relaxation": REGISTRATION_STEP_RELAXATION,
                "iteration_limit": dict(REGISTRATION_ITERATIONS),
            },
            "threads": REGISTRATION_THREADS,
            "transform": {
                "matrix_scan_to_template_lps": [[float(v) for v in row] for row in matrix],
                "offset_lps_mm": [float(v) for v in offset],
                "scale_singular_values": sorted(float(v) for v in singular),
                "determinant": determinant,
                "rotation_degrees": rotation_degrees,
            },
            "overlap": {
                "dice": dice,
                "warped_template_voxels_in_field_of_view": warped_voxels,
                "mask_voxels": mask_voxels,
                "mask_fraction_covered_by_template": intersection / mask_voxels if mask_voxels else 0.0,
                "template_fraction_inside_mask": intersection / warped_voxels if warped_voxels else 0.0,
                "template_brain_fraction_in_field_of_view": (
                    min(1.0, warped_voxels * grid_voxel_ml / warped_volume_ml)
                    if warped_volume_ml else None
                ),
            },
            "plausibility": plausibility,
        }
        if not plausibility["passed"]:
            extent = " x ".join(f"{value:g}" for value in scan.summary["mask_extent_mm"])
            in_view = diagnostics["overlap"]["template_brain_fraction_in_field_of_view"]
            raise RegistrationRejected(
                "registration rejected as anatomically implausible: "
                + "; ".join(plausibility["reasons"])
                + f" (intracranial mask of the scan: {scan.summary['mask_volume_ml']:.0f} mL "
                f"spanning {extent} mm"
                + ("" if in_view is None else
                   f"; {100 * in_view:.0f}% of the template brain lies inside the scan field of view")
                + ")",
                diagnostics, transform,
            )
        return transform, diagnostics

    def localize(
        self,
        volume: Any,
        segmentation_labels: NDArray[np.integer[Any]] | None = None,
    ) -> LocalizationResult:
        data, affine = array_and_affine(volume)
        if not np.isfinite(data).all():
            raise ValueError("CT contains non-finite values")
        template_path, atlas_path = self._paths()
        template = load_nifti(template_path)
        atlas = load_nifti(atlas_path)
        template.validate_mask(atlas)
        # The transform is estimated on a registration image derived from the
        # scan (intracranial soft tissue on an isotropic grid; the stored scan
        # is not modified). It is physical, so the labels are resampled
        # straight onto the native scan grid, also when that grid is sheared
        # (gantry tilt): in memory ITK maps voxel indices to physical points
        # with the full direction-times-spacing matrix.
        transform, diagnostics = self._register(
            data, affine, template.data, template.affine
        )
        sitk = _sitk()
        fixed = self._sitk_image(data, affine)
        moving_labels = self._sitk_image(atlas.data.astype(np.uint8), atlas.affine)
        registered_image = sitk.Resample(
            moving_labels, fixed, transform, sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8
        )
        labels = sitk.GetArrayFromImage(registered_image).transpose(2, 1, 0).astype(int)
        # A region that leaves the field of view is recorded, not fatal: the
        # remaining regions stay usable and that one abstains with a reason.
        coverage = self._fov_coverage(fixed, moving_labels, transform)
        registered_counts = np.bincount(labels.ravel(), minlength=15)
        sources = {region_id: "atlas" for region_id in HIJDRA_LABELS}
        fallback_blocked: set[int] = set()
        ventricle_occupied: set[int] = set()

        if segmentation_labels is not None:
            segmentation = np.asarray(segmentation_labels)
            if segmentation.shape != data.shape:
                raise ValueError("segmentation labels must match the source CT grid")
            patient_ventricles = np.isin(
                segmentation, (self.ventricle_label, self.ivh_label)
            )
            atlas_ventricles = np.isin(labels, VENTRICLE_LABEL_IDS)
            if np.any(patient_ventricles) and np.any(atlas_ventricles):
                registered_ventricles = np.where(atlas_ventricles, labels, 0).astype(np.uint8)
                # Model evidence replaces the registered ventricle outline, but
                # only near it: a segmented voxel farther than the stated
                # distance from every registered ventricle keeps its
                # registered label (a cistern stays a cistern) and is counted.
                nearest = self._nearest_ventricle_label(
                    registered_ventricles, affine, VENTRICLE_REFINEMENT_MAX_DISTANCE_MM)
                assigned = patient_ventricles & (nearest > 0)
                beyond = patient_ventricles & ~assigned
                cistern_territory = (labels > 0) & ~atlas_ventricles
                refinement = {
                    "maximum_distance_mm": VENTRICLE_REFINEMENT_MAX_DISTANCE_MM,
                    "patient_ventricle_voxels": int(patient_ventricles.sum()),
                    "assigned_voxels": int(assigned.sum()),
                    "unassigned_beyond_distance_voxels": int(beyond.sum()),
                    "cistern_territory_voxels_reassigned": int(
                        np.count_nonzero(assigned & cistern_territory)),
                    "cistern_territory_voxels_kept_beyond_distance": int(
                        np.count_nonzero(beyond & cistern_territory)),
                }
                # Segmented ventricle takes precedence over registered cistern
                # territory. How much of each cistern that removes is recorded,
                # so a cistern left with a fraction of its territory is visible.
                reassigned_counts = np.bincount(
                    labels[assigned & cistern_territory], minlength=15)
                refinement["cistern_territory"] = {
                    HIJDRA_LABELS[region_id]: {
                        "registered_voxels": int(registered_counts[region_id]),
                        "reassigned_to_ventricle_voxels": int(reassigned_counts[region_id]),
                    }
                    for region_id in HIJDRA_LABELS
                    if region_id not in VENTRICLE_LABEL_IDS and registered_counts[region_id]
                }
                ventricle_occupied = {
                    region_id for region_id in HIJDRA_LABELS
                    if region_id not in VENTRICLE_LABEL_IDS and registered_counts[region_id]
                    and reassigned_counts[region_id] == registered_counts[region_id]
                }
                labels[atlas_ventricles] = 0
                labels[assigned] = nearest[assigned]
                diagnostics["patient_ventricle_voxels"] = int(patient_ventricles.sum())
                diagnostics["ventricle_refinement"] = refinement
                refined_counts = np.bincount(labels.ravel(), minlength=15)
                refinement["assigned_voxels_per_region"] = {
                    HIJDRA_LABELS[region_id]: int(refined_counts[region_id])
                    for region_id in VENTRICLE_LABEL_IDS
                }
                unlabelled = segmentation == 0
                for region_id in VENTRICLE_LABEL_IDS:
                    if not registered_counts[region_id]:
                        continue
                    if refined_counts[region_id]:
                        sources[region_id] = "patient_ventricle"
                        continue
                    # The model segmented no part of this ventricle. Keep its
                    # registered territory, but never over predicted blood or
                    # any other segmented structure.
                    fallback = (registered_ventricles == region_id) & unlabelled
                    if np.any(fallback):
                        labels[fallback] = region_id
                        sources[region_id] = "atlas_fallback"
                    else:
                        fallback_blocked.add(region_id)

        counts = np.bincount(labels.ravel(), minlength=15)
        availability: dict[str, dict[str, Any]] = {}
        for region_id, name in HIJDRA_LABELS.items():
            voxels = int(counts[region_id])
            entry: dict[str, Any] = {
                "present": voxels > 0,
                "voxels": voxels,
                "source": sources[region_id],
                "fov_coverage": coverage[region_id],
            }
            if not voxels:
                if region_id in fallback_blocked:
                    entry["reason"] = (
                        "registered ventricle territory is entirely occupied by other "
                        "segmented structures"
                    )
                elif region_id in ventricle_occupied:
                    entry["reason"] = REASON_OCCUPIED_BY_VENTRICLE
                elif coverage[region_id] is None:
                    entry["reason"] = REASON_NOT_FOUND
                else:
                    # Found beside the scan (coverage 0), or only a sliver of it
                    # reaches the grid and no native voxel centre falls inside.
                    entry["reason"] = REASON_OUTSIDE_FOV
            availability[name] = entry
        present_count = sum(entry["present"] for entry in availability.values())
        if present_count < MIN_REGIONS_FOR_USABLE_REGISTRATION:
            raise ValueError(
                "registration produced no usable anatomy: "
                f"{present_count} of {len(HIJDRA_LABELS)} regions lie inside the scan grid "
                f"(minimum {MIN_REGIONS_FOR_USABLE_REGISTRATION}); field-of-view coverage "
                f"per region: {json.dumps({name: entry['fov_coverage'] for name, entry in availability.items()})}"
            )
        return LocalizationResult(
            labels=labels,
            affine=np.asarray(affine, dtype=float).copy(),
            method="registered-derived-atlas-patient-refined-v3",
            provisional=True,
            metadata={
                # File name and content hash only: an absolute path would put
                # the local account name into exported research tables.
                "template": _file_identity(template_path),
                "atlas": _file_identity(atlas_path),
                "registration": diagnostics,
                "anatomical_validation": "qualified-review-pending",
                "region_availability": availability,
                "fov_search_padding_mm": FOV_SEARCH_PADDING_MM,
            },
        )

    @staticmethod
    def _nearest_ventricle_label(
        registered_ventricles: NDArray[np.uint8], affine: NDArray[np.float64],
        maximum_distance_mm: float = float("inf"),
    ) -> NDArray[np.uint8]:
        """Label of the physically nearest registered ventricle for every voxel.

        Voxels farther than ``maximum_distance_mm`` from every registered
        ventricle get 0. Distances need an orthogonal grid, so a sheared
        (gantry-tilt) scan is measured on its working grid and the answer is
        mapped back.
        """
        grid = working_grid(registered_ventricles.shape, affine)
        working = to_working(registered_ventricles, grid, order=0, cval=0)
        distance, indices = distance_transform_edt(
            working == 0, sampling=grid.working_spacing, return_indices=True,
        )
        nearest = working[tuple(indices)]
        del indices
        nearest[distance > maximum_distance_mm] = 0
        return np.asarray(to_native(nearest, grid, order=0, cval=0))

    @staticmethod
    def _fov_coverage(fixed: Any, moving_labels: Any, transform: Any) -> dict[int, float | None]:
        """Fraction of each registered atlas region lying inside the scan grid.

        The registered atlas is resampled once (nearest neighbour, uint8) onto
        a coarse grid that shares the scan's direction, has about
        ``FOV_SAMPLE_SPACING_MM`` spacing and extends ``FOV_SEARCH_PADDING_MM``
        beyond the scan on every side. ``None`` means the region was not found
        anywhere in that search volume. Coarse sampling makes this an estimate.
        """
        import SimpleITK as sitk

        size = np.asarray(fixed.GetSize(), dtype=int)
        spacing = np.asarray(fixed.GetSpacing(), dtype=float)
        direction = np.asarray(fixed.GetDirection(), dtype=float).reshape(3, 3)
        origin = np.asarray(fixed.GetOrigin(), dtype=float)
        step = np.maximum(1, np.rint(FOV_SAMPLE_SPACING_MM / spacing)).astype(int)
        coarse_spacing = spacing * step
        padding = np.ceil(FOV_SEARCH_PADDING_MM / coarse_spacing).astype(int)
        blocks = np.ceil(size / step).astype(int)
        coarse_size = blocks + 2 * padding
        # Coarse voxel m sits on scan voxel index (m - padding) * step: inside
        # the scan the samples are a subset of the scan's own voxel centres,
        # so a region with no voxel in the scan never reports coverage above 0.
        first_centre = (-padding * step).astype(float)
        reference = sitk.Image([int(value) for value in coarse_size], sitk.sitkUInt8)
        reference.SetSpacing(tuple(float(value) for value in coarse_spacing))
        reference.SetDirection(tuple(direction.ravel()))
        reference.SetOrigin(tuple(float(v) for v in origin + direction @ (first_centre * spacing)))
        coarse = sitk.GetArrayFromImage(sitk.Resample(
            moving_labels, reference, transform, sitk.sitkNearestNeighbor, 0, sitk.sitkUInt8
        )).transpose(2, 1, 0)
        inside_axes = []
        for axis in range(3):
            centre = first_centre[axis] + np.arange(coarse_size[axis]) * step[axis]
            inside_axes.append((centre >= 0) & (centre <= size[axis] - 1))
        inside = (
            inside_axes[0][:, None, None] & inside_axes[1][None, :, None]
            & inside_axes[2][None, None, :]
        )
        total = np.bincount(coarse.ravel(), minlength=15)
        within = np.bincount(coarse[inside], minlength=15)
        return {
            region_id: (
                round(float(within[region_id]) / float(total[region_id]), 6)
                if total[region_id] else None
            )
            for region_id in HIJDRA_LABELS
        }
