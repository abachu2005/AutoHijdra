"""Create an auditable evidence bundle from AutoHijdra benchmark records."""

from __future__ import annotations

import csv
import hashlib
import json
import platform
import statistics
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from autohijdra.domain import Region


CASE_FIELDS = (
    "patient_id",
    "case_id",
    "run_id",
    "cohort",
    "input_route",
    "status",
    "failure_code",
    "runtime_seconds",
    "peak_memory_mb",
    "cache_state",
    "software_version",
    "model_id",
    "model_sha256",
    "source_sha256",
    "anatomy_version",
    "ruleset_version",
    "input_sha256",
    "reference_sha256",
    "dice",
    "precision",
    "recall",
    "signed_volume_error_ml",
    "absolute_volume_error_ml",
)
REGION_FIELDS = (
    "patient_id",
    "case_id",
    "run_id",
    "region_id",
    "region_group",
    "status",
    "blood_volume_ml",
    "compartment_volume_ml",
    "territory_fraction",
    "proposed_grade",
    "reviewed_grade",
    "qc_reason",
)
FAILURE_FIELDS = ("patient_id", "case_id", "run_id", "status", "failure_code")
SENSITIVITY_FIELDS = (
    "patient_id",
    "case_id",
    "run_id",
    "region_id",
    "region_group",
    "model_blood_volume_ml",
    "reference_blood_volume_ml",
    "blood_volume_difference_ml",
    "model_proposed_grade",
    "reference_proposed_grade",
    "proposal_difference",
    "proposal_changed",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_value(value: Any) -> Any:
    """Neutralize spreadsheet formulas while retaining the original text."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
        return "'" + value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return json.dumps(value, sort_keys=True, default=str)


def _write_csv(path: Path, rows: Sequence[Mapping[str, Any]], fields: Sequence[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(fields), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: _safe_value(row.get(field)) for field in fields})


def _quantiles(values: Sequence[float]) -> dict[str, float | None]:
    if not values:
        return {"median": None, "q1": None, "q3": None}
    ordered = sorted(values)
    if len(ordered) == 1:
        return {"median": ordered[0], "q1": ordered[0], "q3": ordered[0]}
    quartiles = statistics.quantiles(ordered, n=4, method="inclusive")
    return {"median": statistics.median(ordered), "q1": quartiles[0], "q3": quartiles[2]}


def _required_run_value(
    records: Sequence[Mapping[str, Any]], field: str
) -> str:
    values = {str(record[field]) for record in records if record.get(field)}
    if len(values) != 1:
        raise ValueError(f"records must contain exactly one nonempty {field}: {values}")
    return values.pop()


def _validate_records(records: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    allowed_statuses = {"completed", "failed", "abstained"}
    required = (
        "run_id", "input_route", "source_sha256", "software_version",
        "model_id", "model_sha256", "anatomy_version", "ruleset_version",
        "run_spec_sha256",
    )
    frozen = {field: _required_run_value(records, field) for field in required}
    expected_regions = {region.value for region in Region}
    for record in records:
        status = record.get("status")
        if status not in allowed_statuses:
            raise ValueError(f"unknown or missing terminal status: {status!r}")
        if frozen["input_route"] == "ct_only" and not record.get("reference_sha256"):
            raise ValueError("CT-only evaluation records require reference provenance")
        regions = record.get("regions", [])
        identifiers = {
            str(region.get("region_id"))
            for region in regions if isinstance(region, Mapping)
        }
        if status == "completed" and identifiers != expected_regions:
            raise ValueError(
                f"{record.get('case_id')}: completed record must contain exactly "
                "the canonical 14 regions"
            )
    return frozen


def summarize_records(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    attempted = len(records)
    completed = sum(record.get("status") == "completed" for record in records)
    failed = sum(record.get("status") == "failed" for record in records)
    abstained = sum(record.get("status") == "abstained" for record in records)
    runtimes = [
        float(record["runtime_seconds"])
        for record in records
        if isinstance(record.get("runtime_seconds"), (int, float))
        and not isinstance(record.get("runtime_seconds"), bool)
        and float(record["runtime_seconds"]) >= 0
    ]
    regional_rows = [
        region
        for record in records
        for region in record.get("regions", [])
        if isinstance(region, Mapping)
    ]
    proposed = sum(
        type(region.get("proposed_grade")) is int
        and 0 <= int(region["proposed_grade"]) <= 3
        for region in regional_rows
    )
    segmentation = [
        record["segmentation_metrics"]
        for record in records
        if isinstance(record.get("segmentation_metrics"), Mapping)
    ]
    sensitivity = [
        row
        for record in records
        for row in record.get("regional_sensitivity", [])
        if isinstance(row, Mapping)
    ]
    volume_differences = [
        float(row["blood_volume_difference_ml"])
        for row in sensitivity
        if isinstance(row.get("blood_volume_difference_ml"), (int, float))
    ]
    comparable_proposals = [
        bool(row["proposal_changed"])
        for row in sensitivity
        if isinstance(row.get("proposal_changed"), bool)
    ]
    metric_summary = {
        name: {
            "observed": len(values),
            **_quantiles(values),
        }
        for name in (
            "dice", "precision", "recall",
            "signed_volume_error_ml", "absolute_volume_error_ml",
        )
        if (values := [
            float(metric[name]) for metric in segmentation
            if isinstance(metric.get(name), (int, float))
        ])
    }
    return {
        "cases": {
            "attempted": attempted,
            "completed": completed,
            "failed": failed,
            "abstained": abstained,
            "other": attempted - completed - failed - abstained,
            "completion_fraction": completed / attempted if attempted else None,
        },
        "regions": {
            "attempted": len(regional_rows),
            "with_proposal": proposed,
            "proposal_coverage": proposed / len(regional_rows) if regional_rows else None,
        },
        "runtime_seconds": {"observed": len(runtimes), **_quantiles(runtimes)},
        "segmentation": metric_summary,
        "downstream_sensitivity": {
            "regions_observed": len(sensitivity),
            "blood_volume_difference_ml": _quantiles(volume_differences),
            "proposal_comparisons": len(comparable_proposals),
            "proposal_changes": sum(comparable_proposals),
            "proposal_change_fraction": (
                sum(comparable_proposals) / len(comparable_proposals)
                if comparable_proposals else None
            ),
        },
    }


def _read_records(paths: Iterable[Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        candidates = payload if isinstance(payload, list) else payload.get("records", [payload])
        if not isinstance(candidates, list):
            raise ValueError(f"{path}: expected a record, record list, or records list")
        for record in candidates:
            if not isinstance(record, dict):
                raise ValueError(f"{path}: every benchmark record must be an object")
            if not record.get("case_id") or not record.get("run_id"):
                raise ValueError(f"{path}: every record needs case_id and run_id")
            key = (str(record["case_id"]), str(record["run_id"]))
            if key in seen:
                raise ValueError(f"{path}: duplicate case/run record: {key}")
            seen.add(key)
            regions = record.get("regions", [])
            if not isinstance(regions, list):
                raise ValueError(f"{path}: regions must be a list")
            identifiers = [
                str(region.get("region_id"))
                for region in regions if isinstance(region, Mapping)
            ]
            if len(identifiers) != len(set(identifiers)):
                raise ValueError(f"{path}: duplicate regional rows for {key}")
            records.append(record)
    return records


def build_evidence_bundle(
    sources: Sequence[Path],
    output: Path,
    *,
    benchmark_id: str,
    command: str | None = None,
) -> dict[str, Any]:
    if output.exists() and any(output.iterdir()):
        raise FileExistsError("evidence output must be absent or empty")
    output.mkdir(parents=True, exist_ok=True)
    records = _read_records(sources)
    if not records:
        raise ValueError("evidence bundle requires at least one benchmark record")
    frozen = _validate_records(records)
    frozen_run_id = frozen["run_id"]
    if benchmark_id != frozen_run_id:
        raise ValueError(
            f"benchmark ID {benchmark_id!r} does not match records {frozen_run_id!r}"
        )
    cases = []
    for record in records:
        metrics = (
            record.get("segmentation_metrics")
            if isinstance(record.get("segmentation_metrics"), Mapping)
            else {}
        )
        cases.append({
            field: (
                metrics.get(field)
                if field in {
                    "dice", "precision", "recall", "signed_volume_error_ml",
                    "absolute_volume_error_ml",
                }
                else record.get(field)
            )
            for field in CASE_FIELDS
        })
    regions = [
        {
            **{key: record.get(key) for key in ("patient_id", "case_id", "run_id")},
            **{field: region.get(field) for field in REGION_FIELDS if field not in {"patient_id", "case_id", "run_id"}},
        }
        for record in records
        for region in (
            record.get("regions", [])
            if record.get("regions")
            else [
                {
                    "region_id": f"missing_{index:02d}",
                    "status": "case_failed",
                    "qc_reason": record.get("failure_code"),
                }
                for index in range(1, 15)
            ]
        )
    ]
    failures = [
        {field: record.get(field) for field in FAILURE_FIELDS}
        for record in records
        if record.get("status") != "completed"
    ]
    sensitivity = [
        {
            **{key: record.get(key) for key in ("patient_id", "case_id", "run_id")},
            **{
                field: row.get(field)
                for field in SENSITIVITY_FIELDS
                if field not in {"patient_id", "case_id", "run_id"}
            },
        }
        for record in records
        for row in record.get("regional_sensitivity", [])
        if isinstance(row, Mapping)
    ]
    _write_csv(output / "cases.csv", cases, CASE_FIELDS)
    _write_csv(output / "regions.csv", regions, REGION_FIELDS)
    _write_csv(output / "failures.csv", failures, FAILURE_FIELDS)
    _write_csv(
        output / "regional_sensitivity.csv", sensitivity, SENSITIVITY_FIELDS
    )
    summary = summarize_records(records)
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    claim_rows = [
        {
            "claim_id": "cases_attempted",
            "value": summary["cases"]["attempted"],
            "numerator": summary["cases"]["attempted"],
            "denominator": summary["cases"]["attempted"],
            "source": "summary.json:cases.attempted",
        },
        {
            "claim_id": "cases_completed",
            "value": summary["cases"]["completed"],
            "numerator": summary["cases"]["completed"],
            "denominator": summary["cases"]["attempted"],
            "source": "summary.json:cases.completed",
        },
        {
            "claim_id": "proposal_coverage",
            "value": summary["regions"]["proposal_coverage"],
            "numerator": summary["regions"]["with_proposal"],
            "denominator": summary["regions"]["attempted"],
            "source": "summary.json:regions.proposal_coverage",
        },
        {
            "claim_id": "segmentation_dice",
            "value": summary["segmentation"].get("dice", {}).get("median"),
            "numerator": summary["segmentation"].get("dice", {}).get("observed"),
            "denominator": summary["cases"]["attempted"],
            "source": "summary.json:segmentation.dice",
        },
        {
            "claim_id": "proposal_change_fraction",
            "value": summary["downstream_sensitivity"]["proposal_change_fraction"],
            "numerator": summary["downstream_sensitivity"]["proposal_changes"],
            "denominator": summary["downstream_sensitivity"]["proposal_comparisons"],
            "source": "summary.json:downstream_sensitivity.proposal_change_fraction",
        },
    ]
    _write_csv(
        output / "claim_evidence.csv",
        claim_rows,
        ("claim_id", "value", "numerator", "denominator", "source"),
    )
    files = (
        "cases.csv", "regions.csv", "failures.csv", "regional_sensitivity.csv",
        "summary.json", "claim_evidence.csv",
    )
    manifest = {
        "evidence_schema_version": "1.0.0",
        "benchmark_id": benchmark_id,
        "input_route": frozen["input_route"],
        "frozen_versions": frozen,
        "created_at": datetime.now(UTC).isoformat(),
        "command": command,
        "python": sys.version,
        "platform": platform.platform(),
        "sources": [{"name": path.name, "sha256": _sha256(path)} for path in sources],
        "files": {name: _sha256(output / name) for name in files},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return {"manifest": manifest, "summary": summary}
