"""Shared pieces of the public-data evaluation generators.

The generators (``prepare_public_worker_evaluation``,
``prepare_seg_cq500_evaluation``) write a case manifest and a frozen run
configuration for ``run_public_ct_evaluation``. Everything they need to know
about the machine comes from command-line options and one small JSON file
that names the atlas and the model; ``research/examples`` has a template.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any, Callable

HEADER_POLICIES = ("auto", "strict", "sform", "qform")
DEFAULT_RUN_NAME = "public-ct-evaluation"

# Label names as documented upstream. The runner compares classes by name, so
# both sides must name every allowed label.
# https://github.com/White65534/BHSD/blob/2c134161a06edcf0edd98aae8addc5cb8af88aae/dataset.json
BHSD_CLASS_NAMES = {
    "0": "background", "1": "EDH", "2": "IPH", "3": "IVH", "4": "SAH", "5": "SDH",
}
# https://github.com/claim-berlin/aSAH-multiclass-segmentation (dataset.json)
CHARITE_CLASS_NAMES = {
    "0": "background", "1": "SAH", "2": "IVH", "3": "ventricle", "4": "ICH",
    "5": "aneurysm", "6": "SDH",
}
CHARITE_SOURCE = "https://github.com/claim-berlin/aSAH-multiclass-segmentation"


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def save(path: Path, value: Any) -> None:
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def repository_root() -> Path:
    return Path(__file__).resolve().parents[2]


def add_common_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--root", type=Path, required=True,
        help="working directory that holds datasets/ and receives artifacts/",
    )
    parser.add_argument(
        "--source", type=Path, default=repository_root(),
        help="AutoHijdra source checkout whose runner is frozen into the configuration "
             "(default: this checkout)",
    )
    parser.add_argument(
        "--run-name", default=DEFAULT_RUN_NAME,
        help=f"name of the run directory under ROOT/artifacts (default: {DEFAULT_RUN_NAME})",
    )
    parser.add_argument(
        "--output", type=Path,
        help="run directory to write to (default: ROOT/artifacts/RUN_NAME)",
    )
    parser.add_argument(
        "--model-config", type=Path, required=True,
        help="JSON file naming the atlas directory and the model; see "
             "research/examples/public_evaluation_model.example.json",
    )
    parser.add_argument(
        "--header-policy", choices=HEADER_POLICIES, default="auto",
        help="NIfTI qform/sform policy written to the configuration as "
             "geometry.header_policy (default: auto)",
    )
    parser.add_argument(
        "--flag-cases", type=Path,
        help='JSON object mapping case ids to lists of flag strings; adds "flags" to those '
             "manifest cases. Flags are descriptive and never change selection.",
    )
    parser.add_argument(
        "--case-header-policies", type=Path,
        help="JSON object mapping case ids to {\"header_policy\": ..., \"rationale\": ...} "
             "for scans whose NIfTI header needs a declared qform/sform choice. The choice "
             "and its reason are frozen in the manifest; every other case uses --header-policy.",
    )


def run_directory(args: argparse.Namespace) -> Path:
    output = args.output or args.root / "artifacts" / args.run_name
    output.mkdir(parents=True, exist_ok=True)
    return output.resolve()


def geometry_block(policy: str) -> dict[str, str]:
    if policy not in HEADER_POLICIES:
        raise ValueError(f"header policy must be one of {list(HEADER_POLICIES)}")
    return {"header_policy": policy}


def source_files(source: Path) -> dict[str, str]:
    runner = (source / "research/tools/run_public_ct_evaluation.py").resolve()
    if not runner.is_file():
        raise ValueError(f"--source is not an AutoHijdra checkout: {runner} is missing")
    return {str(runner): sha(runner)}


def apply_flags(cases: list[dict[str, Any]], flags_path: Path | None) -> int:
    """Attach per-case descriptive flags; an unknown case id is an error."""
    if flags_path is None:
        return 0
    flags = json.loads(Path(flags_path).read_text())
    if not isinstance(flags, dict):
        raise ValueError("--flag-cases must be a JSON object of case id to list of flags")
    by_id = {case["case_id"]: case for case in cases}
    unknown = sorted(set(flags) - set(by_id))
    if unknown:
        raise ValueError(f"--flag-cases names cases that are not in the manifest: {unknown[:5]}")
    for case_id, values in flags.items():
        if (not isinstance(values, list) or not values
                or any(not isinstance(value, str) or not value.strip() for value in values)):
            raise ValueError(f"flags for {case_id} must be a nonempty list of strings")
        by_id[case_id]["flags"] = sorted(set(values))
    return len(flags)


def apply_case_header_policies(cases: list[dict[str, Any]], path: Path | None) -> int:
    """Declare a header policy for single cases; an unknown case id is an error."""
    if path is None:
        return 0
    declared = json.loads(Path(path).read_text())
    if not isinstance(declared, dict):
        raise ValueError("--case-header-policies must be a JSON object keyed by case id")
    by_id = {case["case_id"]: case for case in cases}
    unknown = sorted(set(declared) - set(by_id))
    if unknown:
        raise ValueError(
            f"--case-header-policies names cases that are not in the manifest: {unknown[:5]}")
    for case_id, value in declared.items():
        if not isinstance(value, dict) or set(value) != {"header_policy", "rationale"}:
            raise ValueError(
                f"{case_id}: expected exactly the keys header_policy and rationale")
        if value["header_policy"] not in HEADER_POLICIES:
            raise ValueError(f"{case_id}: header_policy must be one of {list(HEADER_POLICIES)}")
        if not isinstance(value["rationale"], str) or not value["rationale"].strip():
            raise ValueError(f"{case_id}: a written rationale is required")
        by_id[case_id]["header_policy"] = value["header_policy"]
        by_id[case_id]["header_policy_rationale"] = " ".join(value["rationale"].split())
    return len(declared)


def model_and_atlas(path: Path) -> tuple[dict[str, Any], Path, dict[str, str]]:
    """Read the model/atlas description and pin every file it refers to.

    Returns ``(model block for the run configuration, atlas directory, atlas
    file hashes)``. The checkpoint and its companion files are pinned to the
    SHA-256 values in AutoHijdra's model registry when the model id is
    registered there; a file that does not match is refused here, before any
    inference. For an unregistered checkpoint the description must give
    ``checkpoint_sha256`` and ``companion_sha256`` itself.
    """
    from autohijdra.application import assets

    description = json.loads(Path(path).read_text())
    if not isinstance(description, dict) or not isinstance(description.get("model"), dict):
        raise ValueError(f"{path}: expected an object with a \"model\" object")
    model = description["model"]
    atlas_value = description.get("atlas_directory")
    if not atlas_value:
        raise ValueError(f"{path}: atlas_directory is required")
    atlas = Path(os.path.expanduser(str(atlas_value))).resolve()
    report = assets.inspect_atlas(atlas)
    if not report["valid"]:
        raise ValueError(f"atlas at {atlas} is not usable: {'; '.join(report['problems'])}")

    model_id = str(model.get("id") or assets.DEFAULT_MODEL_ID)
    try:
        registered = assets.registered_model(model_id)
    except assets.AssetError:
        registered = {}
    results_value = model.get("nnunet_results") or (model.get("environment") or {}).get(
        "nnUNet_results")
    if model.get("checkpoint"):
        checkpoint = Path(os.path.expanduser(str(model["checkpoint"]))).resolve()
        results = (Path(os.path.expanduser(str(results_value))).resolve() if results_value
                   else checkpoint.parents[3])
    else:
        if not results_value or not registered:
            raise ValueError(
                f"{path}: give model.nnunet_results for a registered model id, or model.checkpoint"
            )
        results = Path(os.path.expanduser(str(results_value))).resolve()
        checkpoint = (results / registered["results_directory"] / f"fold_{registered['fold']}"
                      / registered["checkpoint_name"])
    if not checkpoint.is_file():
        raise ValueError(
            f"model checkpoint not found: {checkpoint}. Fetch it with `autohijdra models fetch "
            "--accept-noncommercial-license`."
        )
    expected = model.get("checkpoint_sha256") or registered.get("sha256")
    if not expected:
        raise ValueError(f"{path}: no SHA-256 is pinned for {checkpoint.name}; give checkpoint_sha256")
    if sha(checkpoint) != str(expected).lower():
        raise ValueError(f"checkpoint SHA-256 mismatch: {checkpoint}")
    files = {str(checkpoint): str(expected).lower()}
    pinned = dict(model.get("companion_sha256") or {})
    if registered.get("sha256") == str(expected).lower():
        pinned = {**registered.get("companion_sha256", {}), **pinned}
    for name in ("plans.json", "dataset.json"):
        companion = checkpoint.parents[1] / name
        if name not in pinned:
            raise ValueError(
                f"{path}: no SHA-256 is pinned for {name}; give model.companion_sha256.{name}"
            )
        if not companion.is_file() or sha(companion) != str(pinned[name]).lower():
            raise ValueError(f"model metadata missing or SHA-256 mismatch: {companion}")
        files[str(companion)] = str(pinned[name]).lower()

    extra_args = [str(value) for value in model.get("extra_args", ())]
    device = model.get("device")
    if device is not None:
        if device not in {"cpu", "cuda", "mps"}:
            raise ValueError(f"{path}: model.device must be cpu, cuda or mps")
        if "-device" in extra_args:
            raise ValueError(f"{path}: give the device either as model.device or in extra_args")
        extra_args = ["-device", device, *extra_args]
    environment = {str(key): str(value) for key, value in (model.get("environment") or {}).items()}
    environment["nnUNet_results"] = str(results)
    threads = model.get("threads")
    if threads is not None:
        if type(threads) is not int or threads <= 0:
            raise ValueError(f"{path}: model.threads must be a positive integer")
        environment.update(OMP_NUM_THREADS=str(threads), MKL_NUM_THREADS=str(threads))
    config = {
        "executable": os.path.expanduser(str(model.get("executable", "nnUNetv2_predict"))),
        "dataset": str(model.get("dataset", registered.get("dataset", "001"))),
        "configuration": str(model.get("configuration", registered.get("configuration", "3d_fullres"))),
        "fold": str(model.get("fold", registered.get("fold", "0"))),
        "checkpoint_name": str(model.get("checkpoint_name", checkpoint.name)),
        "extra_args": extra_args,
        "environment": environment,
        "timeout_seconds": float(model.get("timeout_seconds", 1800)),
    }
    atlas_files = {str(item.resolve()): sha(item) for item in sorted(atlas.rglob("*"))
                   if item.is_file()}
    return {"id": model_id, "config": config, "files": files}, atlas, atlas_files


def harmonize_reference(original: Path, destination: Path) -> list[int]:
    """Write ``original != 0`` as a uint8 mask on the same grid; return its labels.

    No resampling. Re-running is safe: an existing destination is kept when it
    already holds exactly this mask, and refused when it holds anything else,
    so two tools can share the directory and a manifest's hashes stay stable.
    """
    import nibabel as nib
    import numpy as np

    mask = nib.load(original)
    data = np.asarray(mask.dataobj)
    labels = [int(value) for value in np.unique(data)]
    if not set(labels) <= {0, 1, 2}:
        raise ValueError(f"unexpected source encoding in {original}: {labels}")
    binary = (data != 0).astype(np.uint8)
    if destination.exists():
        existing = nib.load(destination)
        if (existing.shape != binary.shape
                or not np.array_equal(np.asarray(existing.dataobj), binary)
                or not np.allclose(existing.affine, mask.affine)):
            raise ValueError(
                f"{destination} already exists with different content; use a new run directory"
            )
        return labels
    destination.parent.mkdir(parents=True, exist_ok=True)
    canonical = nib.Nifti1Image(binary, mask.affine, mask.header.copy())
    canonical.set_data_dtype(np.uint8)
    nib.save(canonical, destination)
    return labels


def cli(main: Callable[[], None]) -> None:
    """Run a tool's ``main`` and report a failure as one line, not a traceback."""
    try:
        main()
    except (OSError, ValueError, KeyError, RuntimeError, json.JSONDecodeError) as error:
        if os.environ.get("AUTOHIJDRA_DEBUG", "").strip().lower() not in {"", "0", "false", "no"}:
            raise
        message = error.args[0] if isinstance(error, KeyError) and error.args else error
        print(f"Error: {' '.join(str(message).split())}", file=sys.stderr)
        raise SystemExit(1) from error
