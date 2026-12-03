"""CPU-only, research-only last-decoder adaptation, never independent validation.

Use --pilot first (case 001, one CT-only patch, ten actual backward steps, no
checkpoint). Full runs train on 004--013, select on 014--018, then assess ONLY
the locked selected candidate on 019--023. The latter cases were already used
in the head experiment: they are reused development assessment, NOT held out.

Requires MONAI 1.3.2 and torch with weights_only loading. Run in a fresh output
directory under a parent-enforced wall-time and <8 GiB memory limit. This
process checks peak RSS at phase boundaries; that is not a hard memory limit.
No network, GPU, product checkpoint update, resume, or automatic full launch.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import math
import signal
import sys
import time
from pathlib import Path


CHECKPOINT_SHA256 = "e9089fa11a75ce6c5e36ff5ab85303b3717216f37e21be5ddad0184f668e2b15"
SPLITS = {
    "training": [f"sah_rhuh_{i:03d}" for i in range(4, 14)],
    "selection": [f"sah_rhuh_{i:03d}" for i in range(14, 19)],
    "confirmation": [f"sah_rhuh_{i:03d}" for i in range(19, 24)],
}
SNAPSHOT_STEPS = (100, 200, 300)
SEED = 2027
PARITY_ATOL, PARITY_RTOL = 1e-5, 1e-5
RSS_LIMIT_BYTES = int(7.5 * 1024**3)


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_new_json(path, value):
    """Specs, manifests and decisions are write-once, unlike the live record."""
    with Path(path).open("x") as stream:
        stream.write(json.dumps(value, indent=2, allow_nan=False) + "\n")


def validate_splits(splits):
    expected = {
        "training": [f"sah_rhuh_{i:03d}" for i in range(4, 14)],
        "selection": [f"sah_rhuh_{i:03d}" for i in range(14, 19)],
        "confirmation": [f"sah_rhuh_{i:03d}" for i in range(19, 24)],
    }
    cases = [case for group in splits.values() for case in group]
    if splits != expected or len(cases) != len(set(cases)):
        raise ValueError("require fixed disjoint development splits")


def validate_binary_geometry(image, label):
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
    denominator = 2 * tp + fp + fn
    return {"dice": 2 * tp / denominator if denominator else 1.,
            "tp": tp, "fp": fp, "fn": fn}


def acceptance(rows, expected):
    """Engineering development gate, not a clinical acceptance criterion."""
    rejected = {"accepted_for_research": False, "complete": False}
    if (expected != SPLITS["selection"] or len(rows) != len(expected)
            or {r.get("case_id") for r in rows} != set(expected)
            or any(r.get("status") != "completed" for r in rows)):
        return {**rejected, "reason": "incomplete_pairs"}
    for row in rows:
        for variant in ("baseline", "candidate"):
            values = row.get(variant, {})
            dice = values.get("dice", float("nan"))
            if not isinstance(dice, (int, float)) or not math.isfinite(dice) or not 0 <= dice <= 1:
                return {**rejected, "reason": "invalid_metrics"}
            for key in ("fp", "fn"):
                value = values.get(key)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    return {**rejected, "reason": "invalid_metrics"}
    baseline_mean = sum(r["baseline"]["dice"] for r in rows) / len(rows)
    candidate_mean = sum(r["candidate"]["dice"] for r in rows) / len(rows)
    delta = candidate_mean - baseline_mean
    worst_delta = min(r["candidate"]["dice"] - r["baseline"]["dice"] for r in rows)
    error_deltas = {key: sum(r["candidate"][key] - r["baseline"][key] for r in rows)
                    for key in ("fp", "fn")}
    accepted = (delta >= .01 - 1e-12 and worst_delta >= -.02 - 1e-12
                and all(value <= 0 for value in error_deltas.values()))
    return {"accepted_for_research": accepted, "complete": True,
            "reason": "passed_engineering_gate" if accepted else "failed_engineering_gate",
            "baseline_mean_dice": baseline_mean, "candidate_mean_dice": candidate_mean,
            "mean_paired_dice_delta": delta, "worst_case_dice_delta": worst_delta,
            "total_fp_delta": error_deltas["fp"], "total_fn_delta": error_deltas["fn"]}


def select_candidate(candidate_rows):
    """Include unchanged baseline; incomplete candidate search cannot promote."""
    gates = {str(step): acceptance(candidate_rows.get(step, []), SPLITS["selection"])
             for step in SNAPSHOT_STEPS}
    decision = {"selected": "baseline", "accepted_for_research": False,
                "gates": gates, "clinical_acceptance": False,
                "confirmation_role": "reused_development_assessment_not_held_out"}
    if not all(gate["complete"] for gate in gates.values()):
        return {**decision, "reason": "incomplete_candidate_search"}
    # The same verified baseline must be paired with every checkpoint.
    baselines = [{r["case_id"]: r["baseline"] for r in candidate_rows[step]}
                 for step in SNAPSHOT_STEPS]
    if any(baseline != baselines[0] for baseline in baselines[1:]):
        return {**decision, "reason": "inconsistent_baseline_pairs"}
    eligible = [step for step in SNAPSHOT_STEPS if gates[str(step)]["accepted_for_research"]]
    if not eligible:
        return {**decision, "reason": "no_candidate_passed_engineering_gate"}
    # Ties go to the earlier snapshot; baseline wins if none passes the gate.
    best = max(eligible, key=lambda step: (gates[str(step)]["candidate_mean_dice"], -step))
    return {**decision, "selected": best, "accepted_for_research": True,
            "reason": "highest_selection_mean_dice_among_eligible"}


def is_trainable_name(name):
    return name.startswith(("decoder1.", "out."))


def tensor_hash(items):
    digest = hashlib.sha256()
    for name, tensor in sorted(items):
        array = tensor.detach().cpu().contiguous().numpy()
        digest.update(f"{name}:{array.dtype}:{array.shape}\n".encode())
        digest.update(array.tobytes())
    return digest.hexdigest()


def frozen_parameter_hash(model):
    return tensor_hash((name, p) for name, p in model.named_parameters()
                       if not is_trainable_name(name))


def buffer_hash(model):
    # Includes decoder1/out BatchNorm buffers even though their affines train.
    return tensor_hash(model.named_buffers())


def trainable_parameter_hash(model):
    return tensor_hash((name, p) for name, p in model.named_parameters()
                       if is_trainable_name(name))


def configure_trainable(model):
    model.eval()  # eval does NOT disable autograd; never call model.train().
    names = []
    for name, parameter in model.named_parameters():
        enabled = is_trainable_name(name)
        parameter.requires_grad_(enabled)
        if enabled:
            names.append(name)
    if not all(any(name.startswith(prefix) for name in names) for prefix in ("decoder1.", "out.")):
        raise ValueError("missing decoder1 or out parameters")
    return names


def sample_center(image, label, *, role, kind, rng):
    """Uniform voxel sampling; label-driven centers are allowed ONLY in training."""
    import numpy as np
    if kind == "foreground":
        if role != "training":
            raise ValueError("foreground-centered sampling allowed ONLY in training")
        support = np.asarray(label) == 1
    elif kind == "ct_nonzero":
        support = np.asarray(image) != 0
    else:
        raise ValueError("unknown patch kind")
    if support.ndim != 3 or min(support.shape) < 64:
        raise ValueError("pad spatial dimensions to at least 64 before sampling")
    indices = np.flatnonzero(support)
    if not len(indices):
        raise ValueError(f"no support for required {kind} patch")
    chosen = np.unravel_index(int(indices[int(rng.integers(len(indices)))]), support.shape)
    # Keep a full cube inside the padded grid; never mix CT/label crop coordinates.
    center = tuple(int(np.clip(c, 32, n - 32)) for c, n in zip(chosen, support.shape))
    return {"sampled_voxel": [int(c) for c in chosen], "crop_center": list(center)}


def cache_prefix(model, x, y, destination):
    """Capture BOTH decoder1 inputs under no_grad; verify serialized-cache parity."""
    import torch
    captured = []

    def capture(module, inputs):
        if len(inputs) != 2:
            raise ValueError("decoder1 must receive two positional inputs")
        captured.append(tuple(t.detach() for t in inputs))

    model.eval()
    hook = model.decoder1.register_forward_pre_hook(capture)
    try:
        with torch.no_grad():
            full_logits = model(x)
    finally:
        hook.remove()
    if len(captured) != 1 or any(t.requires_grad for t in captured[0]):
        raise ValueError("unexpected detached prefix contract")
    with Path(destination).open("xb") as stream:
        torch.save({"inputs": captured[0], "label": y}, stream)
    del captured
    tensors = torch.load(destination, map_location="cpu", weights_only=True)
    with torch.no_grad():
        cached_logits = model.out(model.decoder1(*tensors["inputs"]))
    if (not torch.isfinite(full_logits).all() or not torch.isfinite(cached_logits).all()
            or full_logits.shape != cached_logits.shape
            or not torch.allclose(full_logits, cached_logits, atol=PARITY_ATOL, rtol=PARITY_RTOL)):
        raise ValueError("cached prefix logits differ from original full-model logits")
    return {"sha256": sha256(destination),
            "input_shapes": [list(t.shape) for t in tensors["inputs"]],
            "max_abs_logit_error": float((full_logits - cached_logits).abs().max()),
            "parity_passed": True, "foreground_voxels": int(y.sum())}


def peak_rss_bytes():
    """Return peak resident memory without importing Unix APIs on Windows."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(ProcessMemoryCounters), wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not psapi.GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(counters.PeakWorkingSetSize)
    import resource

    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform == "darwin" else value * 1024)


