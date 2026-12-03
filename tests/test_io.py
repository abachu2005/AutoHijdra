from pathlib import Path

import numpy as np
import pytest

from autohijdra.io.dicom import AmbiguousSeriesError, inspect_dicom_series, load_dicom_series
from autohijdra.io.nifti import load_nifti, save_nifti
from autohijdra.testing import synthetic_volume, write_synthetic_ct_series


def test_nifti_round_trip_preserves_affine(tmp_path: Path) -> None:
    volume = synthetic_volume()
    path = tmp_path / "image.nii.gz"
    save_nifti(volume, path)
    loaded = load_nifti(path)
    assert np.array_equal(loaded.data, volume.data)
    assert np.allclose(loaded.affine, volume.affine)


def test_mask_geometry_validation() -> None:
    image = synthetic_volume()
    image.validate_mask(synthetic_volume())
    with pytest.raises(ValueError, match="shape"):
        image.validate_mask(synthetic_volume((7, 8, 4)))
    shifted = image.affine.copy()
    shifted[0, 3] = 1
    with pytest.raises(ValueError, match="affine"):
        image.validate_mask(synthetic_volume(affine=shifted))


def test_dicom_selection_rejects_scout_and_requires_choice(tmp_path: Path) -> None:
    uid_a = write_synthetic_ct_series(tmp_path / "a")
    uid_b = write_synthetic_ct_series(tmp_path / "b")
    write_synthetic_ct_series(tmp_path / "scout", scout=True)
    assert {item.series_instance_uid for item in inspect_dicom_series(tmp_path)} == {
        uid_a,
        uid_b,
    }
    with pytest.raises(AmbiguousSeriesError):
        load_dicom_series(tmp_path)
    volume = load_dicom_series(tmp_path, series_instance_uid=uid_b)
    assert volume.shape == (4, 4, 3)
    assert np.allclose(volume.affine[:3, 0], [0.0, -0.5, 0.0])
    assert np.allclose(volume.affine[:3, 1], [-0.5, 0.0, 0.0])
    assert np.allclose(volume.affine[:3, 2], [0.0, 0.0, 2.0])
