"""Summarize the existing pixel-free registration-only timing sample.

This does not run registration or measure reviewer time. It checks terminal
accounting before calculating descriptive, cohort-separated timings.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import statistics


def summarize(root: Path) -> dict:
    cohorts = {}
    for cohort in ("bhsd", "cq500", "rio"):
        modes = {}
        for mode in ("new", "old"):
            name = f"{cohort}-{mode}-timing-dev3q.json"
            result_path = root / "results" / name
            status_path = root / "status" / name
            raw = result_path.read_bytes()
            result = json.loads(raw)
            status = json.loads(status_path.read_bytes())
            rows = result["cases"]
            if (status["status"] != "completed" or result["partial"]
                    or result["denominator"] != 8 or len(rows) != 8):
                raise ValueError(f"{name}: timing sample is not terminal")
            counts = dict(Counter(row["status"] for row in rows))
            timings = [float(row["seconds_total"]) for row in rows
                       if row.get("seconds_total") is not None]
            modes[mode] = {
                "denominator": len(rows),
                "case_status_counts": counts,
                "terminal_status": status["status"],
                "sample_source_sha256": hashlib.sha256(raw).hexdigest(),
                "status_source_sha256": hashlib.sha256(status_path.read_bytes()).hexdigest(),
                "localization_sha256": result["localization_sha256"],
                "selection": "first eight cases in the development manifest",
                "itk_environment_threads": result["itk_global_default_threads_env"],
                "registration_threads": result["settings"]["REGISTRATION_THREADS"],
                "cpu_count": result["cpu_count"],
                "simpleitk": result["simpleitk"],
                "numpy": result["numpy"],
                "seconds_total_observed": {
                    "n": len(timings),
                    "median": statistics.median(timings) if timings else None,
                    "min": min(timings) if timings else None,
                    "max": max(timings) if timings else None,
                    "sum": sum(timings),
                },
                "worker_elapsed_seconds": status["runtime_seconds"],
            }
        cohorts[cohort] = modes
    return {
        "schema_version": 1,
        "study_role": "historical registration development timing sample",
        "status": "verified",
        "clinical_validation": False,
        "reader_time_savings": False,
        "cohort_metrics_not_pooled": True,
        "scope": "registration/localization only, not CT-only inference throughput",
        "concurrency": "sequential execution requested by original launcher; no independent utilization trace retained",
        "cohorts": cohorts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = summarize(args.root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("Verified six terminal eight-case samples; descriptive timings remain cohort-separated.")


if __name__ == "__main__":
    main()
