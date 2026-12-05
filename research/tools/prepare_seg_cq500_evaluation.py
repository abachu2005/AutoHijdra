"""Freeze every Seg-CQ500 case for explicit incomplete-task transfer overlap.

The reference is a binary all-haemorrhage mask; the model has no epidural
class, so the result is overlap on an incomplete task, never all-ICH accuracy.
Writes, into the run directory:

    seg-cq500-harmonized-references/   binary uint8 copy of each mask (no resampling)
    seg-cq500-harmonization.json       what was done to each reference
    seg-cq500-manifest.json            every CT/mask pair with file hashes
    seg-cq500-config.json              the frozen configuration for run_public_ct_evaluation

Example:

    python -m research.tools.prepare_seg_cq500_evaluation \\
        --root "$ROOT" --model-config model.json --expect-pairs 51

Re-running into the same run directory is safe: harmonized masks that already
exist are verified and kept.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.tools.public_evaluation_config import (
    CHARITE_CLASS_NAMES, CHARITE_SOURCE, add_common_arguments, apply_case_header_policies, apply_flags, cli,
    geometry_block, harmonize_reference, model_and_atlas, run_directory, save, sha, source_files,
)

HARMONIZED_DIRECTORY = "seg-cq500-harmonized-references"


def seg_cq500_cohort(volumes: Path, harmonized: Path) -> tuple[list[dict], list[dict]]:
    """Return ``(manifest cases, harmonization audit rows)`` for every pair."""
    if not volumes.is_dir():
        raise ValueError(
            f"no Seg-CQ500 volumes under {volumes}; expected the extracted "
            "Seg-CQ500/data/volumes folder"
        )
    cases, audit = [], []
    for directory in sorted(volumes.iterdir()):
        image, original = directory / "CT.nii", directory / "ICH_mask.nii.gz"
        if not (image.is_file() and original.is_file()):
            continue
        reference = harmonized / (directory.name + ".nii.gz")
        labels = harmonize_reference(original, reference)
        audit.append({
            "case_id": directory.name, "original_labels": labels,
            "original_reference_sha256": sha(original),
            "harmonized_reference_sha256": sha(reference),
            "operation": "upstream Boolean foreground semantics; no spatial resampling",
        })
        cases.append({
            "case_id": directory.name, "dataset_id": "seg-cq500",
            "image": str(image), "reference": str(reference),
            "original_reference": str(original), "original_reference_sha256": sha(original),
            "image_sha256": sha(image), "reference_sha256": sha(reference),
            "input_domain": "CT_SegCQ500_released_CT_NIfTI",
            "input_domain_source": "https://zenodo.org/records/8063221",
            "reference_semantics": {"target": "ALL_ICH", "included_classes": ["SAH", "IVH", "IPH", "SDH", "EDH"],
                                    "source": "https://doi.org/10.3389/fnimg.2023.1157565"},
            "label_mapping": {"kind": "binary", "allowed_labels": [0, 1], "foreground_labels": [1]},
        })
    return cases, audit


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_common_arguments(parser)
    parser.add_argument(
        "--seg-cq500-directory", type=Path,
        help="extracted Seg-CQ500 folder (default: ROOT/datasets/seg_cq500/extracted/Seg-CQ500)",
    )
    parser.add_argument(
        "--expect-pairs", type=int,
        help="stop unless exactly this many CT/mask pairs are found (the full release has 51)",
    )
    parser.add_argument(
        "--benchmark-id", default="PUBLIC-SEGCQ500-PARTIAL-TRANSFER",
        help="identifier recorded in the configuration",
    )
    parser.add_argument(
        "--evaluation-name", default="seg-cq500-evaluation",
        help="results directory name inside the run directory (default: seg-cq500-evaluation)",
    )
    args = parser.parse_args()
    output = run_directory(args)
    dataset = (args.seg_cq500_directory
               or args.root / "datasets/seg_cq500/extracted/Seg-CQ500").resolve()
    cases, audit = seg_cq500_cohort(dataset / "data/volumes", output / HARMONIZED_DIRECTORY)
    if args.expect_pairs is not None and len(cases) != args.expect_pairs:
        raise ValueError(f"expected {args.expect_pairs} Seg-CQ500 pairs, got {len(cases)}")
    if not cases:
        raise ValueError("no Seg-CQ500 CT/mask pair was found; nothing to evaluate")
    flagged = apply_flags(cases, args.flag_cases)
    declared = apply_case_header_policies(cases, args.case_header_policies)
    save(output / "seg-cq500-harmonization.json", {
        "selected": len(cases), "records": audit,
        "source": "Seg-CQ500/tools source loader img_as_bool; nonzero binary foreground",
    })
    manifest = output / "seg-cq500-manifest.json"
    save(manifest, {"cases": cases})
    model, _, _ = model_and_atlas(args.model_config)
    config = {
        "benchmark_id": args.benchmark_id, "route": "nnunet_inference",
        "manifest": str(manifest), "manifest_sha256": sha(manifest),
        "output": str(output / args.evaluation_name),
        "allow_partial_target_overlap": True,
        "source_files": source_files(args.source),
        "geometry": geometry_block(args.header_policy),
        "model": model,
        "prediction": {
            "semantics": {"target": "ICH_PARTIAL_COVERAGE", "complete_target": False,
                          "covered_classes": ["SAH", "IVH", "IPH", "SDH"], "missing_classes": ["EDH"],
                          "source": CHARITE_SOURCE},
            "label_mapping": {"kind": "blood_union", "allowed_labels": list(range(7)),
                              "foreground_labels": [1, 2, 4, 6],
                              "class_names": dict(CHARITE_CLASS_NAMES)},
        },
        "eligibility": {
            "description": f"All {len(cases)} binary ICH mask pairs, no overlap-based or "
                           "anatomy-based exclusions",
            "dataset_ids": ["seg-cq500"], "input_domains": ["CT_SegCQ500_released_CT_NIfTI"],
            "model_input_domain": "CT_Charite_native_NCCT",
            "domain_shift_experiment": {"enabled": True, "rationale": "Incomplete-task external transfer overlap; no trained EDH class, no clinical validation"},
        },
        "downstream": {"enabled": False, "estimate": False},
    }
    save(output / "seg-cq500-config.json", config)
    print(json.dumps({
        "selected": len(cases), "missing_model_class": "EDH", "Hijdra_evaluation": False,
        "flagged_cases": flagged, "case_header_policies": declared, "config": str(output / "seg-cq500-config.json"),
    }))


if __name__ == "__main__":
    cli(main)
