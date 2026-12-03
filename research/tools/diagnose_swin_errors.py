"""Development-only inference comparison; never held-out validation.

Compare author-style batch-four execution and Gaussian overlapping windows
against the frozen batch-one baseline, or use --experiment mirror for
left-right logit averaging. No model retraining or label-guided threshold
selection is performed. Archived experiment scripts retain their own digests.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/mnt/autohijdra"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--experiment", choices=("parity", "mirror"), default="parity")
    args = parser.parse_args()
    args.output.mkdir(exist_ok=False, parents=True)
    import monai
    import nibabel as nib
    import numpy as np
    import torch
    from monai.data import Dataset, DataLoader, decollate_batch
    from monai.inferers import sliding_window_inference
    from monai.networks.nets import SwinUNETR
    from monai.transforms import (
        Compose, LoadImaged, EnsureChannelFirstd, Spacingd,
        NormalizeIntensityd, CropForegroundd, Invertd,
    )
    from test_swin_checkpoint import sha256

    torch.set_num_threads(2)
    torch.manual_seed(0)
    checkpoint = args.root / "models/swin/checkpoint.pth"
    digest = sha256(checkpoint)
    if digest != "e9089fa11a75ce6c5e36ff5ab85303b3717216f37e21be5ddad0184f668e2b15":
        raise ValueError("checkpoint mismatch")
    spec = {
        "purpose": "development_error_diagnosis_not_validation",
        "cases": [f"sah_rhuh_{i:03d}" for i in (1, 2, 3)],
        "variants": [
            {"name": "author_batch4", "batch": 4, "overlap": .25, "mode": "constant"},
            {"name": "gaussian_overlap50", "batch": 1, "overlap": .5, "mode": "gaussian"},
        ],
        "model_sha256": digest, "runner_sha256": sha256(Path(__file__)),
        "torch": torch.__version__, "monai": monai.__version__,
        "selection": "fixed first three cases; previously observed; development only",
    }
    if args.experiment == "mirror":
        spec["variants"] = [
            {"name": "left_right_logit_average", "batch": 1, "overlap": .25, "mode": "constant"},
        ]
        spec["averaging"] = "original and left-right reflected logits, unreflected before equal weighting"
    (args.output / "spec.json").write_text(json.dumps(spec, indent=2))
    model = SwinUNETR(
        img_size=(128, 128, 64), in_channels=1, out_channels=2,
        feature_size=48, use_checkpoint=True, norm_name="batch",
    )
    model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True), strict=True)
    model.eval()
    transform = Compose([
        LoadImaged(keys="image"), EnsureChannelFirstd(keys="image"),
        Spacingd(keys="image", pixdim=(1.5, 1.5, 2.), mode="bilinear"),
        NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
        CropForegroundd(keys="image", source_key="image", allow_smaller=True),
    ])
    inverse = Invertd(keys="pred", transform=transform, orig_keys="image",
                      nearest_interp=False, to_tensor=True)
    results = []
    for case_id in spec["cases"]:
        case = args.root / "datasets/rio_hortega/subarachnoid_hemorrhage_rhuh" / case_id
        image_path = case / f"{case_id}_ct.nii.gz"
        ref_path = case / f"{case_id}_seg.nii.gz"
        baseline_path = args.root / "artifacts/swin-replication-v1" / case_id / "segmentation.nii.gz"
        baseline_record = json.loads(baseline_path.with_name("record.json").read_text())
        for path, key in [(image_path, "input_sha256"), (ref_path, "reference_sha256"),
                          (baseline_path, "output_sha256")]:
            if sha256(path) != baseline_record[key]:
                raise ValueError(f"baseline artifact changed: {path}")
        image = nib.load(image_path)
        reference = nib.load(ref_path)
        baseline = nib.load(baseline_path)
        truth = np.asarray(reference.dataobj) == 1
        original = np.asarray(baseline.dataobj) == 1
        for variant in spec["variants"]:
            started = time.perf_counter()
            loader = DataLoader(Dataset([{"image": str(image_path)}], transform),
                                batch_size=1, num_workers=0)
            data = next(iter(loader))
            with torch.inference_mode():
                data["pred"] = sliding_window_inference(
                    data["image"], (128, 128, 64), variant["batch"], model,
                    overlap=variant["overlap"], mode=variant["mode"],
                )
                if args.experiment == "mirror":
                    # Do not assume the tensor's first spatial axis is left-right.
                    codes = nib.aff2axcodes(data["image"].affine[0].numpy())
                    spatial_axis = next(i for i, code in enumerate(codes) if code in ("L", "R"))
                    tensor_axis = spatial_axis + 2
                    mirrored = sliding_window_inference(
                        torch.flip(data["image"], (tensor_axis,)),
                        (128, 128, 64), 1, model, overlap=.25, mode="constant",
                    )
                    data["pred"] = (
                        data["pred"] + torch.flip(mirrored, (tensor_axis,))
                    ) / 2
            restored = inverse(decollate_batch(data)[0])["pred"]
            if restored.shape[1:] != image.shape or not np.allclose(
                restored.affine.numpy(), image.affine, rtol=0, atol=1e-4
            ):
                raise ValueError("inverse geometry mismatch")
            pred = restored.argmax(dim=0).numpy().astype(np.uint8)
            destination = args.output / f"{case_id}-{variant['name']}.nii.gz"
            nib.save(nib.Nifti1Image(pred, image.affine), destination)
            positive = pred == 1
            tp = int((positive & truth).sum())
            fp = int((positive & ~truth).sum())
            fn = int((~positive & truth).sum())
            denominator = int(positive.sum()) + int(truth.sum())
            record = {
                "case_id": case_id, "variant": variant["name"],
                "dice": 2 * tp / denominator if denominator else 1.,
                "baseline_dice": baseline_record["dice"],
                "false_positive_voxels": fp, "false_negative_voxels": fn,
                "changed_voxels_from_baseline": int((positive != original).sum()),
                "runtime_seconds": time.perf_counter() - started,
                "output_sha256": sha256(destination),
                "input_sha256": baseline_record["input_sha256"],
                "reference_sha256": baseline_record["reference_sha256"],
                "independent_validation": False,
            }
            results.append(record)
            (args.output / "results.json").write_text(json.dumps(results, indent=2))
            print(json.dumps(record), flush=True)


if __name__ == "__main__":
    main()
