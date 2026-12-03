"""Frozen, CPU-only source-cohort development experiment; NOT independent validation.

Run with MONAI 1.3.2 and a PyTorch version supporting weights_only=True. A parent
process must enforce the wall-clock budget (SIGTERM is recorded; SIGKILL cannot
be). Never resumes, overwrites an attempt, or updates a production checkpoint.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import signal
import time
from pathlib import Path

CHECKPOINT_SHA256 = "e9089fa11a75ce6c5e36ff5ab85303b3717216f37e21be5ddad0184f668e2b15"
SPLITS = {name: [f"sah_rhuh_{i:03d}" for i in indices] for name, indices in (
    ("training", range(4, 14)), ("selection", range(14, 19)),
    ("confirmation", range(19, 24)),
)}


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_splits(splits):
    flat = [case for cases in splits.values() for case in cases]
    if splits != SPLITS or len(flat) != len(set(flat)):
        raise ValueError("require fixed disjoint development splits")


def validate_binary_geometry(image, label):
    """Accept nibabel images or lightweight shape/affine/dataobj test objects."""
    import numpy as np
    affine = np.asarray(image.affine)
    if (len(image.shape) != 3 or image.shape != label.shape
            or affine.shape != (4, 4) or not np.isfinite(affine).all()
            or abs(np.linalg.det(affine[:3, :3])) < 1e-12
            or not np.allclose(affine, label.affine, atol=1e-4, rtol=0)):
        raise ValueError("source geometry mismatch or invalid affine")
    values = np.asarray(label.dataobj)
    if not np.isin(values, (0, 1)).all():
        raise ValueError("require finite binary source annotation")
    return values == 1


def metrics(truth, prediction):
    import numpy as np
    truth, prediction = np.asarray(truth), np.asarray(prediction)
    if truth.shape != prediction.shape or not (
        np.isin(truth, (0, 1)).all() and np.isin(prediction, (0, 1)).all()
    ):
        raise ValueError("metrics require matching binary arrays")
    truth, prediction = truth.astype(bool), prediction.astype(bool)
    tp = int(np.count_nonzero(truth & prediction))
    fp = int(np.count_nonzero(~truth & prediction))
    fn = int(np.count_nonzero(truth & ~prediction))
    return {"dice": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 1.,
            "tp": tp, "fp": fp, "fn": fn}


def acceptance(rows, expected):
    """Predeclared conservative selection gate; never called on confirmation."""
    if (expected != SPLITS["selection"] or len(rows) != len(expected)
            or {r["case_id"] for r in rows} != set(expected)
            or any(r.get("status") != "completed" for r in rows)):
        return {"accepted_for_research": False, "reason": "incomplete_pairs"}
    if any(not math.isfinite(r[v]["dice"]) for r in rows for v in ("baseline", "candidate")):
        return {"accepted_for_research": False, "reason": "nonfinite_metrics"}
    delta = sum(r["candidate"]["dice"] - r["baseline"]["dice"] for r in rows) / len(rows)
    accepted = (delta > 0 and all(r["candidate"]["dice"] >= r["baseline"]["dice"] for r in rows)
                and all(sum(r["candidate"][k] for r in rows) <=
                        sum(r["baseline"][k] for r in rows) for k in ("fp", "fn")))
    return {"accepted_for_research": accepted, "mean_paired_dice_delta": delta,
            "reason": "passed_fixed_gate" if accepted else "failed_fixed_gate"}


def backbone_hash(state):
    digest = hashlib.sha256()
    for key, tensor in sorted(state.items()):
        if not key.startswith("out."):
            array = tensor.detach().cpu().contiguous().numpy()
            digest.update(f"{key}:{array.dtype}:{array.shape}\n".encode())
            digest.update(array.tobytes())
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/mnt/autohijdra"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    record = {
        "status": "running", "independent_validation": False,
        "pretrained_training_overlap": "unknown", "baseline_previously_evaluated": True,
        "purpose": "source_cohort_development_only", "production_update": False,
        "selection_decision": {"accepted_for_research": False, "reason": "not_evaluated"},
        "splits": SPLITS, "pairs": [], "training": [], "inputs": {},
        "cases": {c: {"role": role, "status": "pending"} for role, cases in SPLITS.items() for c in cases},
    }

    def save():
        temp = args.output / "record.tmp"
        temp.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
        temp.replace(args.output / "record.json")

    def terminated(signum, frame):
        raise RuntimeError(f"parent terminated experiment: signal {signum}")

    previous = {}
    save()
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous[sig] = signal.signal(sig, terminated)
        validate_splits(SPLITS)
        spec = {
            "splits": SPLITS, "seed": 2027, "device": "cpu", "threads": 2,
            "epochs": 3, "steps_per_case_per_epoch": 20, "optimizer": "Adam",
            "learning_rate": 1e-4, "patch": [64, 64, 64],
            "patch_selection": "center of CT-only normalized foreground crop; no label selection",
            "loss": "DiceCELoss(to_onehot_y=True,softmax=True,include_background=False)",
            "inference": {"spacing": [1.5, 1.5, 2.0], "roi": [128, 128, 64],
                          "batch": 1, "overlap": .25, "mode": "constant", "tta": False},
            "selection_gate": "complete pairs; mean Dice improves; no case Dice regresses; total FP/FN nonincreasing",
            "confirmation": "report separately after locking selection; never selects",
            "checkpoint_sha256": CHECKPOINT_SHA256, "runner_sha256": sha256(__file__),
            "retention": "retain candidate whether selected or rejected; research only",
            "budget": "externally enforced by parent; SIGKILL cannot write terminal record",
        }
        spec_path = args.output / "spec.json"
        spec_path.write_text(json.dumps(spec, indent=2) + "\n")
        record["spec_sha256"] = sha256(spec_path)
        checkpoint = args.root / "models/swin/checkpoint.pth"
        record["checkpoint_sha256"] = sha256(checkpoint)
        if record["checkpoint_sha256"] != CHECKPOINT_SHA256:
            raise ValueError("checkpoint checksum mismatch")
        import monai
        import nibabel as nib
        import numpy as np
        import torch
        from monai.data import MetaTensor
        from monai.inferers import sliding_window_inference
        from monai.losses import DiceCELoss
        from monai.networks.nets import SwinUNETR
        from monai.transforms import (
            Compose, CropForegroundd, EnsureChannelFirstd, Invertd, LoadImaged,
            NormalizeIntensityd, ResizeWithPadOrCropd, Spacingd,
        )
        record.update(torch=torch.__version__, monai=monai.__version__)
        if monai.__version__ != "1.3.2":
            raise ValueError("this frozen experiment requires MONAI 1.3.2")
        torch.set_num_threads(2)
        torch.manual_seed(2027)
        torch.use_deterministic_algorithms(True)
        paths = {}
        for case in record["cases"]:
            record["active_case"] = case
            directory = args.root / "datasets/rio_hortega/subarachnoid_hemorrhage_rhuh" / case
            image, label = directory / f"{case}_ct.nii.gz", directory / f"{case}_seg.nii.gz"
            paths[case] = image, label
            record["inputs"][case] = {"input_sha256": sha256(image), "reference_sha256": sha256(label)}
            validate_binary_geometry(nib.load(image), nib.load(label))

        def verify_inputs(case):
            for path, key in zip(paths[case], ("input_sha256", "reference_sha256")):
                if sha256(path) != record["inputs"][case][key]:
                    raise ValueError(f"source changed during experiment: {path}")

        record["baseline_artifacts"] = {}
        for case in SPLITS["selection"] + SPLITS["confirmation"]:
            record["active_case"] = case
            artifact = args.root / "artifacts/swin-replication-v1" / case / "segmentation.nii.gz"
            metadata_path = artifact.with_name("record.json")
            metadata = json.loads(metadata_path.read_text())
            if (metadata.get("status") != "completed" or metadata.get("checkpoint_sha256") != CHECKPOINT_SHA256
                    or any(metadata.get(k) != v for k, v in record["inputs"][case].items())
                    or sha256(artifact) != metadata.get("output_sha256")):
                raise ValueError(f"unverified baseline artifact: {case}")
            record["baseline_artifacts"][case] = {"record_sha256": sha256(metadata_path),
                                                "output_sha256": sha256(artifact)}
        save()
        model = SwinUNETR(
            img_size=(128, 128, 64), in_channels=1, out_channels=2, feature_size=48,
            use_checkpoint=True, norm_name="batch", drop_rate=0.,
            attn_drop_rate=0., dropout_path_rate=0.,
        )
        model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True), strict=True)
        model.eval()  # Never call train(): BatchNorm running buffers must remain unchanged.
        for parameter in model.parameters():
            parameter.requires_grad_(False)
        original_backbone = backbone_hash(model.state_dict())
        record["backbone_sha256_before"] = original_backbone
        baseline_head = {k: v.detach().clone() for k, v in model.out.state_dict().items()}
        for parameter in model.out.parameters():
            parameter.requires_grad_(True)
        record["trainable_parameters"] = sum(p.numel() for p in model.parameters() if p.requires_grad)
        patch_transform = Compose([
            LoadImaged(keys=("image", "label")), EnsureChannelFirstd(keys=("image", "label")),
            Spacingd(keys=("image", "label"), pixdim=(1.5, 1.5, 2.), mode=("bilinear", "nearest")),
            NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
            CropForegroundd(keys=("image", "label"), source_key="image", allow_smaller=True),
            ResizeWithPadOrCropd(keys=("image", "label"), spatial_size=(64, 64, 64)),
        ])
        cache_dir = args.output / "features"
        cache_dir.mkdir()
        record["feature_cache"] = {}
        for case in SPLITS["training"] + SPLITS["selection"]:
            record["active_case"] = case
            verify_inputs(case)
            data = patch_transform(dict(zip(("image", "label"), map(str, paths[case]))))
            if (data["image"].shape != data["label"].shape or
                    not np.allclose(data["image"].affine, data["label"].affine, rtol=0, atol=1e-4)
                    or not np.isin(data["label"].numpy(), (0, 1)).all()):
                raise ValueError("resampled patch geometry or binary label mismatch")
            x, y = data["image"].as_tensor().unsqueeze(0), data["label"].as_tensor().unsqueeze(0).long()
            features = []
            hook = model.out.register_forward_pre_hook(lambda module, inputs: features.append(inputs[0].detach()))
            try:
                with torch.no_grad():
                    model(x)
            finally:
                hook.remove()
            if len(features) != 1 or tuple(features[0].shape) != (1, 48, 64, 64, 64):
                raise ValueError("unexpected detached feature contract")
            cache = cache_dir / f"{case}.pt"
            torch.save({"features": features[0], "label": y}, cache)
            record["feature_cache"][case] = {"sha256": sha256(cache), "foreground_voxels": int(y.sum())}
            del features, data, x, y
            save()
            print(f"FEATURES_CACHED {case}", flush=True)
        if not any(record["feature_cache"][c]["foreground_voxels"] for c in SPLITS["training"]):
            raise ValueError("no foreground in fixed training patches; no useful blood adaptation")
        optimizer = torch.optim.Adam(model.out.parameters(), lr=1e-4)
        loss_fn = DiceCELoss(to_onehot_y=True, softmax=True, include_background=False)
        for epoch in range(3):
            for case in SPLITS["training"]:
                record["active_case"] = case
                cache = cache_dir / f"{case}.pt"
                if sha256(cache) != record["feature_cache"][case]["sha256"]:
                    raise ValueError("feature cache checksum mismatch")
                tensors = torch.load(cache, map_location="cpu", weights_only=True)
                features, y = tensors["features"].detach(), tensors["label"]
                losses = []
                for _ in range(20):
                    optimizer.zero_grad(set_to_none=True)
                    loss = loss_fn(model.out(features), y)
                    if not torch.isfinite(loss):
                        raise ValueError("nonfinite training loss")
                    loss.backward()
                    optimizer.step()
                    losses.append(float(loss.detach()))
                record["training"].append({"case_id": case, "epoch": epoch + 1, "losses": losses})
                record["cases"][case]["status"] = "completed" if epoch == 2 else "training"
                del tensors, features, y, loss
                save()
                print(f"HEAD_TRAINED epoch={epoch + 1} case={case}", flush=True)
        candidate = args.output / "candidate-research-only.pth"
        if backbone_hash(model.state_dict()) != original_backbone:
            raise ValueError("backbone parameters or BatchNorm buffers changed")
        if not all(torch.isfinite(p).all() for p in model.out.parameters()):
            raise ValueError("nonfinite candidate head weights")
        torch.save(model.state_dict(), candidate)  # Weights only, never optimizer/module pickle.
        record["candidate_sha256"] = sha256(candidate)
        reloaded = torch.load(candidate, map_location="cpu", weights_only=True)
        record["backbone_sha256_after"] = backbone_hash(reloaded)
        if record["backbone_sha256_after"] != original_backbone:
            raise ValueError("saved backbone mismatch")
        model.load_state_dict(reloaded, strict=True)
        del reloaded
        candidate_head = {k: v.detach().clone() for k, v in model.out.state_dict().items()}
        transform = Compose([
            LoadImaged(keys="image"), EnsureChannelFirstd(keys="image"),
            Spacingd(keys="image", pixdim=(1.5, 1.5, 2.), mode="bilinear"),
            NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
            CropForegroundd(keys="image", source_key="image", allow_smaller=True),
        ])
        inverse = Invertd(keys="pred", transform=transform, orig_keys="image",
                          nearest_interp=False, to_tensor=True)
        for role in ("selection", "confirmation"):
            for case in SPLITS[role]:
                record["active_case"] = case
                verify_inputs(case)
                image_path, label_path = paths[case]
                image, label = nib.load(image_path), nib.load(label_path)
                truth = validate_binary_geometry(image, label)
                artifact = args.root / "artifacts/swin-replication-v1" / case / "segmentation.nii.gz"
                baseline_record = artifact.with_name("record.json")
                metadata = json.loads(baseline_record.read_text())
                if (sha256(baseline_record) != record["baseline_artifacts"][case]["record_sha256"]
                        or sha256(artifact) != record["baseline_artifacts"][case]["output_sha256"]):
                    raise ValueError("baseline artifact changed since preflight")
                if metadata.get("status") != "completed" or metadata.get("checkpoint_sha256") != CHECKPOINT_SHA256:
                    raise ValueError("baseline must be completed using the fixed checkpoint")
                for path, key in ((image_path, "input_sha256"), (label_path, "reference_sha256"),
                                  (artifact, "output_sha256")):
                    if sha256(path) != metadata[key]:
                        raise ValueError(f"baseline artifact checksum mismatch: {path}")
                artifact_truth = validate_binary_geometry(image, nib.load(artifact))
                row = {"case_id": case, "role": role, "status": "running",
                       "baseline_record_sha256": sha256(baseline_record),
                       "baseline_artifact_sha256": sha256(artifact),
                       "candidate_checkpoint_sha256": record["candidate_sha256"]}
                record["pairs"].append(row)
                for variant, head in (("baseline", baseline_head), ("candidate", candidate_head)):
                    model.out.load_state_dict(head, strict=True)
                    data = transform({"image": str(image_path)})  # No reference enters inference.
                    with torch.inference_mode():
                        logits = sliding_window_inference(data["image"].unsqueeze(0), (128, 128, 64),
                                                          1, model, overlap=.25, mode="constant")[0].cpu()
                    if not torch.isfinite(logits).all():
                        raise ValueError("nonfinite full-volume logits")
                    data["pred"] = MetaTensor(logits)
                    restored = inverse(data)["pred"]
                    pred = restored.argmax(dim=0).numpy().astype(np.uint8)
                    predicted_image = nib.Nifti1Image(pred, restored.affine.numpy())
                    validate_binary_geometry(image, predicted_image)
                    if variant == "baseline" and not np.array_equal(pred, artifact_truth):
                        raise ValueError("recomputed baseline differs from verified baseline artifact")
                    destination = args.output / f"{case}-{variant}.nii.gz"
                    nib.save(predicted_image, destination)
                    row[variant] = metrics(truth, pred)
                    row[f"{variant}_output_sha256"] = sha256(destination)
                    del data, logits, restored, pred
                    save()
                row.update(status="completed", dice_delta=row["candidate"]["dice"] - row["baseline"]["dice"],
                           fp_delta=row["candidate"]["fp"] - row["baseline"]["fp"],
                           fn_delta=row["candidate"]["fn"] - row["baseline"]["fn"])
                record["cases"][case]["status"] = "completed"
                save()
                print(f"PAIR_COMPLETED {role} {case} dice_delta={row['dice_delta']}", flush=True)
            if role == "selection":
                record["selection_decision"] = acceptance(
                    [r for r in record["pairs"] if r["role"] == "selection"], SPLITS["selection"])
                decision = args.output / "selection-decision.json"
                decision.write_text(json.dumps(record["selection_decision"], indent=2) + "\n")
                record["selection_decision_sha256"] = sha256(decision)
                save()  # Lock decision before any confirmation inference.
        if sha256(candidate) != record["candidate_sha256"] or backbone_hash(model.state_dict()) != original_backbone:
            raise ValueError("candidate artifact or backbone changed during evaluation")
        if (sha256(spec_path) != record["spec_sha256"]
                or sha256(decision) != record["selection_decision_sha256"]):
            raise ValueError("frozen protocol or selection decision changed")
        record.update(status="completed", interpretation="Development comparisons only; not independent validation or clinical evidence.")
    except BaseException as error:
        record.update(status="failed", error_type=type(error).__name__, error=str(error))
        active = record.get("active_case")
        if active and record["cases"][active]["status"] != "completed":
            record["cases"][active]["status"] = "failed"
        raise
    finally:
        for row in record["pairs"]:
            if row["status"] == "running":
                row["status"] = "failed"
        for status in record["cases"].values():
            if status["status"] in ("pending", "training"):
                status["status"] = "not_completed"
        record["denominators"] = {
            role: {"planned": len(cases), "completed": sum(record["cases"][c]["status"] == "completed" for c in cases),
                   "failed_or_not_completed": sum(record["cases"][c]["status"] != "completed" for c in cases)}
            for role, cases in SPLITS.items()
        }
        record["runtime_seconds"] = time.perf_counter() - started
        save()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        print(json.dumps(record, indent=2, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
