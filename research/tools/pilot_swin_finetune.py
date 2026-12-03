"""Bounded output-layer adaptation feasibility test, NOT accuracy evaluation.

Uses one already-observed development case and one CT-centered patch. Training
loss is an optimization diagnostic only. No candidate weights are promoted.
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
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    import monai
    import torch
    from monai.losses import DiceCELoss
    from monai.networks.nets import SwinUNETR
    from monai.transforms import (
        Compose, LoadImaged, EnsureChannelFirstd, Spacingd,
        NormalizeIntensityd, CropForegroundd, ResizeWithPadOrCropd,
    )
    from test_swin_checkpoint import sha256

    torch.set_num_threads(2)
    torch.manual_seed(2027)
    checkpoint = args.root / "models/swin/checkpoint.pth"
    digest = sha256(checkpoint)
    if digest != "e9089fa11a75ce6c5e36ff5ab85303b3717216f37e21be5ddad0184f668e2b15":
        raise ValueError("checkpoint mismatch")
    case = args.root / "datasets/rio_hortega/subarachnoid_hemorrhage_rhuh/sah_rhuh_001"
    image, label = case / "sah_rhuh_001_ct.nii.gz", case / "sah_rhuh_001_seg.nii.gz"
    record = {
        "purpose": "one_patch_output_layer_training_feasibility_only",
        "independent_validation": False, "accuracy_improvement_established": False,
        "case_role": "previously_observed_development_case_001",
        "checkpoint_sha256": digest, "runner_sha256": sha256(Path(__file__)),
        "input_sha256": sha256(image), "reference_sha256": sha256(label),
        "torch": torch.__version__, "monai": monai.__version__,
        "patch": [64, 64, 64], "selection": "CT-centered, not label-selected",
        "optimizer": "Adam", "learning_rate": .001, "steps": 20,
        "status": "running",
    }
    def save():
        temp = args.output / "record.tmp"
        temp.write_text(json.dumps(record, indent=2) + "\n")
        temp.replace(args.output / "record.json")
    save()
    started = time.perf_counter()
    try:
        import nibabel as nib
        import numpy as np
        source_image, source_label = nib.load(image), nib.load(label)
        if source_image.shape != source_label.shape or not np.allclose(
            source_image.affine, source_label.affine, atol=1e-4, rtol=0
        ):
            raise ValueError("source label geometry mismatch")
        if not set(np.unique(source_label.get_fdata())).issubset({0, 1}):
            raise ValueError("nonbinary source annotation")
        transforms = Compose([
            LoadImaged(keys=("image", "label")),
            EnsureChannelFirstd(keys=("image", "label")),
            Spacingd(keys=("image", "label"), pixdim=(1.5, 1.5, 2.),
                     mode=("bilinear", "nearest")),
            NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
            CropForegroundd(keys=("image", "label"), source_key="image", allow_smaller=True),
            ResizeWithPadOrCropd(keys=("image", "label"), spatial_size=(64, 64, 64)),
        ])
        data = transforms({"image": str(image), "label": str(label)})
        x = data["image"].as_tensor().unsqueeze(0)
        y = data["label"].as_tensor().unsqueeze(0).long()
        model = SwinUNETR(img_size=(128, 128, 64), in_channels=1, out_channels=2,
                          feature_size=48, use_checkpoint=False, norm_name="batch")
        model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True), strict=True)
        model.eval()
        for parameter in model.parameters():
            parameter.requires_grad_(False)
        features = []
        hook = model.out.register_forward_pre_hook(
            lambda module, inputs: features.append(inputs[0].detach().clone())
        )
        feature_started = time.perf_counter()
        with torch.no_grad():
            original_logits = model(x)
        hook.remove()
        record["feature_extraction_seconds"] = time.perf_counter() - feature_started
        for parameter in model.out.parameters():
            parameter.requires_grad_(True)
        record["trainable_parameters"] = sum(
            p.numel() for p in model.parameters() if p.requires_grad
        )
        optimizer = torch.optim.Adam(model.out.parameters(), lr=.001)
        loss_fn = DiceCELoss(to_onehot_y=True, softmax=True, include_background=False)
        losses = [float(loss_fn(original_logits, y))]
        record["foreground_voxels_in_training_patch"] = int(y.sum())
        if y.sum() == 0:
            raise ValueError("fixed patch has no foreground; do not reinterpret as useful training")
        fit_started = time.perf_counter()
        for _ in range(20):
            optimizer.zero_grad()
            loss = loss_fn(model.out(features[0]), y)
            if not torch.isfinite(loss):
                raise ValueError("nonfinite training loss")
            loss.backward()
            optimizer.step()
            with torch.no_grad():
                losses.append(float(loss_fn(model.out(features[0]), y)))
        record.update(
            status="completed", fit_seconds=time.perf_counter() - fit_started,
            training_losses=losses,
            interpretation="Training-patch fit only; no held-out accuracy measured.",
        )
        # Do not save/promote a clinically misleading one-patch fitted checkpoint.
    except Exception as error:
        record.update(status="failed", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        record["runtime_seconds"] = time.perf_counter() - started
        save()
        print(json.dumps(record, indent=2), flush=True)


if __name__ == "__main__":
    main()
