"""Prespecify BHSD subtype and Seg-CQ500 transfer cohorts before inference."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import nibabel as nib
import numpy as np


def sha(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def save(path: Path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/mnt/autohijdra"))
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    root, source = args.root, args.source
    output = root / "artifacts/public-ct-freeze-20261202"
    output.mkdir(parents=True, exist_ok=True)
    cases, eligibility = [], []
    data = root / "datasets/bhsd/extracted/label_192"
    for image in sorted((data / "images").glob("*.nii.gz")):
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
                    "input_domain_source": "https://github.com/White65534/BHSD",
                    "reference_semantics": {
                        "target": "SAH_IVH", "source": "https://github.com/White65534/BHSD/blob/main/dataset.json",
                    },
                    "label_mapping": {
                        "kind": "subtype_union", "allowed_labels": [0, 1, 2, 3, 4, 5],
                        "foreground_labels": [3, 4], "subtypes": {"SAH": [4], "IVH": [3]},
                    },
                })
        except Exception as error:
            row.update(eligible=False, reason=str(error))
        eligibility.append(row)
    if len(eligibility) != 192:
        raise ValueError(f"BHSD inventory expected 192 cases, got {len(eligibility)}")
    save(output / "bhsd-eligibility.json", {
        "selection": "all 192 pixel-annotated scans audited; select every SAH-positive scan before inference",
        "screened": len(eligibility), "selected": len(cases), "records": eligibility,
    })
    manifest = output / "bhsd-manifest.json"
    save(manifest, {"cases": cases})
    previous = json.loads((root / "artifacts/ct-only-recovery-v3/benchmark-config.json").read_text())
    model = previous["model"]
    checkpoint = Path(model["checkpoint"])
    config_keys = ("executable", "dataset", "configuration", "fold", "checkpoint_name",
                   "extra_args", "environment", "timeout_seconds")
    model_config = {k: model[k] for k in config_keys}
    model_config["timeout_seconds"] = 1800
    model_config["extra_args"] = ["-device", "cpu", "--disable_tta", "-npp", "1", "-nps", "1"]
    model_config["environment"].update(OMP_NUM_THREADS="4", MKL_NUM_THREADS="4")
    companions = {
        str(checkpoint): model["checkpoint_sha256"],
        **{str(p): sha(p) for p in checkpoint.parents[1].glob("*.json")},
    }
    atlas = Path(previous["atlas_directory"])
    config = {
        "benchmark_id": "PUBLIC-BHSD-SAH-20261202-v1", "route": "nnunet_inference",
        "manifest": str(manifest), "manifest_sha256": sha(manifest),
        "output": str(output / "bhsd-evaluation"),
        "source_files": {str(source / "research/tools/run_public_ct_evaluation.py"): sha(source / "research/tools/run_public_ct_evaluation.py")},
        "model": {"id": model["id"], "config": model_config, "files": companions},
        "prediction": {
            "semantics": {"target": "SAH_IVH", "source": "https://github.com/claim-berlin/aSAH-multiclass-segmentation"},
            "label_mapping": {"kind": "subtype_union", "allowed_labels": [0, 1, 2, 3, 4, 5, 6],
                              "foreground_labels": [1, 2], "subtypes": {"SAH": [1], "IVH": [2]}},
        },
        "eligibility": {
            "description": "Every SAH-positive case from all 192 pixel-annotated BHSD scans; no outcome or score selection",
            "dataset_ids": ["bhsd"], "input_domains": ["CT_BHSD_released_NIfTI"],
            "model_input_domain": "CT_Charite_native_NCCT",
            "domain_shift_experiment": {"enabled": True, "rationale": "Prespecified external transfer, not clinical validation; source preprocessing and training overlap unresolved"},
        },
        "downstream": {
            "enabled": True, "estimate": True, "atlas_directory": str(atlas),
            "atlas_files": {str(p): sha(p) for p in atlas.rglob("*") if p.is_file()},
        },
    }
    save(output / "bhsd-config.json", config)
    seg = root / "datasets/seg_cq500/extracted/Seg-CQ500"
    rows = []
    for directory in sorted((seg / "data/volumes").iterdir()):
        image, reference = directory / "CT.nii", directory / "ICH_mask.nii.gz"
        if image.is_file() and reference.is_file():
            rows.append({"case_id": directory.name, "image_sha256": sha(image),
                         "reference_sha256": sha(reference),
                         "status": "model_target_incompatible", "dice": None,
                         "reason": "Available Charite model predicts SAH/IVH, not all ICH; binary masks cannot establish SAH/IVH truth"})
    if len(rows) != 51:
        raise ValueError(f"Seg-CQ500 expected 51 pairs, got {len(rows)}")
    save(output / "seg-cq500-access-audit.json", {
        "screened": len(rows), "segmentation_completed": 0, "metrics_available": 0,
        "status": "staged_target_incompatible_with_available_model", "records": rows,
        "limitations": ["Do not report SAH/IVH-vs-all-ICH Dice as segmentation accuracy.",
                       "An all-ICH model with documented licenses and geometry contract is required."],
        "archive_license": (seg / "LICENSE").read_text() if (seg / "LICENSE").is_file() else None,
        "archive_readme": (seg / "README.md").read_text(),
    })
    print(json.dumps({"bhsd_screened": len(eligibility), "bhsd_selected": len(cases), "seg_cq500_screened": len(rows)}))


if __name__ == "__main__":
    main()
