"""Confirm retained Río Hortega results without rerunning patient inference."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from research.tools.build_technical_evidence import redact_public


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(root: Path):
    sources = {
        "segmentation": root / "research/aans/evidence/swin-replication-v1",
        "strict": root / ".research-cache/swin-scoring-20261005",
        "estimated": root / ".research-cache/estimated-hijdra-20261005",
    }
    summaries = {
        "segmentation": load(sources["segmentation"] / "summary.json"),
        "strict": load(sources["strict"] / "score_summary.json"),
        "estimated": load(sources["estimated"] / "summary.json"),
    }
    provenance, failures = {}, {}
    for name, directory in sources.items():
        records_path = directory / "records.json"
        records = load(records_path)
        summary = summaries[name]
        expected = summary["records_sha256"]
        if sha(records_path) != expected or len(records) != 100:
            raise ValueError(f"{name}: retained records failed hash/denominator check")
        case_ids = [record["case_id"] for record in records]
        if set(case_ids) != {f"sah_rhuh_{n:03d}" for n in range(1, 101)} or len(set(case_ids)) != 100:
            raise ValueError(f"{name}: case inventory changed")
        completed = sum(record["status"] == "completed" for record in records)
        if completed != summary["completed"] or 100 - completed != summary["failed"]:
            raise ValueError(f"{name}: result denominator mismatch")
        failures[name] = sorted(record["case_id"] for record in records if record["status"] != "completed")
        provenance[name] = {
            "records_sha256": expected,
            "summary_sha256": sha(directory / ("score_summary.json" if name == "strict" else "summary.json")),
            "record_count": len(records), "canonical_location": str(directory.relative_to(root)),
        }
    if failures["strict"] != failures["estimated"]:
        raise ValueError("hybrid replay changed upstream failures")
    return {
        "release": "v0.1.1", "status": "verified", "historical": False,
        "operation": "current integrity and arithmetic audit of historical results, not new inference",
        "independent_validation": False, "clinical_validation": False,
        "attempted": 100, "completed": 100, "failed": 0,
        "cohort_case_count": 100, "original_runs_historical": True,
        "summaries": {key: redact_public(value) for key, value in summaries.items()},
        "upstream_registration_failures": failures["strict"], "provenance": provenance,
        "claim_boundaries": [
            "Blood-mask overlap is segmentation replication with unknown training overlap.",
            "Estimated score availability is not expert Hijdra agreement.",
            "Current audit does not verify remote pixels anew or measure CT-only throughput.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"status": result["status"], "retained_cases_per_run": 100}))
