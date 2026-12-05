"""Conservative inspection and loading of conventional single-frame CT series."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np
import pydicom
from pydicom.dataset import Dataset
from pydicom.uid import EnhancedCTImageStorage

from autohijdra.volume import Volume


#: Largest deviation (mm) of a slice origin, or of one slice-to-slice origin
#: step, from the regular (straight or linearly tilted) stack model.
ORIGIN_TOLERANCE_MM = 0.25


class DicomSeriesError(ValueError):
    pass


class AmbiguousSeriesError(DicomSeriesError):
    pass


@dataclass(frozen=True, slots=True)
class DicomSeries:
    series_instance_uid: str
    files: tuple[Path, ...]
    description: str | None = None
    study_instance_uid: str | None = None
    slice_count: int = 0


def _is_scout(dataset: Dataset) -> bool:
    image_type = "\\".join(str(value) for value in dataset.get("ImageType", []))
    text = f"{image_type} {dataset.get('SeriesDescription', '')}".upper()
    return any(marker in text for marker in ("LOCALIZER", "SCOUT", "TOPOGRAM"))


def _valid_header(dataset: Dataset, *, require_pixels: bool = True) -> bool:
    required = ("SeriesInstanceUID", "ImageOrientationPatient", "ImagePositionPatient",
                "PixelSpacing", "Rows", "Columns")
    return (
        dataset.get("Modality") == "CT"
        and dataset.get("SOPClassUID") != EnhancedCTImageStorage
        and not _is_scout(dataset)
        and int(dataset.get("NumberOfFrames", 1)) == 1
        and all(tag in dataset for tag in required)
        and (not require_pixels or "PixelData" in dataset)
    )


def inspect_dicom_series(source: Path | Iterable[Path]) -> tuple[DicomSeries, ...]:
    paths = (
        sorted(path for path in source.rglob("*") if path.is_file())
        if isinstance(source, Path) and source.is_dir()
        else [source] if isinstance(source, Path)
        else sorted(source)
    )
    grouped: dict[str, list[Path]] = defaultdict(list)
    descriptions: dict[str, str | None] = {}
    studies: dict[str, str | None] = {}
    for path in paths:
        try:
            dataset = pydicom.dcmread(path, stop_before_pixels=True)
        except Exception:
            continue
        if not _valid_header(dataset, require_pixels=False):
            continue
        uid = str(dataset.SeriesInstanceUID)
        grouped[uid].append(path)
        descriptions[uid] = (
            str(dataset.SeriesDescription) if "SeriesDescription" in dataset else None
        )
        studies[uid] = (
            str(dataset.StudyInstanceUID) if "StudyInstanceUID" in dataset else None
        )
    return tuple(
        DicomSeries(
            uid,
            tuple(files),
            descriptions[uid],
            study_instance_uid=studies[uid],
            slice_count=len(files),
        )
        for uid, files in sorted(grouped.items())
    )


def _vector(dataset: Dataset, name: str, size: int) -> np.ndarray:
    try:
        vector = np.asarray(getattr(dataset, name), dtype=np.float64)
    except (AttributeError, TypeError, ValueError) as exc:
        raise DicomSeriesError(f"invalid {name}") from exc
    if vector.shape != (size,) or not np.isfinite(vector).all():
        raise DicomSeriesError(f"invalid {name}")
    return vector


def load_dicom_series(
    source: Path | Iterable[Path], *, series_instance_uid: str | None = None
) -> Volume:
    series = inspect_dicom_series(source)
    if not series:
        raise DicomSeriesError("no supported conventional CT series found")
    if series_instance_uid is None:
        if len(series) != 1:
            raise AmbiguousSeriesError(
                "multiple CT series found; select series_instance_uid explicitly"
            )
        selected = series[0]
    else:
        matches = [item for item in series if item.series_instance_uid == series_instance_uid]
        if not matches:
            raise DicomSeriesError(f"series not found: {series_instance_uid}")
        selected = matches[0]

    datasets = [pydicom.dcmread(path) for path in selected.files]
    first = datasets[0]
    orientation = _vector(first, "ImageOrientationPatient", 6)
    row_direction, column_direction = orientation[:3], orientation[3:]
    if (
        not np.isclose(np.linalg.norm(row_direction), 1.0, atol=1e-4)
        or not np.isclose(np.linalg.norm(column_direction), 1.0, atol=1e-4)
        or not np.isclose(np.dot(row_direction, column_direction), 0.0, atol=1e-4)
    ):
        raise DicomSeriesError("invalid image orientation")
    normal = np.cross(row_direction, column_direction)
    pixel_spacing = _vector(first, "PixelSpacing", 2)
    if np.any(pixel_spacing <= 0):
        raise DicomSeriesError("pixel spacing must be positive")

    positions: list[float] = []
    origins: list[np.ndarray] = []
    for dataset in datasets:
        if int(dataset.Rows) != int(first.Rows) or int(dataset.Columns) != int(first.Columns):
            raise DicomSeriesError("inconsistent slice dimensions")
        if not np.allclose(_vector(dataset, "ImageOrientationPatient", 6), orientation, atol=1e-4):
            raise DicomSeriesError("inconsistent slice orientation")
        if not np.allclose(_vector(dataset, "PixelSpacing", 2), pixel_spacing, atol=1e-5):
            raise DicomSeriesError("inconsistent pixel spacing")
        position = _vector(dataset, "ImagePositionPatient", 3)
        origins.append(position)
        positions.append(float(np.dot(position, normal)))

    order = np.argsort(positions)
    ordered_positions = np.asarray(positions)[order]
    # Per-slice origin step in LPS. Along the slice normal for a conventional
    # series; with an added constant in-plane component for gantry tilt.
    slice_step: np.ndarray | None = None
    if len(datasets) > 1:
        gaps = np.diff(ordered_positions)
        if np.any(gaps <= 1e-4) or not np.allclose(gaps, np.median(gaps), rtol=0.05, atol=0.1):
            raise DicomSeriesError("duplicate or irregular slice positions")
        slice_spacing = float(np.median(gaps))
        ordered_origins = np.asarray(origins)[order]
        expected = ordered_origins[0] + np.outer(
            ordered_positions - ordered_positions[0], normal
        )
        if not np.allclose(ordered_origins, expected, rtol=0, atol=ORIGIN_TOLERANCE_MM):
            # Gantry tilt: every slice origin moves by one constant vector, so
            # the stacking axis is that vector, not the slice normal.
            steps = np.diff(ordered_origins, axis=0)
            mean_step = steps.mean(axis=0)
            along_normal = float(np.dot(mean_step, normal))
            linear = ordered_origins[0] + np.outer(
                (ordered_positions - ordered_positions[0]) / along_normal, mean_step
            )
            if (
                along_normal <= 1e-4
                or not np.allclose(steps, mean_step, rtol=0, atol=ORIGIN_TOLERANCE_MM)
                or not np.allclose(ordered_origins, linear, rtol=0, atol=ORIGIN_TOLERANCE_MM)
            ):
                raise DicomSeriesError(
                    "slice origins drift in-plane irregularly; only a constant "
                    "per-slice shift (gantry tilt) is supported"
                )
            slice_step = mean_step
    else:
        try:
            slice_spacing = float(first.SpacingBetweenSlices)
        except (AttributeError, TypeError, ValueError):
            slice_spacing = float(first.get("SliceThickness", 0))
        if slice_spacing <= 0:
            raise DicomSeriesError("single slice has no valid slice spacing")

    arrays = []
    for index in order:
        dataset = datasets[int(index)]
        pixels = dataset.pixel_array.astype(np.float32)
        pixels *= float(dataset.get("RescaleSlope", 1))
        pixels += float(dataset.get("RescaleIntercept", 0))
        arrays.append(pixels)
    data = np.stack(arrays, axis=2)

    # DICOM patient coordinates are LPS; NIfTI convention is RAS.
    origin = _vector(datasets[int(order[0])], "ImagePositionPatient", 3)
    affine_lps = np.eye(4, dtype=np.float64)
    affine_lps[:3, 0] = column_direction * pixel_spacing[0]
    affine_lps[:3, 1] = row_direction * pixel_spacing[1]
    # A sheared third column records gantry tilt exactly; no pixel is resampled.
    affine_lps[:3, 2] = normal * slice_spacing if slice_step is None else slice_step
    affine_lps[:3, 3] = origin
    lps_to_ras = np.diag([-1.0, -1.0, 1.0, 1.0])
    return Volume(data=data, affine=lps_to_ras @ affine_lps)
