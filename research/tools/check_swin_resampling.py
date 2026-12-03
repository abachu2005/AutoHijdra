"""Reference-only resampling-loss diagnostic; not a model or accuracy ceiling."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/mnt/autohijdra"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    import nibabel as nib
    import numpy as np
    import torch
    from monai.data import MetaTensor
    from monai.transforms import Compose, LoadImaged, EnsureChannelFirstd, Spacingd, Invertd
    from test_swin_checkpoint import sha256

    torch.set_num_threads(1)
    results = []
    for number in (1, 2, 3, 66, 69, 78):
        case_id = f"sah_rhuh_{number:03d}"
        path = args.root / "datasets/rio_hortega/subarachnoid_hemorrhage_rhuh" / case_id / f"{case_id}_seg.nii.gz"
        baseline_path = args.root / "artifacts/swin-replication-v1" / case_id / "record.json"
        baseline = json.loads(baseline_path.read_text())
        if sha256(path) != baseline["reference_sha256"]:
            raise ValueError("reference changed")
        reference = nib.load(path)
        truth = reference.get_fdata()
        if not np.isin(truth, (0, 1)).all():
            raise ValueError("nonbinary annotation")
        truth = truth == 1
        for mode in ("nearest", "bilinear"):
            transform = Compose([
                LoadImaged(keys="label"), EnsureChannelFirstd(keys="label"),
                Spacingd(keys="label", pixdim=(1.5, 1.5, 2.), mode=mode),
            ])
            data = transform({"label": str(path)})
            data["reconstruction"] = MetaTensor(data["label"].clone())
            reconstructed = Invertd(
                keys="reconstruction", transform=transform, orig_keys="label",
                nearest_interp=(mode == "nearest"), to_tensor=True,
            )(data)["reconstruction"]
            if reconstructed.shape[1:] != truth.shape or not np.allclose(
                reconstructed.affine.numpy(), reference.affine, rtol=0, atol=1e-4
            ):
                raise ValueError("roundtrip geometry mismatch")
            mask = reconstructed[0].numpy() >= .5
            tp = int((truth & mask).sum())
            fp, fn = int((~truth & mask).sum()), int((truth & ~mask).sum())
            results.append({
                "case_id": case_id, "resampling_mode": mode,
                "reference_roundtrip_dice": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 1.,
                "roundtrip_fp_voxels": fp, "roundtrip_fn_voxels": fn,
                "baseline_model_dice": baseline["dice"],
                "reference_sha256": baseline["reference_sha256"],
            })
    result = {
        "purpose": "reference_only_resampling_loss_diagnostic",
        "not_model_predictions": True, "not_an_accuracy_upper_bound": True,
        "selection": "fixed diagnostic001-003 plus baseline-error-selected066,069,078; development only",
        "runner_sha256": sha256(Path(__file__)), "records": results,
    }
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
