"""Bounded research-only Swin checkpoint smoke evaluation.

Not an independent validation: checkpoint training overlap is unresolved.
No upstream code or weights are redistributed by this module.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import time
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if sha256(args.checkpoint) != args.sha256:
        raise ValueError("checkpoint checksum mismatch")
    if args.output.exists():
        raise FileExistsError("choose a fresh output directory")
    args.output.mkdir(parents=True)

    import monai
    import nibabel as nib
    import numpy as np
    import torch
    from monai.data import MetaTensor
    from monai.inferers import sliding_window_inference
    from monai.networks.nets import SwinUNETR
    from monai.transforms import (
        Compose, CropForegroundd, EnsureChannelFirstd, Invertd, LoadImaged,
        NormalizeIntensityd, Spacingd,
    )

    torch.set_num_threads(4)
    torch.manual_seed(0)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    started = time.perf_counter()
    record = {
        "study_role": "technical_replication_training_overlap_unknown",
        "accuracy_validation": False,
        "checkpoint_sha256": args.sha256,
        "input_sha256": sha256(args.image),
        "reference_sha256": sha256(args.reference),
        "runner_sha256": sha256(Path(__file__)),
        "torch": torch.__version__, "monai": monai.__version__,
        "platform": platform.platform(), "device": str(device),
        "status": "running",
    }
    def save():
        temporary = args.output / "record.tmp"
        temporary.write_text(json.dumps(record, indent=2) + "\n")
        temporary.replace(args.output / "record.json")

    save()
    try:
        model = SwinUNETR(
            img_size=(128, 128, 64), in_channels=1, out_channels=2,
            feature_size=48, use_checkpoint=True, drop_rate=0.0,
            attn_drop_rate=0.0, dropout_path_rate=0.0, norm_name="batch",
        ).to(device)
        # No arbitrary pickle execution or non-strict architecture substitution.
        state = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
        model.load_state_dict(state, strict=True)
        model.eval()
        print("CHECKPOINT_LOADED_STRICTLY", flush=True)
        transforms = Compose([
            LoadImaged(keys="image"),
            EnsureChannelFirstd(keys="image"),
            Spacingd(keys="image", pixdim=(1.5, 1.5, 2.0), mode="bilinear"),
            NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
            CropForegroundd(keys="image", source_key="image", allow_smaller=True),
        ])
        # Reference is deliberately not supplied to preprocessing or inference.
        data = transforms({"image": str(args.image)})
        print(f"INFERENCE_START shape={tuple(data['image'].shape)} device={device}", flush=True)
        inference_start = time.perf_counter()
        with torch.inference_mode():
            prediction = sliding_window_inference(
                data["image"].unsqueeze(0).to(device), (128, 128, 64),
                1, model, overlap=0.25, mode="constant",
            )[0].cpu()
        record["inference_seconds"] = time.perf_counter() - inference_start
        data["pred"] = MetaTensor(prediction)
        data = Invertd(
            keys="pred", transform=transforms, orig_keys="image",
            nearest_interp=False, to_tensor=True,
        )(data)
        labels = data["pred"].argmax(dim=0).numpy().astype(np.uint8)
        image = nib.load(args.image)
        if labels.shape != image.shape:
            raise ValueError("inverse transforms did not restore source shape")
        if not np.allclose(data["pred"].affine.numpy(), image.affine, atol=1e-4):
            raise ValueError("inverse transforms did not restore source affine")
        output = args.output / "segmentation.nii.gz"
        nib.save(nib.Nifti1Image(labels, image.affine), output)

        reference = nib.load(args.reference)
        if reference.shape != image.shape or not np.allclose(reference.affine, image.affine):
            raise ValueError("reference grid mismatch")
        truth_data = np.asarray(reference.dataobj)
        if not set(np.unique(truth_data)).issubset({0, 1}):
            raise ValueError("this smoke protocol requires a binary reference")
        truth, predicted = truth_data == 1, labels == 1
        tp = int(np.count_nonzero(truth & predicted))
        n_ref, n_pred = int(truth.sum()), int(predicted.sum())
        voxel_ml = abs(float(np.linalg.det(image.affine[:3, :3]))) / 1000
        record.update(
            status="completed", output_sha256=sha256(output),
            target="binary_blood_as_annotated_not_Hijdra_grade",
            dice=2 * tp / (n_ref + n_pred) if n_ref + n_pred else 1.0,
            precision=tp / n_pred if n_pred else (1.0 if not n_ref else 0.0),
            recall=tp / n_ref if n_ref else 1.0,
            reference_ml=n_ref * voxel_ml, prediction_ml=n_pred * voxel_ml,
        )
    except Exception as error:
        record.update(status="failed", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        record["runtime_seconds"] = time.perf_counter() - started
        save()
        print(json.dumps(record, indent=2), flush=True)


if __name__ == "__main__":
    main()
