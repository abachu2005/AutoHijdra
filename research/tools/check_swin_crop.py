"""Measure fixed-case crop coverage without changing inference or its inputs."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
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
    from monai.transforms import (
        Compose, LoadImaged, EnsureChannelFirstd, Spacingd,
        NormalizeIntensityd, CropForegroundd, Invertd,
    )
    from test_swin_checkpoint import sha256

    torch.set_num_threads(1)
    transform = Compose([
        LoadImaged(keys="image"), EnsureChannelFirstd(keys="image"),
        Spacingd(keys="image", pixdim=(1.5, 1.5, 2.), mode="bilinear"),
        NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
        CropForegroundd(keys="image", source_key="image", allow_smaller=True),
    ])
    records = []
    for number in (1, 2, 3):
        case_id = f"sah_rhuh_{number:03d}"
        case = args.root / "datasets/rio_hortega/subarachnoid_hemorrhage_rhuh" / case_id
        image_path = case / f"{case_id}_ct.nii.gz"
        reference_path = case / f"{case_id}_seg.nii.gz"
        baseline_dir = args.root / "artifacts/swin-replication-v1" / case_id
        baseline = json.loads((baseline_dir / "record.json").read_text())
        for path, key in [(image_path, "input_sha256"), (reference_path, "reference_sha256"),
                          (baseline_dir / "segmentation.nii.gz", "output_sha256")]:
            if sha256(path) != baseline[key]:
                raise ValueError(f"baseline artifact changed: {path}")
        # Construct support using the CT transform only. References are loaded
        # afterward solely to quantify excluded annotations.
        data = transform({"image": str(image_path)})
        crop_shape = list(data["image"].shape)
        bounds = {
            key: np.asarray(data[key]).tolist()
            for key in ("foreground_start_coord", "foreground_end_coord")
        }
        data["support"] = MetaTensor(torch.ones_like(data["image"]))
        restored = Invertd(
            keys="support", transform=transform, orig_keys="image",
            nearest_interp=False, to_tensor=True,
        )(data)["support"]
        image = nib.load(image_path)
        reference = nib.load(reference_path)
        prediction = nib.load(baseline_dir / "segmentation.nii.gz")
        if restored.shape[1:] != image.shape or not np.allclose(
            restored.affine.numpy(), image.affine, atol=1e-4, rtol=0
        ):
            raise ValueError("crop-support inversion geometry mismatch")
        for value in (reference, prediction):
            if value.shape != image.shape or not np.allclose(
                value.affine, image.affine, atol=1e-4, rtol=0
            ):
                raise ValueError("reference or prediction geometry mismatch")
        support = restored[0].numpy()
        truth = reference.get_fdata() == 1
        pred = prediction.get_fdata() == 1
        excluded = support <= 0
        transition = (support > 0) & (support < 1 - 1e-6)
        fn = truth & ~pred
        records.append({
            "case_id": case_id, "crop_shape": crop_shape, **bounds,
            "reference_voxels": int(truth.sum()),
            "reference_voxels_outside_crop": int((truth & excluded).sum()),
            "reference_voxels_in_crop_interpolation_boundary": int((truth & transition).sum()),
            "false_negative_voxels": int(fn.sum()),
            "false_negative_voxels_outside_crop": int((fn & excluded).sum()),
            "nonzero_ct_voxels_outside_crop": int(((image.get_fdata() != 0) & excluded).sum()),
            "input_sha256": baseline["input_sha256"],
            "reference_sha256": baseline["reference_sha256"],
        })
    payload = {
        "purpose": "development_crop_coverage_diagnostic",
        "independent_validation": False,
        "selection": "previously observed fixed cases 001-003",
        "runner_sha256": sha256(Path(__file__)), "records": records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(payload, stream, indent=2)
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
