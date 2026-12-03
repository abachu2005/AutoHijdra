"""Run the imported-mask technical route on a paired NIfTI cohort."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from autohijdra.pipeline import file_sha256, run_imported_mask_case


def run(root: Path, output: Path) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for image_path in sorted(root.rglob("*_ct.nii.gz")):
        case_id = image_path.name.removesuffix("_ct.nii.gz")
        mask_path = image_path.with_name(f"{case_id}_seg.nii.gz")
        started = time.perf_counter()
        record: dict[str, object] = {
            "patient_id": case_id,
            "case_id": case_id,
            "run_id": "imported-mask-v1",
            "input_route": "imported_reference_mask",
            "reference_role": "expert_binary_blood_mask_input",
            "reference_interpretation": "all_nonzero_labels_are_blood",
            "dataset_id": "rio-hortega-zenodo-8228847",
            "dataset_license": "CC-BY-4.0",
            "cache_state": "cold",
        }
        try:
            if not mask_path.is_file():
                raise FileNotFoundError("paired expert mask is missing")
            session, evidence = run_imported_mask_case(
                image_path, mask_path, case_id=case_id
            )
            record.update(
                {
                    "status": "completed",
                    "software_version": "0.1.0",
                    "anatomy_version": evidence["localization"]["method"],
                    "ruleset_version": evidence["dependencies"]["scorer"],
                    "input_sha256": evidence["dependencies"]["image_sha256"],
                    "reference_sha256": file_sha256(mask_path),
                    "regions": [
                        {
                            "region_id": region_id,
                            "region_group": (
                                "ventricle"
                                if region_id.endswith("ventricle")
                                else "cistern"
                            ),
                            "status": (
                                "proposed"
                                if review.proposed_grade is not None
                                else "abstained"
                            ),
                            "proposed_grade": review.proposed_grade,
                        }
                        for region_id, review in session.regions.items()
                    ],
                }
            )
        except Exception as error:
            record.update(
                {
                    "status": "failed",
                    "failure_code": type(error).__name__,
                    "failure_detail": str(error),
                    "regions": [],
                }
            )
        record["runtime_seconds"] = time.perf_counter() - started
        records.append(record)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    records = run(args.root, args.output)
    print(
        json.dumps(
            {
                "attempted": len(records),
                "completed": sum(row["status"] == "completed" for row in records),
                "failed": sum(row["status"] == "failed" for row in records),
                "output": str(args.output),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
