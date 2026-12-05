"""Correct a preliminary Seg-CQ500 manifest using upstream CT and mask semantics.

Historical repair tool. The first Seg-CQ500 staging of the v0.1.1 evaluation
pointed at ``brain.nii.gz`` (a brain mask, not the CT) and at unharmonized
reference masks; this tool rewrote that manifest to use ``CT.nii`` and binary
references. A manifest written by the current
``prepare_seg_cq500_evaluation`` already has both and does not need it.

It reads ``seg-cq500-config.json`` in the run directory and writes
``seg-cq500-manifest-corrected.json`` and ``seg-cq500-config-corrected.json``
beside it. It shares the harmonized-reference directory with the preparation
tool: masks that already exist there are verified and reused, never
overwritten, so the two tools can be run in either order.

    python -m research.tools.correct_seg_manifest --root "$ROOT" --run-name NAME
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from research.tools.prepare_seg_cq500_evaluation import HARMONIZED_DIRECTORY
from research.tools.public_evaluation_config import (
    DEFAULT_RUN_NAME, cli, harmonize_reference, save, sha,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True,
                        help="working directory that holds artifacts/")
    parser.add_argument("--run-name", default=DEFAULT_RUN_NAME,
                        help=f"run directory under ROOT/artifacts (default: {DEFAULT_RUN_NAME})")
    parser.add_argument("--output", type=Path,
                        help="run directory (default: ROOT/artifacts/RUN_NAME)")
    args = parser.parse_args()
    root = (args.output or args.root / "artifacts" / args.run_name).resolve()
    config_path = root / "seg-cq500-config.json"
    if not config_path.is_file():
        raise ValueError(
            f"{config_path} not found; run prepare_seg_cq500_evaluation for this run directory first"
        )
    config = json.loads(config_path.read_text())
    cases = json.loads(Path(config["manifest"]).read_text())["cases"]
    harmonized = root / HARMONIZED_DIRECTORY
    audit = []
    for case in cases:
        directory = Path(case["image"]).parent
        image = directory / "CT.nii"
        # Always harmonize from the upstream mask, never from an earlier copy.
        original = Path(case.get("original_reference") or case["reference"])
        reference = harmonized / (case["case_id"] + ".nii.gz")
        labels = harmonize_reference(original, reference)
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
    save(root / "seg-cq500-harmonization-corrected.json", {
        "source": "Seg-CQ500/tools source loader img_as_bool; binary nonzero foreground",
        "records": audit, "selected": len(cases),
        "preliminary_run_invalid_input": "brain.nii.gz is a brain mask, not CT; no valid CT results claimed",
    })
    print(json.dumps({"corrected_cases": len(cases)}))


if __name__ == "__main__":
    cli(main)
