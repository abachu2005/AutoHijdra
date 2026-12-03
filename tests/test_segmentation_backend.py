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
