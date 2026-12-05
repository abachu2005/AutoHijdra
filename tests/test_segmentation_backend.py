from pathlib import Path
import sys
import threading

import numpy as np
import pytest

from autohijdra.runtime import FailureCode, PipelineFailure, sha256_file
from autohijdra.segmentation import NnUNetBackend, NnUNetConfig
from autohijdra.volume import Volume


def backend_fixture(tmp_path: Path, script_body: str) -> tuple[NnUNetBackend, Path]:
    script = tmp_path / "nnUNetv2_predict.py"
    script.write_text(script_body, encoding="utf-8")
    checkpoint = (
        tmp_path / "results" / "Dataset001_test"
        / "nnUNetTrainer__nnUNetPlans__3d_fullres"
        / "fold_0" / "checkpoint.pth"
    )
    checkpoint.parent.mkdir(parents=True)
    checkpoint.write_bytes(b"verified model")
    config = NnUNetConfig(
        executable=sys.executable,
        dataset="001",
        fold="0",
        checkpoint_name=checkpoint.name,
        environment={"nnUNet_results": str(tmp_path / "results")},
        timeout_seconds=5,
    )
    files = {checkpoint: sha256_file(checkpoint)}
    for name in ("plans.json", "dataset.json"):
        path = checkpoint.parent.parent / name
        path.write_text("{}", encoding="utf-8")
        files[path] = sha256_file(path)
    backend = NnUNetBackend(config, files)
    command = backend.command
    # Use the actual test interpreter on every platform, not a Unix shebang.
    backend.command = lambda *args, **kwargs: [
        sys.executable, str(script), *command(*args, **kwargs)[1:],
    ]
    return backend, checkpoint


def test_inference_binds_checkpoint_and_persists_prediction(tmp_path: Path) -> None:
    backend, checkpoint = backend_fixture(
        tmp_path,
        """
import pathlib, shutil, sys
args = sys.argv
source = next(pathlib.Path(args[args.index("-i") + 1]).glob("*.nii.gz"))
output = pathlib.Path(args[args.index("-o") + 1])
shutil.copyfile(source, output / "case.nii.gz")
""",
    )
    artifact_dir = tmp_path / "artifacts"
    result = backend.segment(
        Volume(np.zeros((4, 4, 4), dtype=np.int16), np.eye(4)),
        artifact_directory=artifact_dir,
    )
    assert Path(result.metadata["prediction_path"]).is_file()
    assert result.metadata["model_provenance"]["checkpoint"] == str(checkpoint)
    assert (artifact_dir / "inference.json").is_file()
    assert len(result.metadata["model_provenance"]["companion_files"]) == 2


@pytest.mark.parametrize("name", ["plans.json", "dataset.json"])
@pytest.mark.parametrize("fault", ["missing", "modified", "unverified"])
def test_companion_metadata_fails_closed(tmp_path, name, fault):
    backend, checkpoint = backend_fixture(tmp_path, "raise AssertionError('must not run')")
    companion = checkpoint.parent.parent / name
    if fault == "missing":
        companion.unlink()
    elif fault == "modified":
        companion.write_text('{"changed":true}', encoding="utf-8")
    else:
        del backend.model_files[companion]
    with pytest.raises(PipelineFailure) as error:
        backend.run(tmp_path / "inputs", tmp_path / "outputs")
    assert error.value.code is (
        FailureCode.CHECKSUM_MISMATCH if fault == "modified"
        else FailureCode.MODEL_UNAVAILABLE
    )


def test_unexpected_prediction_label_is_rejected(tmp_path: Path) -> None:
    backend, _ = backend_fixture(
        tmp_path,
        """
import nibabel as nib, pathlib, sys
import numpy as np
args = sys.argv
source = next(pathlib.Path(args[args.index("-i") + 1]).glob("*.nii.gz"))
image = nib.load(str(source))
output = pathlib.Path(args[args.index("-o") + 1]) / "case.nii.gz"
nib.save(nib.Nifti1Image(np.full(image.shape, 99, dtype=np.int16), image.affine), str(output))
""",
    )
    with pytest.raises(PipelineFailure) as captured:
        backend.segment(Volume(np.zeros((2, 2, 2)), np.eye(4)))
    assert captured.value.code is FailureCode.PROCESS_FAILED


def test_pre_cancelled_inference_terminates(tmp_path: Path) -> None:
    backend, _ = backend_fixture(
        tmp_path,
        """
import time
time.sleep(30)
""",
    )
    cancelled = threading.Event()
    cancelled.set()
    with pytest.raises(PipelineFailure) as captured:
        backend.segment(
            Volume(np.zeros((2, 2, 2)), np.eye(4)),
            cancel_event=cancelled,
        )
    assert captured.value.code is FailureCode.CANCELLED


