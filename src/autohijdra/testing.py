"""Small synthetic fixtures for downstream tests; no clinical data required."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian, generate_uid

from autohijdra.volume import Volume


def synthetic_volume(
    shape: tuple[int, int, int] = (8, 8, 4),
    affine: np.ndarray | None = None,
) -> Volume:
    geometry = np.diag([0.5, 0.5, 2.0, 1.0]) if affine is None else affine
    return Volume(np.zeros(shape, dtype=np.float32), geometry)


def write_synthetic_ct_series(
    directory: Path,
    *,
    series_uid: str | None = None,
    slices: int = 3,
    scout: bool = False,
    slice_shift_mm: tuple[float, float] = (0.0, 0.0),
) -> str:
    """Write an axial series; ``slice_shift_mm`` moves each successive slice
    origin by a constant in-plane (x, y) vector, as gantry tilt does."""
    directory.mkdir(parents=True, exist_ok=True)
    uid = series_uid or generate_uid()
    study_uid = generate_uid()
    for index in range(slices):
        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = CTImageStorage
        meta.MediaStorageSOPInstanceUID = generate_uid()
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        dataset = FileDataset(
            str(directory / f"{index:03d}.dcm"), {}, file_meta=meta, preamble=b"\0" * 128
        )
        dataset.SOPClassUID = CTImageStorage
        dataset.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
        dataset.StudyInstanceUID = study_uid
        dataset.SeriesInstanceUID = uid
        dataset.Modality = "CT"
        dataset.SeriesDescription = "SCOUT" if scout else "Synthetic head CT"
        dataset.ImageType = ["ORIGINAL", "PRIMARY", "LOCALIZER" if scout else "AXIAL"]
        dataset.Rows = dataset.Columns = 4
        dataset.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
        dataset.ImagePositionPatient = [
            index * slice_shift_mm[0], index * slice_shift_mm[1], index * 2
        ]
        dataset.PixelSpacing = [0.5, 0.5]
        dataset.SliceThickness = 2
        dataset.SamplesPerPixel = 1
        dataset.PhotometricInterpretation = "MONOCHROME2"
        dataset.BitsAllocated = dataset.BitsStored = 16
        dataset.HighBit = 15
        dataset.PixelRepresentation = 1
        dataset.PixelData = np.full((4, 4), index, dtype=np.int16).tobytes()
        dataset.save_as(dataset.filename, enforce_file_format=True)
    return uid