class ExperimentInterrupted(BaseException):
    """Do not swallow a parent timeout in a per-case inference exception handler."""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/mnt/autohijdra"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    # This guard also prevents a second attempt from rewriting a failed record.
    args.output.mkdir(parents=True, exist_ok=False)
    started = time.perf_counter()
    train_cases = ["sah_rhuh_001"] if args.pilot else SPLITS["training"]
    evaluated_cases = [] if args.pilot else SPLITS["selection"] + SPLITS["confirmation"]
    record = {
        "status": "running", "mode": "pilot" if args.pilot else "full",
        "independent_validation": False, "production_update": False,
        "pretrained_training_overlap": "unknown", "baseline_previously_evaluated": True,
        "confirmation_previously_used_in_head_experiment": True,
        "confirmation_role": "reused_development_assessment_not_held_out",
        "purpose": "source_cohort_development_only", "splits": SPLITS,
        "training": [], "pairs": [], "snapshots": {}, "feature_cache": {},
        "selection_decision": {"selected": "baseline", "reason": "not_evaluated"},
        "cases": {case: {"role": "pilot" if args.pilot else role, "status": "pending"}
                  for role, cases in (
                      ("training", train_cases), ("selection", [] if args.pilot else SPLITS["selection"]),
                      ("confirmation", [] if args.pilot else SPLITS["confirmation"]))
                  for case in cases},
    }
    immutable = {}
    previous = {}

    def save():
        record["peak_rss_bytes"] = peak_rss_bytes()
        record["runtime_seconds"] = time.perf_counter() - started
        temporary = args.output / "record.tmp"
        temporary.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n")
        temporary.replace(args.output / "record.json")

    def check_resources():
        if peak_rss_bytes() >= RSS_LIMIT_BYTES:
            raise MemoryError("7.5 GiB peak RSS guard reached; parent must enforce hard <8 GiB cap")

    def freeze_json(name, value):
        path = args.output / name
        write_new_json(path, value)
        immutable[path] = sha256(path)
        return immutable[path]

    def verify_immutable():
        for path, digest in immutable.items():
            if sha256(path) != digest:
                raise ValueError(f"immutable source/spec/input/artifact changed: {path}")

    def terminated(signum, frame):
        raise ExperimentInterrupted(f"parent terminated experiment: signal {signum}")

    save()
    try:
        for sig in (signal.SIGTERM, signal.SIGINT):
            previous[sig] = signal.signal(sig, terminated)
        validate_splits(SPLITS)
        source = Path(__file__).resolve()
        source_copy = args.output / "runner-source.py"
        with source_copy.open("xb") as stream:
            stream.write(source.read_bytes())
        immutable[source] = immutable[source_copy] = sha256(source_copy)
        spec = {
            "splits": SPLITS, "pilot": args.pilot, "pilot_case": "sah_rhuh_001",
            "seed": SEED, "device": "cpu", "threads": 4, "patch": [64, 64, 64],
            "trainable_parameter_prefixes": ["decoder1.", "out."],
            "all_modules_eval": True, "all_buffers_frozen": True,
            "prefix": "decoder1 pre-hook captures both inputs during full-model no_grad",
            "cache": "disk; only one patch loaded for each optimization step",
            "cache_parity": {"atol": PARITY_ATOL, "rtol": PARITY_RTOL,
                             "required": "every disk-reloaded patch before any optimization"},
            "patch_sampling": "2 per training case: foreground + CT-nonzero uniform voxel centers",
            "label_center_restriction": "ONLY training; pilot uses 1 CT-nonzero patch",
            "training_preprocessing": "aligned spacing, CT normalization/crop, pad then shared spatial crop",
            "label_interpolation": "nearest", "foreground_empty_policy": "fail; do not silently substitute",
            "optimizer": "Adam", "learning_rate": 1e-4,
            "steps": 10 if args.pilot else 300, "snapshot_steps": [] if args.pilot else list(SNAPSHOT_STEPS),
            "patch_order": "seeded permutation of 20 patches, repeated in balanced cycles",
            "loss": "DiceCELoss(to_onehot_y=True,softmax=True,include_background=False)",
            "inference": {"spacing": [1.5, 1.5, 2.], "roi": [128, 128, 64],
                          "batch": 1, "overlap": .25, "mode": "constant", "tta": False},
            "baseline": "verified original-checkpoint masks from frozen 100-case replication; not rerun",
            "selection_gate": {"all_three_candidates_complete": True, "minimum_mean_dice_delta": .01,
                               "maximum_per_case_dice_loss": .02, "total_fp_fn_nonincreasing": True,
                               "choose": "highest eligible mean Dice including unchanged baseline",
                               "tie": "earliest step", "clinical_acceptance": False},
            "confirmation": "019--023 previously used in head experiment; reused development assessment",
            "confirmation_policy": "only locked selected candidate; none if baseline retained",
            "checkpoint_sha256": CHECKPOINT_SHA256, "runner_sha256": immutable[source],
            "retention": "all snapshots research only; pilot saves no candidate; no product changes",
            "budget": {"parent_wall_seconds": "1200--2400; parent decides after pilot",
                       "peak_rss_guard_bytes": RSS_LIMIT_BYTES, "hard_memory_limit": "parent enforced <8 GiB"},
        }
        record["spec_sha256"] = freeze_json("spec.json", spec)
        checkpoint = args.root / "models/swin/checkpoint.pth"
        record["checkpoint_sha256"] = sha256(checkpoint)
        if record["checkpoint_sha256"] != CHECKPOINT_SHA256:
            raise ValueError("checkpoint checksum mismatch")
        immutable[checkpoint] = CHECKPOINT_SHA256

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
            NormalizeIntensityd, Spacingd, SpatialCropd, SpatialPadd,
        )
        record.update(torch=torch.__version__, monai=monai.__version__)
        if monai.__version__ != "1.3.2":
            raise ValueError("this frozen experiment requires MONAI 1.3.2")
        torch.set_num_threads(4)
        torch.manual_seed(SEED)
        torch.use_deterministic_algorithms(True)
        rng = np.random.default_rng(SEED)
        paths, inputs, baseline = {}, {}, {}
        for case in train_cases + evaluated_cases:
            record["active_case"] = case
            directory = args.root / "datasets/rio_hortega/subarachnoid_hemorrhage_rhuh" / case
            image, label = directory / f"{case}_ct.nii.gz", directory / f"{case}_seg.nii.gz"
            paths[case] = image, label
            inputs[case] = {"input_sha256": sha256(image), "reference_sha256": sha256(label)}
            immutable[image], immutable[label] = inputs[case].values()
            validate_binary_geometry(nib.load(image), nib.load(label))
        if not args.pilot:
            baseline_root = args.root / "artifacts/swin-replication-v1"
            baseline_spec = baseline_root / "run_spec.json"
            baseline_spec_data = json.loads(baseline_spec.read_text())
            if baseline_spec_data.get("checkpoint_sha256") != CHECKPOINT_SHA256:
                raise ValueError("baseline run spec checkpoint mismatch")
            immutable[baseline_spec] = sha256(baseline_spec)
            record["baseline_run_spec_sha256"] = immutable[baseline_spec]
            for case in evaluated_cases:
                artifact = baseline_root / case / "segmentation.nii.gz"
                metadata_path = artifact.with_name("record.json")
                metadata = json.loads(metadata_path.read_text())
                if (metadata.get("status") != "completed"
                        or metadata.get("checkpoint_sha256") != CHECKPOINT_SHA256
                        or any(metadata.get(key) != value for key, value in inputs[case].items())
                        or metadata.get("output_sha256") != sha256(artifact)):
                    raise ValueError(f"unverified baseline artifact: {case}")
                immutable[artifact], immutable[metadata_path] = sha256(artifact), sha256(metadata_path)
                baseline[case] = {"artifact": str(artifact), "output_sha256": immutable[artifact],
                                  "record_sha256": immutable[metadata_path]}
        model = SwinUNETR(
            img_size=(128, 128, 64), in_channels=1, out_channels=2, feature_size=48,
            use_checkpoint=True, norm_name="batch", drop_rate=0.,
            attn_drop_rate=0., dropout_path_rate=0.,
        )
        model.load_state_dict(torch.load(checkpoint, map_location="cpu", weights_only=True), strict=True)
        record["trainable_names"] = configure_trainable(model)
        record["trainable_parameters"] = sum(p.numel() for p in model.parameters() if p.requires_grad)
        original_frozen, original_buffers = frozen_parameter_hash(model), buffer_hash(model)
        original_trainable = trainable_parameter_hash(model)
        record.update(frozen_parameters_sha256_before=original_frozen,
                      buffers_sha256_before=original_buffers, trainable_sha256_before=original_trainable)
        dependency_sources = {}
        for module in (model, model.decoder1, model.out):
            path = Path(inspect.getfile(type(module))).resolve()
            immutable[path] = sha256(path)
            dependency_sources[str(path)] = immutable[path]
        record["manifest_sha256"] = freeze_json("manifest.json", {
            "inputs": inputs, "baseline_artifacts": baseline, "dependency_sources": dependency_sources,
            "torch": torch.__version__, "monai": monai.__version__,
            "frozen_parameters_sha256": original_frozen, "all_buffers_sha256": original_buffers,
            "baseline_run_spec_sha256": record.get("baseline_run_spec_sha256"),
        })
        verify_immutable()  # Freeze all source and baseline digests BEFORE fitting.

        def verify_frozen():
            if any(module.training for module in model.modules()):
                raise ValueError("every module including ALL BatchNorm layers must stay eval")
            if frozen_parameter_hash(model) != original_frozen:
                raise ValueError("frozen prefix parameters changed")
            if buffer_hash(model) != original_buffers:
                raise ValueError("model buffers changed, including decoder1/out BatchNorm")
            if any(p.grad is not None for name, p in model.named_parameters() if not is_trainable_name(name)):
                raise ValueError("gradient reached frozen prefix")
            record["frozen_parameters_sha256_after"] = original_frozen
            record["buffers_sha256_after"] = original_buffers

        patch_transform = Compose([
            LoadImaged(keys=("image", "label")), EnsureChannelFirstd(keys=("image", "label")),
            Spacingd(keys=("image", "label"), pixdim=(1.5, 1.5, 2.), mode=("bilinear", "nearest")),
            NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
            CropForegroundd(keys=("image", "label"), source_key="image", allow_smaller=True),
            SpatialPadd(keys=("image", "label"), spatial_size=(64, 64, 64), mode="constant"),
        ])
        cache_dir = args.output / "features"
        cache_dir.mkdir()
        cache_paths = []
        cache_started = time.perf_counter()
        for case in train_cases:
            record["active_case"] = case
            data = patch_transform(dict(zip(("image", "label"), map(str, paths[case]))))
            if (data["image"].shape != data["label"].shape
                    or not np.allclose(data["image"].affine, data["label"].affine, rtol=0, atol=1e-4)
                    or not np.isfinite(data["image"].numpy()).all()
                    or not np.isin(data["label"].numpy(), (0, 1)).all()):
                raise ValueError("resampled image/label geometry or values invalid")
            for kind in (("ct_nonzero",) if args.pilot else ("foreground", "ct_nonzero")):
                patch_started = time.perf_counter()
                location = sample_center(
                    data["image"][0].numpy(), data["label"][0].numpy(),
                    role="pilot" if args.pilot else "training", kind=kind, rng=rng)
                patch = SpatialCropd(keys=("image", "label"), roi_center=location["crop_center"],
                                     roi_size=(64, 64, 64))(data)
                x = patch["image"].as_tensor().unsqueeze(0).contiguous()
                y = patch["label"].as_tensor().unsqueeze(0).long().contiguous()
                if tuple(x.shape) != (1, 1, 64, 64, 64) or x.shape != y.shape:
                    raise ValueError("patch must be an aligned 64-cube")
                path = cache_dir / f"{case}-{kind}.pt"
                details = cache_prefix(model, x, y, path)
                if kind == "foreground" and not details["foreground_voxels"]:
                    raise ValueError("foreground-centered patch lost all foreground")
                details.update(case_id=case, kind=kind, **location,
                               cache_seconds=time.perf_counter() - patch_started)
                record["feature_cache"][path.name] = details
                cache_paths.append(path)
                del patch, x, y
                check_resources()
                save()
                print(f"PREFIX_CACHED {path.name} parity={details['max_abs_logit_error']}", flush=True)
            del data
        record["cache_seconds"] = time.perf_counter() - cache_started
        verify_frozen()
        verify_immutable()
        parameters = [p for p in model.parameters() if p.requires_grad]
        optimizer = torch.optim.Adam(parameters, lr=1e-4)
        loss_fn = DiceCELoss(to_onehot_y=True, softmax=True, include_background=False)
        training_started = time.perf_counter()
        order = []
        for step in range(1, (10 if args.pilot else 300) + 1):
            if not order:
                order = [int(i) for i in rng.permutation(len(cache_paths))]
            path = cache_paths[order.pop(0)]
            record["active_case"] = record["feature_cache"][path.name]["case_id"]
            step_started = time.perf_counter()
            if sha256(path) != record["feature_cache"][path.name]["sha256"]:
                raise ValueError("feature cache checksum mismatch")
            tensors = torch.load(path, map_location="cpu", weights_only=True)
            optimizer.zero_grad(set_to_none=True)
            logits = model.out(model.decoder1(*tensors["inputs"]))
            loss = loss_fn(logits, tensors["label"])
            if not torch.isfinite(loss):
                raise ValueError("nonfinite training loss")
            loss.backward()
            if any(p.grad is None or not torch.isfinite(p.grad).all() for p in parameters):
                raise ValueError("missing or nonfinite decoder/output gradients")
            optimizer.step()
            if any(not torch.isfinite(p).all() for p in parameters):
                raise ValueError("nonfinite decoder/output parameters")
            record["training"].append({"step": step, "patch": path.name, "loss": float(loss.detach()),
                                       "seconds": time.perf_counter() - step_started})
            del tensors, logits, loss
            check_resources()
            if not args.pilot and step in SNAPSHOT_STEPS:
                verify_frozen()
                candidate = args.output / f"candidate-step-{step:03d}-research-only.pth"
                with candidate.open("xb") as stream:
                    torch.save(model.state_dict(), stream)
                immutable[candidate] = sha256(candidate)
                record["snapshots"][str(step)] = {
                    "path": str(candidate), "sha256": immutable[candidate], "step": step,
                    "selection_status": "pending", "production_update": False,
                    "trainable_sha256": trainable_parameter_hash(model),
                }
            save()
            print(f"DECODER_STEP {step} loss={record['training'][-1]['loss']:.6f}", flush=True)
        record["training_seconds"] = time.perf_counter() - training_started
        optimizer.zero_grad(set_to_none=True)
        del optimizer
        verify_frozen()
        record["trainable_sha256_after"] = trainable_parameter_hash(model)
        if record["trainable_sha256_after"] == original_trainable:
            raise ValueError("actual backward steps did not change trainable parameters")
        for case in train_cases:
            record["cases"][case]["status"] = "completed"
        if args.pilot:
            record["feasibility"] = {
                "actual_backward_steps": 10, "cached_prefix_parity_passed": True,
                "no_candidate_saved": True, "peak_rss_bytes": peak_rss_bytes(),
                "mean_step_seconds": sum(r["seconds"] for r in record["training"]) / 10,
                "estimated_300_steps_seconds": sum(r["seconds"] for r in record["training"]) * 30,
                "estimated_20_patch_cache_seconds": record["cache_seconds"] * 20,
                "full_volume_inferences_planned": 15,
                "additional_inferences_if_selected": 5,
                "full_inference_runtime": "not measured by this one-patch pilot; add baseline timings",
                "decision": "parent must decide whether full run fits remaining CPU budget",
            }
            verify_immutable()
            record["status"] = "completed"
            return

        transform = Compose([
            LoadImaged(keys="image"), EnsureChannelFirstd(keys="image"),
            Spacingd(keys="image", pixdim=(1.5, 1.5, 2.), mode="bilinear"),
            NormalizeIntensityd(keys="image", nonzero=True, channel_wise=True),
            CropForegroundd(keys="image", source_key="image", allow_smaller=True),
        ])
        inverse = Invertd(keys="pred", transform=transform, orig_keys="image",
                          nearest_interp=False, to_tensor=True)

        def load_candidate(step):
            snapshot = record["snapshots"][str(step)]
            path = Path(snapshot["path"])
            if sha256(path) != snapshot["sha256"]:
                raise ValueError("candidate checksum mismatch")
            model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True), strict=True)
            verify_frozen()
            if trainable_parameter_hash(model) != snapshot["trainable_sha256"]:
                raise ValueError("saved trainable parameters mismatch")

        def evaluate(case, step, role):
            record["active_case"] = case
            row = {"case_id": case, "step": step, "role": role, "status": "running",
                   "candidate_checkpoint_sha256": record["snapshots"][str(step)]["sha256"],
                   "baseline_artifact_sha256": baseline[case]["output_sha256"],
                   "baseline_record_sha256": baseline[case]["record_sha256"]}
            record["pairs"].append(row)
            save()
            inference_started = time.perf_counter()
            try:
                image_path, label_path = paths[case]
                artifact = Path(baseline[case]["artifact"])
                for path in (image_path, label_path, artifact, artifact.with_name("record.json")):
                    if sha256(path) != immutable[path]:
                        raise ValueError(f"source/baseline changed before inference: {path}")
                image = nib.load(image_path)
                truth = validate_binary_geometry(image, nib.load(label_path))
                baseline_mask = validate_binary_geometry(image, nib.load(artifact))
                row["baseline"] = metrics(truth, baseline_mask)
                data = transform({"image": str(image_path)})  # NEVER pass labels to inference.
                with torch.inference_mode():
                    logits = sliding_window_inference(
                        data["image"].unsqueeze(0), (128, 128, 64), 1, model,
                        overlap=.25, mode="constant")[0].cpu()
                if not torch.isfinite(logits).all():
                    raise ValueError("nonfinite full-volume logits")
                data["pred"] = MetaTensor(logits)
                restored = inverse(data)["pred"]
                prediction = restored.argmax(dim=0).numpy().astype(np.uint8)
                predicted_image = nib.Nifti1Image(prediction, restored.affine.numpy())
                validate_binary_geometry(image, predicted_image)
                destination = args.output / f"{case}-step-{step:03d}-{role}.nii.gz"
                if destination.exists():
                    raise FileExistsError(destination)
                nib.save(predicted_image, destination)
                row["candidate"] = metrics(truth, prediction)
                row.update(status="completed", output_sha256=sha256(destination),
                           dice_delta=row["candidate"]["dice"] - row["baseline"]["dice"],
                           fp_delta=row["candidate"]["fp"] - row["baseline"]["fp"],
                           fn_delta=row["candidate"]["fn"] - row["baseline"]["fn"])
            except MemoryError:
                raise
            except Exception as error:
                row.update(status="failed", error_type=type(error).__name__, error=str(error))
            finally:
                if row["status"] == "running":
                    row["status"] = "failed"
                row["runtime_seconds"] = time.perf_counter() - inference_started
                save()
            print(f"PAIR_{row['status'].upper()} step={step} {role} {case}", flush=True)
            check_resources()
            return row

        candidate_rows = {}
        for step in SNAPSHOT_STEPS:
            verify_immutable()
            load_candidate(step)
            candidate_rows[step] = [evaluate(case, step, "selection") for case in SPLITS["selection"]]
            record["snapshots"][str(step)]["selection_status"] = (
                "completed" if all(r["status"] == "completed" for r in candidate_rows[step]) else "failed")
            save()
        for case in SPLITS["selection"]:
            record["cases"][case]["status"] = (
                "completed" if all(r["status"] == "completed" for r in record["pairs"]
                                   if r["case_id"] == case) else "failed")
        verify_immutable()
        verify_frozen()
        record["selection_decision"] = select_candidate(candidate_rows)
        record["selection_decision"]["candidate_sha256"] = {
            step: snapshot["sha256"] for step, snapshot in record["snapshots"].items()}
        record["selection_decision_sha256"] = freeze_json("selection-decision.json", record["selection_decision"])
        save()  # Lock the decision BEFORE any reused-development confirmation inference.
        selected = record["selection_decision"]["selected"]
        if selected != "baseline":
            load_candidate(selected)
            for case in SPLITS["confirmation"]:
                row = evaluate(case, selected, "reused_development_assessment")
                record["cases"][case]["status"] = row["status"]
        else:
            for case in SPLITS["confirmation"]:
                record["cases"][case].update(status="not_evaluated",
                                            reason="baseline_retained_no_selected_candidate")
        verify_frozen()
        verify_immutable()
        record.update(
            status="completed_with_failures" if any(r["status"] == "failed" for r in record["pairs"]) else "completed",
            interpretation="Engineering development only; reused assessment, not independent or clinical validation.")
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
        for case in record["cases"].values():
            if case["status"] == "pending":
                case["status"] = "not_completed"
        record["denominators"] = {
            role: {"planned": len(cases),
                   "completed": sum(record["cases"][c]["status"] == "completed" for c in cases),
                   "failed_or_not_completed": sum(record["cases"][c]["status"] != "completed" for c in cases)}
            for role in {case["role"] for case in record["cases"].values()}
            for cases in [[c for c, status in record["cases"].items() if status["role"] == role]]
        }
        save()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        print(json.dumps({"status": record["status"], "runtime_seconds": record["runtime_seconds"],
                          "peak_rss_bytes": record["peak_rss_bytes"], "record": str(args.output / "record.json")},
                         allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
