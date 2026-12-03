import nibabel as nib
import numpy as np
import pytest

from autohijdra.io import load_nifti, save_nifti
from autohijdra.volume import Volume


def test_declared_meters_normalized_to_mm(tmp_path):
    path = tmp_path / "meters.nii.gz"
    image = nib.Nifti1Image(np.zeros((3, 3, 3)), np.diag([.001, .002, .003, 1]))
    image.header.set_xyzt_units("meter")
    nib.save(image, path)
    loaded = load_nifti(path)
    assert np.allclose(loaded.affine, np.diag([1, 2, 3, 1]))
    save_nifti(loaded, tmp_path / "roundtrip.nii.gz")
    assert nib.load(tmp_path / "roundtrip.nii.gz").header.get_xyzt_units()[0] == "mm"
    assert np.allclose(load_nifti(tmp_path / "roundtrip.nii.gz").affine, loaded.affine)


def test_conflicting_transforms_rejected(tmp_path):
    image = nib.Nifti1Image(np.zeros((3, 3, 3)), np.eye(4))
    image.set_qform(np.diag([-1, 1, 1, 1]), code=1)
    image.set_sform(np.eye(4), code=1)
    path = tmp_path / "conflict.nii.gz"
    nib.save(image, path)
    with pytest.raises(ValueError, match="conflicting"):
        load_nifti(path)


def test_nonfinite_image_rejected(tmp_path):
    path = tmp_path / "nan.nii.gz"
    save_nifti(Volume(np.full((3, 3, 3), np.nan), np.eye(4)), path)
    with pytest.raises(ValueError, match="nonfinite"):
        load_nifti(path)
