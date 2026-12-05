"""Prespecify the BHSD subtype cohort before inference.

Screens every pixel-annotated BHSD volume, selects every scan with annotated
SAH (label 4) and writes, into the run directory:

    bhsd-eligibility.json   every screened scan and why it was or was not selected
    bhsd-manifest.json      the selected cases with file hashes
    bhsd-config.json        the frozen configuration for run_public_ct_evaluation

Selection uses the reference labels only to decide SAH-positive or not; no
prediction, score or outcome is consulted. Example:

    python -m research.tools.prepare_public_worker_evaluation \\
        --root "$ROOT" --model-config model.json --expect-bhsd-cases 192

This is a technical transfer evaluation, not clinical validation.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import nibabel as nib
import numpy as np

from research.tools.public_evaluation_config import (  # noqa: F401 - sha/save re-exported
    BHSD_CLASS_NAMES, CHARITE_CLASS_NAMES, CHARITE_SOURCE, add_common_arguments, apply_case_header_policies, apply_flags,
    cli, geometry_block, model_and_atlas, run_directory, save, sha, source_files,
)

BHSD_SOURCE = "https://github.com/White65534/BHSD"
BHSD_LABEL_SOURCE = "https://github.com/White65534/BHSD/blob/main/dataset.json"


def bhsd_cohort(data: Path) -> tuple[list[dict], list[dict]]:
    """Return ``(selected manifest cases, eligibility row for every scan)``."""
    images = sorted((data / "images").glob("*.nii.gz"))
    if not images:
        raise ValueError(
            f"no BHSD images under {data / 'images'}; expected the extracted label_192 folder "
            "with images/ and 'ground truths/'"
        )
    cases, eligibility = [], []
    for image in images:
        reference = data / "ground truths" / image.name
        row = {"case_id": image.name[:-7], "image": str(image), "reference": str(reference)}
        try:
            mask = nib.load(reference)
            labels, counts = np.unique(np.asarray(mask.dataobj), return_counts=True)
            row["label_voxels"] = {str(int(k)): int(v) for k, v in zip(labels, counts)}
            if not set(labels) <= {0, 1, 2, 3, 4, 5}:
                raise ValueError("undeclared labels")
            row["eligible"] = bool(np.any(labels == 4))
            row["reason"] = "prespecified SAH-positive label 4" if row["eligible"] else "no annotated SAH"
            if row["eligible"]:
                cases.append({
                    **{k: row[k] for k in ("case_id", "image", "reference")},
                    "dataset_id": "bhsd", "image_sha256": sha(image),
                    "reference_sha256": sha(reference),
                    "input_domain": "CT_BHSD_released_NIfTI",
                    "input_domain_source": BHSD_SOURCE,
                    "reference_semantics": {"target": "SAH_IVH", "source": BHSD_LABEL_SOURCE},
                    "label_mapping": {
                        "kind": "subtype_union", "allowed_labels": [0, 1, 2, 3, 4, 5],
                        "foreground_labels": [3, 4], "subtypes": {"SAH": [4], "IVH": [3]},
                        "class_names": dict(BHSD_CLASS_NAMES),
                    },
                })
        except Exception as error:  # noqa: BLE001 - an unreadable scan is recorded, not fatal
            row.update(eligible=False, reason=str(error))
        eligibility.append(row)
    return cases, eligibility


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_arguments(parser)
    parser.add_argument(
        "--bhsd-directory", type=Path,
        help="extracted label_192 folder (default: ROOT/datasets/bhsd/extracted/label_192)",
    )
    parser.add_argument(
        "--expect-bhsd-cases", type=int,
        help="stop unless exactly this many scans are screened (the full release has 192)",
    )
    parser.add_argument(
        "--benchmark-id", default="PUBLIC-BHSD-SAH",
        help="identifier recorded in the configuration (default: PUBLIC-BHSD-SAH)",
    )
    parser.add_argument(
        "--evaluation-name", default="bhsd-evaluation",
        help="results directory name inside the run directory (default: bhsd-evaluation)",
    )
    parser.add_argument(
        "--no-downstream", action="store_true",
        help="segmentation metrics only; skip localization, strict rules and estimates",
    )
    args = parser.parse_args()
    output = run_directory(args)
    data = (args.bhsd_directory or args.root / "datasets/bhsd/extracted/label_192").resolve()
    cases, eligibility = bhsd_cohort(data)
    if args.expect_bhsd_cases is not None and len(eligibility) != args.expect_bhsd_cases:
        raise ValueError(
            f"BHSD inventory expected {args.expect_bhsd_cases} cases, got {len(eligibility)}")
    if not cases:
        raise ValueError("no SAH-positive BHSD scan was found; nothing to evaluate")
    flagged = apply_flags(cases, args.flag_cases)
    declared = apply_case_header_policies(cases, args.case_header_policies)
    screened = len(eligibility)
    save(output / "bhsd-eligibility.json", {
        "selection": f"all {screened} pixel-annotated scans audited; "
                     "select every SAH-positive scan before inference",
        "screened": screened, "selected": len(cases), "records": eligibility,
    })
    manifest = output / "bhsd-manifest.json"
    save(manifest, {"cases": cases})
    model, atlas, atlas_files = model_and_atlas(args.model_config)
    config = {
        "benchmark_id": args.benchmark_id, "route": "nnunet_inference",
        "manifest": str(manifest), "manifest_sha256": sha(manifest),
        "output": str(output / args.evaluation_name),
        "source_files": source_files(args.source),
        "geometry": geometry_block(args.header_policy),
        "model": model,
        "prediction": {
            "semantics": {"target": "SAH_IVH", "source": CHARITE_SOURCE},
            "label_mapping": {"kind": "subtype_union", "allowed_labels": [0, 1, 2, 3, 4, 5, 6],
                              "foreground_labels": [1, 2], "subtypes": {"SAH": [1], "IVH": [2]},
                              "class_names": dict(CHARITE_CLASS_NAMES)},
        },
        "eligibility": {
            "description": f"Every SAH-positive case from all {screened} pixel-annotated BHSD "
                           "scans; no outcome or score selection",
            "dataset_ids": ["bhsd"], "input_domains": ["CT_BHSD_released_NIfTI"],
            "model_input_domain": "CT_Charite_native_NCCT",
            "domain_shift_experiment": {"enabled": True, "rationale": "Prespecified external transfer, not clinical validation; source preprocessing and training overlap unresolved"},
        },
        "downstream": (
            {"enabled": False, "estimate": False} if args.no_downstream else
            {"enabled": True, "estimate": True, "atlas_directory": str(atlas),
             "atlas_files": atlas_files}
        ),
    }
    save(output / "bhsd-config.json", config)
    print(json.dumps({
        "bhsd_screened": screened, "bhsd_selected": len(cases), "flagged_cases": flagged, "case_header_policies": declared,
        "config": str(output / "bhsd-config.json"),
    }))


if __name__ == "__main__":
    cli(main)
