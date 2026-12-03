"""Ten-step spatial-decoder feasibility probe; not accuracy validation."""
from __future__ import annotations

import argparse
import json
import resource
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/mnt/autohijdra"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    record = {"purpose": "decoder_training_feasibility", "status": "running",
              "independent_validation": False, "accuracy_improvement_established": False}
    def save():
        tmp = args.output / "record.tmp"
        tmp.write_text(json.dumps(record, indent=2) + "\n")
        tmp.replace(args.output / "record.json")
    save()
    started = time.perf_counter()
    try:
        import monai
        import torch
        from monai.networks.nets import SwinUNETR
        from monai.losses import DiceCELoss
        from monai.transforms import (
            Compose, LoadImaged, EnsureChannelFirstd, Spacingd,
            NormalizeIntensityd, CropForegroundd, ResizeWithPadOrCropd,
        )
        from test_swin_checkpoint import sha256
        import hashlib
        torch.set_num_threads(4)
        torch.manual_seed(2027)
        checkpoint = args.root / "models/swin/checkpoint.pth"
        digest = sha256(checkpoint)
        if digest != "e9089fa11a75ce6c5e36ff5ab85303b3717216f37e21be5ddad0184f668e2b15":
            raise ValueError("checkpoint mismatch")
        case = args.root / "datasets/rio_hortega/subarachnoid_hemorrhage_rhuh/sah_rhuh_001"
        image, label = case / "sah_rhuh_001_ct.nii.gz", case / "sah_rhuh_001_seg.nii.gz"
        record.update(checkpoint_sha256=digest, runner_sha256=sha256(Path(__file__)),
                      input_sha256=sha256(image), reference_sha256=sha256(label),
                      torch=torch.__version__, monai=monai.__version__,
                      steps=10, optimizer="AdamW", learning_rate=.0001)
        import nibabel as nib
        import numpy as np
        im, lab = nib.load(image), nib.load(label)
        if im.shape != lab.shape or not np.allclose(im.affine, lab.affine, atol=1e-4, rtol=0):
            raise ValueError("source geometry mismatch")
        if not np.isin(lab.get_fdata(), [0, 1]).all():
            raise ValueError("nonbinary reference")
        data = Compose([
            LoadImaged(keys=("image", "label")), EnsureChannelFirstd(keys=("image", "label")),
            Spacingd(keys=("image", "label"), pixdim=(1.5, 1.5, 2.), mode=("bilinear", "nearest")),
            NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
            CropForegroundd(keys=("image", "label"), source_key="image", allow_smaller=True),
            ResizeWithPadOrCropd(keys=("image", "label"), spatial_size=(64, 64, 64)),
        ])({"image": str(image), "label": str(label)})
        x, y = data["image"].as_tensor()[None], data["label"].as_tensor()[None].long()
        model = SwinUNETR(img_size=(128, 128, 64), in_channels=1, out_channels=2,
                          feature_size=48, use_checkpoint=False, norm_name="batch")
        model.load_state_dict(torch.load(checkpoint, weights_only=True, map_location="cpu"), strict=True)
        model.eval()
        for name, param in model.named_parameters():
            param.requires_grad_(name.startswith(("decoder1.", "out.")))
        def immutable_digest():
            digest = hashlib.sha256()
            for name, param in sorted(model.state_dict().items()):
                if not name.startswith(("decoder1.", "out.")) or name in dict(model.named_buffers()):
                    digest.update(name.encode())
                    digest.update(param.detach().numpy().tobytes())
            return digest.hexdigest()
        before = immutable_digest()
        features = []
        hook = model.decoder1.register_forward_pre_hook(
            lambda module, inputs: features.append(tuple(t.detach().clone() for t in inputs))
        )
        with torch.no_grad():
            original = model(x)
        hook.remove()
        with torch.no_grad():
            replay = model.out(model.decoder1(*features[0]))
        if not torch.allclose(replay, original, rtol=1e-5, atol=1e-6):
            raise ValueError("cached decoder replay differs from full model")
        record["cache_parity_max_abs"] = float((replay-original).abs().max())
        record["trainable_parameters"] = sum(p.numel() for p in model.parameters() if p.requires_grad)
        optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=1e-4)
        loss_fn = DiceCELoss(to_onehot_y=True, softmax=True, include_background=False)
        losses, durations = [], []
        for _ in range(10):
            step = time.perf_counter()
            optimizer.zero_grad(set_to_none=True)
            loss = loss_fn(model.out(model.decoder1(*features[0])), y)
            if not torch.isfinite(loss):
                raise ValueError("nonfinite loss")
            loss.backward()
            optimizer.step()
            losses.append(float(loss.detach()))
            durations.append(time.perf_counter() - step)
        if immutable_digest() != before:
            raise ValueError("frozen backbone or normalization buffers changed")
        record.update(status="completed", training_losses=losses, step_seconds=durations,
                      frozen_backbone_and_buffers_unchanged=True,
                      peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                      saved_candidate=False)
    except BaseException as error:
        record.update(status="failed", error=str(error))
        raise
    finally:
        record["runtime_seconds"] = time.perf_counter() - started
        save()
        print(json.dumps(record, indent=2), flush=True)


if __name__ == "__main__":
    main()
