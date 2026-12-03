"""Independently recompute frozen replication metrics from all output masks."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import nibabel as nib
import numpy as np

from research.tools.test_swin_checkpoint import sha256


def verify(root: Path) -> dict:
    spec = json.loads((root / "run_spec.json").read_text())
    spec_hash = spec.pop("run_spec_sha256")
    actual = hashlib.sha256(
        json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if actual != spec_hash:
        raise ValueError("run specification checksum mismatch")
    records = json.loads((root / "records.json").read_text())
    expected = {case["case_id"]: case for case in spec["cases"]}
    if len(records) != 100 or len(expected) != 100:
        raise ValueError("full cohort required")
    ids = [record["case_id"] for record in records]
    if len(set(ids)) != 100 or set(ids) != set(expected):
        raise ValueError("case denominator mismatch")
    verified = []
    failures = []
    for record in records:
        case_id = record["case_id"]
        case = expected[case_id]
        if record["run_spec_sha256"] != spec_hash:
            raise ValueError(f"{case_id}: mixed specification")
        if record["status"] == "failed":
            failures.append(case_id)
            continue
        if record["status"] != "completed":
            raise ValueError(f"{case_id}: nonterminal status")
        if record["checkpoint_sha256"] != spec["checkpoint_sha256"]:
            raise ValueError(f"{case_id}: checkpoint mismatch")
        if record["runner_sha256"] != spec["runner_sha256"]:
            raise ValueError(f"{case_id}: runner mismatch")
        for field, path in [
            ("input_sha256", Path(case["image"])),
            ("reference_sha256", Path(case["reference"])),
            ("output_sha256", root / case_id / "segmentation.nii.gz"),
        ]:
            if sha256(path) != record[field]:
                raise ValueError(f"{case_id}: {field} mismatch")
            if field in case and case[field] != record[field]:
                raise ValueError(f"{case_id}: frozen source mismatch")
        image = nib.load(case["image"])
        reference = nib.load(case["reference"])
        prediction = nib.load(root / case_id / "segmentation.nii.gz")
        for value in (reference, prediction):
            if value.shape != image.shape or not np.allclose(
                value.affine, image.affine, atol=1e-4, rtol=0
            ):
                raise ValueError(f"{case_id}: geometry mismatch")
            if not set(np.unique(np.asarray(value.dataobj))).issubset({0, 1}):
                raise ValueError(f"{case_id}: nonbinary mask")
        truth = np.asarray(reference.dataobj) == 1
        pred = np.asarray(prediction.dataobj) == 1
        tp = int(np.count_nonzero(truth & pred))
        nr, npred = int(truth.sum()), int(pred.sum())
        voxel_ml = abs(float(np.linalg.det(image.affine[:3, :3]))) / 1000
        recomputed = {
            "dice": 2 * tp / (nr + npred) if nr + npred else 1.0,
            "precision": tp / npred if npred else (1.0 if not nr else 0.0),
            "recall": tp / nr if nr else 1.0,
            "reference_ml": nr * voxel_ml, "prediction_ml": npred * voxel_ml,
        }
        for metric, value in recomputed.items():
            if not np.isclose(record[metric], value, atol=1e-10, rtol=0):
                raise ValueError(f"{case_id}: {metric} mismatch")
        verified.append(case_id)
    return {
        "status": "verified", "attempted": 100, "verified_completed": len(verified),
        "failed": len(failures), "failed_ids": failures,
        "run_spec_sha256": spec_hash,
        "records_sha256": sha256(root / "records.json"),
        "verifier_sha256": sha256(Path(__file__)),
        "independent_validation": False,
        "scope": "artifact integrity, geometry, and recomputed binary overlap only",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    result = verify(args.root)
    with (args.root / "artifact_audit.json").open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    print(json.dumps(result, indent=2))
