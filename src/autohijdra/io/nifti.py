"""NIfTI loading and saving without losing affine geometry."""

from pathlib import Path

import nibabel as nib
import numpy as np

from autohijdra.volume import Volume


def load_nifti(path: Path) -> Volume:
    image = nib.load(str(path))
    qform, qcode = image.get_qform(coded=True)
    sform, scode = image.get_sform(coded=True)
    if qcode and scode and not np.allclose(qform, sform, atol=1e-3, rtol=1e-5):
        raise ValueError("conflicting NIfTI qform and sform; resolve geometry before review")
    data = np.asanyarray(image.dataobj)
    if not np.isfinite(data).all():
        raise ValueError("NIfTI contains nonfinite intensities or labels")
    affine = np.asarray(image.affine, dtype=np.float64).copy()
    spatial_unit = image.header.get_xyzt_units()[0]
    # Unknown units follow the legacy mm convention; explicitly declared units
    # are converted before brush sizing and physical measurements.
    factor = {"meter": 1000.0, "micron": 0.001}.get(spatial_unit, 1.0)
    affine[:3, :] *= factor
    return Volume(data=data, affine=affine)


def save_nifti(volume: Volume, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image = nib.Nifti1Image(volume.data, volume.affine)
    image.header.set_xyzt_units("mm")
    nib.save(image, str(path))