# What nnU-Net's SimpleITK reader/writer does with one case: ITK refuses a
# NIfTI whose direction cosines are not orthonormal, so reading the staged
# file is itself the assertion that staging removed the shear.
ITK_PREDICTOR = """
import pathlib, sys
import numpy as np
import SimpleITK as sitk
args = sys.argv
source = next(pathlib.Path(args[args.index("-i") + 1]).glob("*.nii.gz"))
image = sitk.ReadImage(str(source))
direction = np.array(image.GetDirection()).reshape(3, 3)
assert np.allclose(direction.T @ direction, np.eye(3), atol=1e-6), direction
labels = (sitk.GetArrayFromImage(image) > 50).astype(np.uint8)
labels[sitk.GetArrayFromImage(image) > 150] = 3
prediction = sitk.GetImageFromArray(labels)
prediction.CopyInformation(image)
sitk.WriteImage(prediction, str(pathlib.Path(args[args.index("-o") + 1]) / "case.nii.gz"))
"""


def tilted_ct(shift_voxels: float) -> tuple[Volume, np.ndarray]:
    """A CT stored with gantry tilt: each 3 mm slice is displaced
    ``shift_voxels`` in-plane voxels along y. Blood-like and ventricle-like
    blobs give the fake model something to label."""
    affine = np.eye(4)
    affine[:3, 0] = (-0.5, 0.0, 0.0)
    affine[:3, 1] = (0.0, 0.5, 0.0)
    affine[:3, 2] = (0.0, 0.5 * shift_voxels, 3.0)
    affine[:3, 3] = (64.0, -70.0, -20.0)
    shape = (40, 48, 12)
    data = np.zeros(shape, dtype=np.int16)
    data[10:22, 12:30, 3:9] = 80
    data[26:34, 20:36, 2:7] = 200
    expected = np.zeros(shape, dtype=np.int16)
    expected[data > 50] = 1
    expected[data > 150] = 3
    return Volume(data, affine), expected


def test_itk_rejects_the_sheared_grid_that_staging_must_remove(tmp_path: Path) -> None:
    import SimpleITK as sitk

    from autohijdra.io import save_nifti

    volume, _ = tilted_ct(1.0)
    save_nifti(volume, tmp_path / "native.nii.gz")
    with pytest.raises(RuntimeError, match="orthonormal"):
        sitk.ReadImage(str(tmp_path / "native.nii.gz"))


def test_tilted_ct_is_staged_orthogonally_and_labels_return_to_the_native_grid(
        tmp_path: Path) -> None:
    import json

    from autohijdra.geometry import classify_grid
    from autohijdra.io import load_nifti

    backend, _ = backend_fixture(tmp_path, ITK_PREDICTOR)
    # One whole voxel per slice (45 degrees of shear): staging moves every
    # slice by whole voxels, so the returned labels must be exact.
    volume, expected = tilted_ct(1.0)
    assert classify_grid(volume.affine).kind == "sheared"
    artifact_dir = tmp_path / "artifacts"
    result = backend.segment(volume, artifact_directory=artifact_dir)

    assert result.labels.shape == volume.shape and result.labels.dtype == np.int16
    np.testing.assert_array_equal(result.affine, volume.affine)
    np.testing.assert_array_equal(result.labels, expected)
    normalization = result.metadata["geometry_normalization"]
    assert normalization["mode"] == "resampled" and normalization["grid_kind"] == "sheared"
    assert normalization["shear_angle_degrees"] == pytest.approx(
        np.degrees(np.arctan2(0.5, 3.0)))
    assert normalization["native_shape"] == [40, 48, 12]
    assert normalization["working_shape"] == [40, 48 + 11, 12]
    assert normalization["interpolation"]["ct_to_working_order"] == 1
    assert normalization["interpolation"]["labels_to_native_order"] == 0

    # The saved artifact is on the native grid, so every downstream consumer
    # (localization, measurement, the viewer) sees the source geometry.
    saved = load_nifti(Path(result.metadata["prediction_path"]))
    np.testing.assert_array_equal(saved.data, expected)
    np.testing.assert_allclose(saved.affine, volume.affine, atol=1e-5)
    volume.validate_mask(saved)
    recorded = json.loads((artifact_dir / "inference.json").read_text())
    assert recorded["geometry_normalization"] == json.loads(json.dumps(normalization))
    assert recorded["checkpoint_sha256"] == result.metadata["model_provenance"]["checkpoint_sha256"]


