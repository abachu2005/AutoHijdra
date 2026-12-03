"""Freeze all 51 Seg-CQ500 cases for explicit incomplete-task transfer overlap."""
import argparse
import json
from pathlib import Path

import nibabel as nib
import numpy as np

from research.tools.prepare_public_worker_evaluation import save, sha

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, default=Path("/mnt/autohijdra"))
parser.add_argument("--source", type=Path, required=True)
args = parser.parse_args()
root = args.root / "artifacts/public-ct-freeze-20261202"
config = json.loads((root / "bhsd-config-corrected.json").read_text())
cases = []
harmonized = root / "seg-harmonized-references"
harmonized.mkdir(exist_ok=False)
encoding_audit = []
for directory in sorted((args.root / "datasets/seg_cq500/extracted/Seg-CQ500/data/volumes").iterdir()):
    image, reference = directory / "CT.nii", directory / "ICH_mask.nii.gz"
    if image.is_file() and reference.is_file():
        original = reference
        mask = nib.load(original)
        data = np.asarray(mask.dataobj)
        labels = np.unique(data).tolist()
        if not set(labels) <= {0, 1, 2}:
            raise ValueError(f"Unexpected source binary encoding: {directory.name}: {labels}")
        reference = harmonized / (directory.name + ".nii.gz")
        canonical = nib.Nifti1Image((data != 0).astype(np.uint8), mask.affine, mask.header.copy())
        canonical.set_data_dtype(np.uint8)
        nib.save(canonical, reference)
        encoding_audit.append({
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
if len(cases) != 51:
    raise ValueError("expected all 51 Seg-CQ500 pairs")
save(root / "seg-cq500-harmonization.json", {
    "selected": len(cases), "records": encoding_audit,
    "source": "Seg-CQ500/tools source loader img_as_bool; nonzero binary foreground",
})
manifest = root / "seg-cq500-manifest.json"
save(manifest, {"cases": cases})
config.update(
    benchmark_id="PUBLIC-SEGCQ500-PARTIAL-TRANSFER-20261202-v1",
    manifest=str(manifest), manifest_sha256=sha(manifest),
    output=str(root / "seg-cq500-evaluation"),
    allow_partial_target_overlap=True,
    source_files={str(args.source / "research/tools/run_public_ct_evaluation.py"):
                  sha(args.source / "research/tools/run_public_ct_evaluation.py")},
    prediction={
        "semantics": {"target": "ICH_PARTIAL_COVERAGE", "complete_target": False,
                      "covered_classes": ["SAH", "IVH", "IPH", "SDH"], "missing_classes": ["EDH"],
                      "source": "https://github.com/claim-berlin/aSAH-multiclass-segmentation"},
        "label_mapping": {"kind": "blood_union", "allowed_labels": list(range(7)),
                          "foreground_labels": [1, 2, 4, 6],
                          "class_names": {"0": "background", "1": "SAH", "2": "IVH",
                                          "3": "ventricle", "4": "IPH", "5": "aneurysm", "6": "SDH"}},
    },
    eligibility={
        "description": "All 51 binary ICH mask pairs, no overlap-based or anatomy-based exclusions",
        "dataset_ids": ["seg-cq500"], "input_domains": ["CT_SegCQ500_released_CT_NIfTI"],
        "model_input_domain": "CT_Charite_native_NCCT",
        "domain_shift_experiment": {"enabled": True, "rationale": "Incomplete-task external transfer overlap; no trained EDH class, no clinical validation"},
    },
    downstream={"enabled": False, "estimate": False},
)
save(root / "seg-cq500-config.json", config)
print(json.dumps({"selected": len(cases), "missing_model_class": "EDH", "Hijdra_evaluation": False}))
