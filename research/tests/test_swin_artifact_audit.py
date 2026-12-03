import hashlib
import json

import nibabel as nib
import numpy as np
import pytest

from research.tools.test_swin_checkpoint import sha256
from research.tools.verify_swin_replication import verify


def fixture(tmp_path):
    image = tmp_path / "image.nii.gz"
    reference = tmp_path / "reference.nii.gz"
    nib.save(nib.Nifti1Image(np.zeros((2, 2, 2)), np.eye(4)), image)
    nib.save(nib.Nifti1Image(np.ones((2, 2, 2)), np.eye(4)), reference)
    cases = [
        {"case_id": f"case-{number}", "image": str(image), "reference": str(reference),
         "input_sha256": sha256(image), "reference_sha256": sha256(reference)}
        for number in range(100)
    ]
    spec = {"cases": cases, "checkpoint_sha256": "a" * 64, "runner_sha256": "b" * 64}
    digest = hashlib.sha256(
        json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    (tmp_path / "run_spec.json").write_text(json.dumps({"run_spec_sha256": digest, **spec}))
    records = [{"case_id": case["case_id"], "status": "failed", "run_spec_sha256": digest}
               for case in cases]
    output = tmp_path / "case-0"
    output.mkdir()
    nib.save(nib.Nifti1Image(np.ones((2, 2, 2)), np.eye(4)), output / "segmentation.nii.gz")
    records[0].update(
        status="completed", input_sha256=sha256(image), reference_sha256=sha256(reference),
        output_sha256=sha256(output / "segmentation.nii.gz"),
        checkpoint_sha256="a" * 64, runner_sha256="b" * 64,
        dice=1., precision=1., recall=1., reference_ml=.008, prediction_ml=.008,
    )
    (tmp_path / "records.json").write_text(json.dumps(records))
    return records


def test_audit_recomputes_real_masks_and_retains_failures(tmp_path):
    fixture(tmp_path)
    result = verify(tmp_path)
    assert result["attempted"] == 100
    assert result["verified_completed"] == 1
    assert result["failed"] == 99
    assert not result["independent_validation"]


def test_audit_rejects_false_dice(tmp_path):
    records = fixture(tmp_path)
    records[0]["dice"] = .9
    (tmp_path / "records.json").write_text(json.dumps(records))
    with pytest.raises(ValueError, match="dice mismatch"):
        verify(tmp_path)


def test_audit_rejects_modified_prediction(tmp_path):
    fixture(tmp_path)
    nib.save(nib.Nifti1Image(np.zeros((2, 2, 2)), np.eye(4)),
             tmp_path / "case-0/segmentation.nii.gz")
    with pytest.raises(ValueError, match="output_sha256 mismatch"):
        verify(tmp_path)


def test_audit_rejects_denominator_loss(tmp_path):
    records = fixture(tmp_path)
    (tmp_path / "records.json").write_text(json.dumps(records[:-1]))
    with pytest.raises(ValueError, match="full cohort"):
        verify(tmp_path)
