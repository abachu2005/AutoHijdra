"""Correct preliminary Seg-CQ500 staging using upstream CT and mask semantics."""
import argparse
import json
from pathlib import Path

import nibabel as nib
import numpy as np

from research.tools.prepare_public_worker_evaluation import save, sha

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, default=Path("/mnt/autohijdra"))
args = parser.parse_args()
root = args.root / "artifacts/public-ct-freeze-20261202"
config = json.loads((root / "seg-cq500-config.json").read_text())
cases = json.loads(Path(config["manifest"]).read_text())["cases"]
harmonized = root / "seg-harmonized-references"
harmonized.mkdir(exist_ok=False)
audit = []
for case in cases:
    directory = Path(case["image"]).parent
    image = directory / "CT.nii"
    original = Path(case["reference"])
    mask = nib.load(original)
    data = np.asarray(mask.dataobj)
    labels = np.unique(data).tolist()
    if not set(labels) <= {0, 1, 2}:
        raise ValueError(f"Unexpected source encoding {case['case_id']}: {labels}")
    reference = harmonized / (case["case_id"] + ".nii.gz")
    canonical = nib.Nifti1Image((data != 0).astype(np.uint8), mask.affine, mask.header.copy())
    canonical.set_data_dtype(np.uint8)
    nib.save(canonical, reference)
    case.update(image=str(image), image_sha256=sha(image),
                reference=str(reference), reference_sha256=sha(reference),
                original_reference=str(original), original_reference_sha256=sha(original),
                input_domain="CT_SegCQ500_released_CT_NIfTI")
    audit.append({"case_id": case["case_id"], "original_labels": labels,
                  "original_reference_sha256": sha(original),
                  "harmonized_reference_sha256": sha(reference),
                  "image_sha256": sha(image),
                  "operation": "explicit upstream Boolean foreground harmonization; no spatial resampling"})
manifest = root / "seg-cq500-manifest-corrected.json"
save(manifest, {"cases": cases})
config.update(manifest=str(manifest), manifest_sha256=sha(manifest),
              output=str(root / "seg-cq500-evaluation-corrected"))
config["eligibility"]["input_domains"] = ["CT_SegCQ500_released_CT_NIfTI"]
save(root / "seg-cq500-config-corrected.json", config)
save(root / "seg-cq500-harmonization.json", {
    "source": "Seg-CQ500/tools source loader img_as_bool; binary nonzero foreground",
    "records": audit, "selected": len(cases),
    "preliminary_run_invalid_input": "brain.nii.gz is a brain mask, not CT; no valid CT results claimed",
})
print(json.dumps({"corrected_cases": len(cases)}))
