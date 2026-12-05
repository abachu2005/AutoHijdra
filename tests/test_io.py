from pathlib import Path

import numpy as np
import pytest

from autohijdra.io.dicom import (
    AmbiguousSeriesError,
    DicomSeriesError,
    inspect_dicom_series,
    load_dicom_series,
)
from autohijdra.io.nifti import load_nifti, save_nifti
from autohijdra.testing import synthetic_volume, write_synthetic_ct_series
from autohijdra.volume import Volume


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


def test_mask_affine_float32_rounding_matches_but_half_millimetre_shift_does_not() -> None:
    # A realistic head CT grid whose far origin is not exactly representable in
    # float32: another tool rewriting the mask rounds it by more than 1e-5 mm.
    affine = np.array([
        [-0.4648, 0.0, 0.0, 311.7137],
        [0.0, 0.4603, 0.0, -287.4409],
        [0.0, 0.0647, 0.6312, -1012.3381],
        [0.0, 0.0, 0.0, 1.0],
    ])
    shape = (512, 512, 4)
    image = Volume(np.zeros(shape, dtype=np.int16), affine)
    rounded = affine.astype(np.float32).astype(np.float64)
    assert not np.allclose(rounded, affine, atol=1e-5, rtol=0)  # the old rule rejects it
    match = image.validate_mask(Volume(np.zeros(shape, dtype=np.uint8), rounded))
    assert match.matched
    assert 1e-5 < match.displacement_mm < match.tolerance_mm
    assert match.tolerance_mm == pytest.approx(0.01 * 0.4648)

    shifted = affine.copy()
    shifted[1, 3] += 0.5
    with pytest.raises(ValueError, match="mask affine does not match image geometry") as error:
        image.validate_mask(Volume(np.zeros(shape, dtype=np.uint8), shifted))
    assert "corner displacement 0.5 mm exceeds tolerance 0.004648 mm" in str(error.value)
    # A caller may tighten the physical tolerance, never bypass the comparison.
    with pytest.raises(ValueError, match="affine"):
        image.validate_mask(Volume(np.zeros(shape, dtype=np.uint8), rounded), fraction=1e-6)
    image.validate_mask(Volume(np.zeros(shape, dtype=np.uint8), shifted), fraction=1.1)


def test_elementwise_affine_agreement_remains_sufficient() -> None:
    # 5e-6 per voxel over 2000 voxels moves the far corner by 0.01 mm: beyond
    # 1 percent of a 0.5 mm voxel, but within the historical elementwise rule.
    affine = np.diag([0.5, 0.5, 0.5, 1.0])
    near = affine.copy()
    near[0, 0] += 5e-6
    image = Volume(np.zeros((2000, 2, 2), dtype=np.int8), affine)
    match = image.validate_mask(Volume(np.zeros((2000, 2, 2), dtype=np.int8), near))
    assert match.matched and match.displacement_mm > match.tolerance_mm
    assert "elementwise" in match.reason
    with pytest.raises(ValueError, match="affine"):
        image.validate_mask(Volume(np.zeros((2000, 2, 2), dtype=np.int8), near), atol=1e-7)


def test_tilted_dicom_series_loads_with_a_sheared_affine(tmp_path: Path) -> None:
    from autohijdra.geometry import classify_grid

    write_synthetic_ct_series(tmp_path / "straight", slices=5)
    straight = load_dicom_series(tmp_path / "straight")
    # Untilted series: exactly the affine produced before tilt support.
    np.testing.assert_array_equal(straight.affine, np.array([
        [0.0, -0.5, 0.0, 0.0], [-0.5, 0.0, 0.0, 0.0], [0.0, 0.0, 2.0, 0.0], [0.0, 0.0, 0.0, 1.0],
    ]))
    assert classify_grid(straight.affine).kind == "axis_aligned"

    # Each 2 mm slice is shifted 1 mm along the patient y axis (gantry tilt).
    write_synthetic_ct_series(tmp_path / "tilted", slices=5, slice_shift_mm=(0.0, 1.0))
    tilted = load_dicom_series(tmp_path / "tilted")
    assert tilted.shape == straight.shape == (4, 4, 5)
    np.testing.assert_array_equal(tilted.data, straight.data)
    np.testing.assert_array_equal(tilted.affine[:3, :2], straight.affine[:3, :2])
    # LPS step (0, 1, 2) becomes RAS (0, -1, 2).
    np.testing.assert_allclose(tilted.affine[:3, 2], [0.0, -1.0, 2.0], atol=1e-12)
    grid = classify_grid(tilted.affine)
    assert grid.kind == "sheared"
    assert grid.shear_angle_degrees == pytest.approx(np.degrees(np.arctan2(1.0, 2.0)))
    assert grid.spacing == pytest.approx((0.5, 0.5, np.hypot(1.0, 2.0)))
    # The physical voxel volume is the untilted one: shear does not change it.
    assert abs(np.linalg.det(tilted.affine[:3, :3])) == pytest.approx(0.5)

    write_synthetic_ct_series(tmp_path / "oblique-shift", slices=4, slice_shift_mm=(-0.7, 0.4))
    both = load_dicom_series(tmp_path / "oblique-shift")
    np.testing.assert_allclose(both.affine[:3, 2], [0.7, -0.4, 2.0], atol=1e-12)


def test_small_drift_keeps_the_untilted_affine_and_irregular_drift_is_rejected(
        tmp_path: Path) -> None:
    import pydicom

    # Total in-plane drift below the 0.25 mm origin tolerance was accepted
    # before as an untilted stack and still yields exactly that affine.
    write_synthetic_ct_series(tmp_path / "drift", slices=3, slice_shift_mm=(0.0, 0.1))
    drift = load_dicom_series(tmp_path / "drift")
    np.testing.assert_array_equal(drift.affine[:3, 2], [0.0, 0.0, 2.0])

    # A single displaced slice is not a constant per-slice shift.
    write_synthetic_ct_series(tmp_path / "kink", slices=5, slice_shift_mm=(0.0, 1.0))
    middle = tmp_path / "kink" / "002.dcm"
    dataset = pydicom.dcmread(middle)
    dataset.ImagePositionPatient = [0.0, 3.5, 4.0]
    dataset.save_as(middle, enforce_file_format=True)
    with pytest.raises(DicomSeriesError, match="drift in-plane irregularly"):
        load_dicom_series(tmp_path / "kink")

    # Quadratic (curved) drift keeps every step close to its neighbours but is
    # not linear overall.
    write_synthetic_ct_series(tmp_path / "curved", slices=7)
    for index in range(7):
        path = tmp_path / "curved" / f"{index:03d}.dcm"
        dataset = pydicom.dcmread(path)
        dataset.ImagePositionPatient = [0.0, 0.12 * index * index, 2.0 * index]
        dataset.save_as(path, enforce_file_format=True)
    with pytest.raises(DicomSeriesError, match="drift in-plane irregularly"):
        load_dicom_series(tmp_path / "curved")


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