def test_fractional_tilt_labels_differ_from_native_only_at_boundaries(tmp_path: Path) -> None:
    """Realistic tilt (0.42 voxel per slice, about 4 degrees at this spacing):
    CT is interpolated linearly, so labels can differ at blob edges only."""
    backend, _ = backend_fixture(tmp_path, ITK_PREDICTOR)
    volume, expected = tilted_ct(0.42)
    result = backend.segment(volume)
    np.testing.assert_array_equal(result.affine, volume.affine)
    assert result.metadata["geometry_normalization"]["mode"] == "resampled"
    for label in (1, 3):
        truth, found = expected == label, result.labels == label
        dice = 2 * np.count_nonzero(truth & found) / (truth.sum() + found.sum())
        assert dice >= 0.97
        assert abs(int(found.sum()) - int(truth.sum())) <= 0.05 * int(truth.sum())
    # Disagreement is confined to voxels on a blob face along the sheared axis.
    different = np.argwhere(result.labels != expected)
    assert len(different) <= 0.02 * expected.size
    interior = np.zeros(expected.shape, dtype=bool)
    interior[11:21, 14:28, 3:9] = True
    interior[27:33, 22:34, 2:7] = True
    assert not np.any((result.labels != expected) & interior)


def test_orthogonal_ct_is_staged_unchanged(tmp_path: Path) -> None:
    backend, _ = backend_fixture(tmp_path, ITK_PREDICTOR)
    data = np.zeros((6, 7, 8), dtype=np.int16)
    data[2:4, 2:5, 3:6] = 80
    volume = Volume(data, np.diag([0.5, 0.5, 3.0, 1.0]))
    result = backend.segment(volume)
    np.testing.assert_array_equal(result.labels, (data > 50).astype(np.int16))
    np.testing.assert_allclose(result.affine, volume.affine, atol=1e-6)
    normalization = result.metadata["geometry_normalization"]
    assert normalization["mode"] == "identity" and normalization["grid_kind"] == "axis_aligned"
    assert normalization["corner_displacement_mm"] == 0
    assert normalization["working_shape"] == normalization["native_shape"] == [6, 7, 8]


def test_reported_seg_cq500_geometry_is_accepted_by_the_itk_reader(tmp_path: Path) -> None:
    """The affine reported for Seg-CQ500 (in-plane y axis tilted about 8
    degrees): its working grid is oblique, and ITK must accept it as staged
    in a float32 NIfTI header."""
    backend, _ = backend_fixture(tmp_path, ITK_PREDICTOR)
    affine = np.eye(4)
    affine[:3, :3] = np.array([[-0.4648, 0, 0], [0, 0.4603, 0.0647], [0, 0, 0.6312]]).T
    affine[:3, 3] = (110.0, -120.0, -40.0)
    data = np.zeros((48, 56, 30), dtype=np.int16)
    data[10:30, 14:40, 6:22] = 80
    data[34:44, 20:44, 4:14] = 200
    expected = np.zeros(data.shape, dtype=np.int16)
    expected[data > 50] = 1
    expected[data > 150] = 3
    result = backend.segment(Volume(data, affine))
    normalization = result.metadata["geometry_normalization"]
    assert normalization["mode"] == "resampled" and normalization["slice_preserving"]
    assert normalization["shear_angle_degrees"] == pytest.approx(8.0, abs=0.01)
    assert normalization["working_shape"] == [48, 62, 30]
    np.testing.assert_array_equal(result.affine, affine)
    for label in (1, 3):
        truth, found = expected == label, result.labels == label
        assert 2 * np.count_nonzero(truth & found) / (truth.sum() + found.sum()) >= 0.98
        assert abs(int(found.sum()) - int(truth.sum())) <= 0.03 * int(truth.sum())


def test_backend_failure_message_names_the_cause_without_local_paths(tmp_path: Path) -> None:
    """The v0.1.1 records said only 'nnU-Net exited with status 1'."""
    backend, _ = backend_fixture(
        tmp_path,
        """
import sys
sys.stderr.write("Traceback (most recent call last):\\n")
sys.stderr.write('  File "/home/someone/site-packages/reader.py", line 3\\n')
sys.stderr.write("RuntimeError: /home/someone/itk/NiftiImageIO.cxx:1980: ITK only supports "
                 "orthonormal direction cosines.\\n\\n")
sys.exit(1)
""",
    )
    with pytest.raises(PipelineFailure) as captured:
        backend.segment(Volume(np.zeros((2, 2, 2)), np.eye(4)))
    failure = captured.value
    assert failure.code is FailureCode.PROCESS_FAILED
    assert str(failure).startswith("nnU-Net exited with status 1: RuntimeError: ")
    assert "ITK only supports orthonormal direction cosines." in str(failure)
    assert "NiftiImageIO.cxx:1980:" in str(failure)
    assert "/home/someone" not in str(failure)
    # The complete stream is still kept for local debugging.
    assert "/home/someone/site-packages/reader.py" in failure.details["stderr"]


def test_last_error_line_handles_empty_windows_and_long_output() -> None:
    from autohijdra.segmentation.backends import ERROR_LINE_LIMIT, _last_error_line

    assert _last_error_line(None) == _last_error_line("  \n\n") == ""
    assert _last_error_line("first\nOSError: C:\\Users\\me\\model\\plans.json missing\n") == (
        "OSError: plans.json missing")
    assert len(_last_error_line("x" * 1000)) == ERROR_LINE_LIMIT
