"""Frozen, segmentation-only replication; never independent validation."""
from __future__ import annotations

import hashlib
import json
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from test_swin_checkpoint import sha256


ROOT = Path("/mnt/autohijdra")
OUTPUT = ROOT / "artifacts/swin-replication-v1"
CHECKPOINT = ROOT / "models/swin/checkpoint.pth"
RUNNER = ROOT / "models/swin/smoke-v1.py"
DIGEST = "e9089fa11a75ce6c5e36ff5ab85303b3717216f37e21be5ddad0184f668e2b15"


def save(path: Path, value: object) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def upload(path: Path) -> None:
    request = urllib.request.Request(
        "http://169.254.169.254/metadata/identity/oauth2/token"
        "?api-version=2018-02-01&resource=https%3A%2F%2Fstorage.azure.com%2F",
        headers={"Metadata": "true"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        token = json.load(response)["access_token"]
    request = urllib.request.Request(
        "https://autohijdra51cac1f2.blob.core.windows.net/artifacts/"
        "swin-replication-v1/" + str(path.relative_to(OUTPUT)),
        data=path.read_bytes(), method="PUT",
        headers={
            "Authorization": "Bearer " + token, "x-ms-version": "2023-11-03",
            "x-ms-blob-type": "BlockBlob", "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        if response.status != 201:
            raise RuntimeError(f"upload failed: {response.status}")


def main() -> None:
    OUTPUT.mkdir(exist_ok=False)
    dataset = ROOT / "datasets/rio_hortega/subarachnoid_hemorrhage_rhuh"
    cases = []
    for number in range(1, 101):
        case_id = f"sah_rhuh_{number:03d}"
        image = dataset / case_id / f"{case_id}_ct.nii.gz"
        reference = dataset / case_id / f"{case_id}_seg.nii.gz"
        cases.append({
            "case_id": case_id, "image": str(image), "reference": str(reference),
            "input_sha256": sha256(image), "reference_sha256": sha256(reference),
        })
    if sha256(CHECKPOINT) != DIGEST:
        raise ValueError("checkpoint mismatch")
    spec = {
        "benchmark_id": "SWIN-REPLICATION-20261001-V1",
        "study_role": "technical_replication_training_overlap_unknown",
        "independent_validation": False, "end_to_end_hijdra": False,
        "selection": "all 100 sequential public cohort IDs; case 001 previously smoke-tested",
        "input_domain": "rio_hortega_skull_stripped_template_normalized",
        "dataset_source": "https://doi.org/10.5281/zenodo.8228847",
        "reference_target": "binary blood as annotated; not regional Hijdra",
        "runner_sha256": sha256(RUNNER),
        "orchestrator_sha256": sha256(Path(__file__)),
        "checkpoint_sha256": DIGEST,
        "case_timeout_seconds": 120, "cases": cases,
    }
    spec_hash = hashlib.sha256(
        json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    save(OUTPUT / "run_spec.json", {"run_spec_sha256": spec_hash, **spec})
    upload(OUTPUT / "run_spec.json")
    records = []
    for case in cases:
        case_id = case["case_id"]
        destination = OUTPUT / case_id
        started = time.perf_counter()
        try:
            with (OUTPUT / f"{case_id}.log").open("xb") as log:
                result = subprocess.run(
                    [sys.executable, str(RUNNER), "--checkpoint", str(CHECKPOINT),
                     "--sha256", DIGEST, "--image", case["image"],
                     "--reference", case["reference"], "--output", str(destination)],
                    stdout=log, stderr=subprocess.STDOUT, timeout=120, check=False,
                )
            if result.returncode:
                raise RuntimeError(f"inference exit {result.returncode}")
            record = json.loads((destination / "record.json").read_text())
            if record["status"] != "completed":
                raise ValueError("noncompleted inference")
            for field in ("input_sha256", "reference_sha256"):
                if record[field] != case[field]:
                    raise ValueError(f"{field} changed")
            if record["runner_sha256"] != spec["runner_sha256"]:
                raise ValueError("runner changed")
        except Exception as error:
            record = {
                "status": "failed", "error_type": type(error).__name__,
                "error": str(error), "runtime_seconds": time.perf_counter() - started,
                **case,
            }
        record.update(case_id=case_id, run_spec_sha256=spec_hash)
        records.append(record)
        save(OUTPUT / "records.json", records)
        upload(OUTPUT / "records.json")
        print(f"{len(records)}/100 {case_id}: {record['status']} dice={record.get('dice')}", flush=True)
    complete = [record for record in records if record["status"] == "completed"]
    dice = [record["dice"] for record in complete]
    summary = {
        "benchmark_id": spec["benchmark_id"], "run_spec_sha256": spec_hash,
        "study_role": spec["study_role"], "independent_validation": False,
        "end_to_end_hijdra": False, "attempted": len(records),
        "completed": len(complete), "failed": len(records) - len(complete),
        "records_sha256": sha256(OUTPUT / "records.json"),
        "dice_mean_completed": statistics.mean(dice) if dice else None,
        "dice_sd_completed": statistics.stdev(dice) if len(dice) > 1 else None,
        "dice_median_completed": statistics.median(dice) if dice else None,
        "dice_min_completed": min(dice) if dice else None,
        "dice_max_completed": max(dice) if dice else None,
        "dice_mean_failed_as_zero_sensitivity": sum(dice) / len(records),
        "median_runtime_seconds_completed": statistics.median(
            [record["runtime_seconds"] for record in complete]
        ) if complete else None,
    }
    save(OUTPUT / "summary.json", summary)
    upload(OUTPUT / "summary.json")
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
