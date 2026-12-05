"""Package the v2 corrected rerun as pixel-free public evidence.

Reads the results archive exported by the evaluation worker (JSON and CSV
only), checks it against its own frozen specifications, and writes:

    public_ct_v2_summary.json      per-cohort counts, reasons, metrics; no pooling
    public_ct_v2_transitions.json  per-case comparison with v0.1.1
    public_ct_v2_records.zip       every case record (one JSON file per cohort)
    public_ct_v2_release_record.json  case accounting for the release evidence archive

Every count is recomputed from the case records and cross-checked against the
cohort's own summary and frozen denominator. Nothing is taken on trust from a
log. The protocol is research/protocols/public_ct_v2_corrected_rerun.md.

    python -m research.tools.build_v2_evidence \\
        --results .research-cache/v2-eval-20261204/run-TAG-results.zip \\
        --before-archive research/reproducibility/public-evaluation-terminal-20261203.zip \\
        --rio-before .research-cache/estimated-hijdra-20261005/records.json \\
        --output research/reproducibility/v2

This is technical evidence about software behaviour on public scans. It is
not clinical validation and says nothing about Hijdra grading accuracy.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
from types import SimpleNamespace
from typing import Any
import zipfile

from research.tools import compare_public_evaluations as compare

PROTOCOL = Path("research/protocols/public_ct_v2_corrected_rerun.md")
DECLARATIONS = Path("research/protocols/public_ct_v2")
COHORT_DIRECTORIES = {"bhsd": "bhsd-evaluation", "seg-cq500": "seg-cq500-evaluation"}
EXPECTED = {"bhsd": 109, "seg-cq500": 51, "rio-hortega": 100}
METRICS = ("dice", "precision", "recall", "volume_error_ml", "absolute_volume_error_ml",
           "relative_volume_error")
DEMONSTRATION_FLAG = "model_demonstration_scan"
CLAIM_BOUNDARIES = [
    "Post-correction evidence on cohorts that were used to find the defects; not an untouched test.",
    "Not clinical validation. No expert regional Hijdra grades exist for these cohorts, so "
    "regional grades are reported as available or unavailable, never as correct.",
    "Cohorts and targets are never pooled.",
    "Seg-CQ500 overlap is on an incomplete task: the model has no epidural class.",
    "Rio Hortega results replay stored blood predictions; no new segmentation was run there.",
    "A complete estimated total is not evidence of Hijdra grading accuracy, reader agreement, "
    "time savings or outcome prediction.",
]


WORKER_MOUNT = "/mnt/autohijdra/"
#: Text that must not appear in public evidence: home directories, temporary
#: directories, Windows paths, cloud account names and signed-URL tokens.
FORBIDDEN_TEXT = re.compile(
    r"/Users/|/home/|/root/|/private/|/tmp/|/var/|/mnt/|/media/|(?-i:/Volumes/)|\b[A-Za-z]:\\|blob\.core\.windows\.net"
    r"|SharedAccessSignature|[?&]sig=|AccountKey=", re.IGNORECASE)


def require_public_text(value: Any) -> None:
    """Refuse a structure that holds any machine-specific text."""
    if isinstance(value, dict):
        for key, item in value.items():
            require_public_text(str(key))
            require_public_text(item)
    elif isinstance(value, list):
        for item in value:
            require_public_text(item)
    elif isinstance(value, str) and FORBIDDEN_TEXT.search(value):
        raise ValueError(f"machine-specific text would be published: {value[:80]!r}")
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite number would be published")


def public_view(value: Any, run_directory: str) -> Any:
    """The same data with the worker's two directory prefixes shortened.

    Case identifiers of the public datasets, reasons and measurements are
    kept as they are. ``<run>/`` stands for the run directory and
    ``<worker>/`` for the worker's data mount; nothing else is rewritten.
    The result is refused if any other machine-specific text remains.
    """
    prefix = run_directory.rstrip("/") + "/"

    def text(item: str) -> str:
        item = item.replace(prefix, "<run>/").replace(WORKER_MOUNT, "<worker>/")
        if FORBIDDEN_TEXT.search(item):
            raise ValueError(f"machine-specific text would be published: {item[:80]!r}")
        return item

    if isinstance(value, dict):
        return {text(str(key)): public_view(item, run_directory) for key, item in value.items()}
    if isinstance(value, list):
        return [public_view(item, run_directory) for item in value]
    if isinstance(value, str):
        return text(value)
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite number in results")
    return value


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def distribution(values: list[float]) -> dict[str, Any]:
    values = [float(value) for value in values if value is not None]
    if not values:
        return {"count": 0, "mean": None, "median": None, "minimum": None, "maximum": None}
    return {"count": len(values), "mean": statistics.fmean(values),
            "median": statistics.median(values), "minimum": min(values), "maximum": max(values)}


def metric_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    scored = [r["segmentation_metrics"]["union"] for r in records
              if (r.get("segmentation_metrics") or {}).get("status")
              in {"available", "available_transfer_overlap"}]
    return {"cases_scored": len(scored),
            "metrics": {name: distribution([row.get(name) for row in scored]) for name in METRICS}}


def region_table(rows: list[dict[str, dict[str, Any]]]) -> dict[str, Any]:
    """Per region: how many cases have a grade, and why the others do not."""
    table: dict[str, Any] = {}
    for regions in rows:
        for name, row in regions.items():
            entry = table.setdefault(name, {"available": 0, "unavailable": 0,
                                            "methods": Counter(), "unavailable_reasons": Counter()})
            if row.get("grade") is not None:
                entry["available"] += 1
                entry["methods"][row.get("method") or "unstated"] += 1
            else:
                entry["unavailable"] += 1
                entry["unavailable_reasons"][
                    compare.reason_class(row.get("reason")) or "unstated"] += 1
    return {name: {"available": entry["available"], "unavailable": entry["unavailable"],
                   "methods": dict(entry["methods"].most_common()),
                   "unavailable_reasons": dict(entry["unavailable_reasons"].most_common())}
            for name, entry in sorted(table.items())}


def geometry_summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    kinds, modes, policies, bases = Counter(), Counter(), Counter(), Counter()
    for record in records:
        geometry = record.get("geometry") or {}
        kinds[(geometry.get("grid") or {}).get("grid_kind") or "not_established"] += 1
        normalization = geometry.get("geometry_normalization") or {}
        modes[normalization.get("mode") or "not_run"] += 1
        policies[f"{geometry.get('header_policy')} (declared for the "
                 f"{geometry.get('header_policy_declared_for', 'run')})"] += 1
        bases[(geometry.get("reference_grid") or {}).get("basis") or "not_matched"] += 1
    return {"grid_kind": dict(kinds.most_common()),
            "working_grid_mode": dict(modes.most_common()),
            "header_policy": dict(policies.most_common()),
            "reference_grid_match_basis": dict(bases.most_common())}


def failure_reasons(states: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Reasons of failed cases and, separately, of cases without a full result."""
    failed, incomplete = Counter(), Counter()
    for state in states.values():
        if state["status"] != "completed":
            failed[compare.reason_class(state["reason"]) or "unstated"] += 1
        elif state["reason"]:
            incomplete[compare.reason_class(state["reason"])] += 1
    return {"failed_cases": dict(failed.most_common()),
            "completed_cases_without_a_full_result": dict(incomplete.most_common())}


def evaluation_cohort(name: str, read, members: set[str]) -> tuple[dict[str, Any], list, dict]:
    directory = COHORT_DIRECTORIES[name]
    for required in ("records.json", "summary.json", "run_spec.json"):
        if f"{directory}/{required}" not in members:
            raise ValueError(f"{name}: {required} is missing; the cohort is not terminal")
    record_bytes = read(f"{directory}/records.json")
    summary, spec = (json.loads(read(f"{directory}/{item}")) for item in
                     ("summary.json", "run_spec.json"))
    records = json.loads(record_bytes)
    if summary["records_sha256"] != digest(record_bytes):
        raise ValueError(f"{name}: records do not match the summary checksum")
    if not (len(records) == summary["denominator"] == spec["denominator"] == EXPECTED[name]):
        raise ValueError(f"{name}: denominator is not the frozen {EXPECTED[name]}")
    if any(record["run_spec_sha256"] != summary["run_spec_sha256"] for record in records):
        raise ValueError(f"{name}: a record belongs to a different frozen specification")
    if spec["clinical_validation"] or spec["reference_masks_used_for_tuning"]:
        raise ValueError(f"{name}: specification claims more than a technical evaluation")
    flags = {case["case_id"]: case.get("flags", []) for case in spec["manifest"]["cases"]}
    states = {record["case_id"]: compare.evaluation_state(record) for record in records}
    completed = [record for record in records if record["status"] == "completed"]
    if (len(completed) != summary["completed"]
            or len(records) - len(completed) != summary["failed"]):
        raise ValueError(f"{name}: outcome counts disagree with the cohort summary")
    result: dict[str, Any] = {
        "denominator": len(records), "completed": len(completed),
        "failed": len(records) - len(completed),
        "route": spec["config"]["route"], "benchmark_id": spec["config"]["benchmark_id"],
        "reasons": failure_reasons(states),
        "segmentation": {
            "prediction_target": spec["config"]["prediction"]["semantics"]["target"],
            "all_scored_cases": metric_summary(records),
        },
        "class_confusion": (summary.get("class_confusion_by_dataset") or {}).get(
            records[0]["dataset_id"]),
        "geometry": geometry_summary(records),
        "input_check_refusals": sum(
            any(not check["passed"] for check in record.get("input_qc") or [])
            for record in records),
        "declared_case_header_policies": spec["geometry"].get("case_header_policies", {}),
        "flags": {flag: sorted(case for case, values in flags.items() if flag in values)
                  for flag in sorted({flag for values in flags.values() for flag in values})},
        "runtime_seconds_completed": distribution([r["runtime_seconds"] for r in completed]),
        "provenance": {"run_spec_sha256": summary["run_spec_sha256"],
                       "records_sha256": summary["records_sha256"],
                       "manifest_sha256": spec["manifest_sha256"],
                       "source_sha256": spec["source_sha256"],
                       "model_sha256": spec["model_sha256"],
                       "package_versions": spec["package_versions"]},
    }
    flagged = {case for case, values in flags.items() if DEMONSTRATION_FLAG in values}
    if flagged:
        result["segmentation"]["without_model_demonstration_scans"] = {
            "excluded_cases": sorted(flagged),
            **metric_summary([r for r in records if r["case_id"] not in flagged])}
    if spec["config"].get("downstream", {}).get("enabled"):
        downstream = [record["downstream"] for record in completed]
        done = [block for block in downstream if block.get("status") == "completed"]
        estimates = [block["estimates"] for block in done if block.get("estimates")]
        result["downstream"] = {
            "localization_completed": len(done),
            "localization_not_completed": len(completed) - len(done),
            "strict_complete": sum(block["strict"]["complete"] for block in done),
            "strict_available_region_grades": sum(
                block["strict"]["available_region_count"] for block in done),
            "estimate_complete": sum(bool(item["complete"]) for item in estimates),
            "estimate_partial": sum(not item["complete"] for item in estimates),
            "estimate_available_region_grades": sum(
                item["available_region_count"] for item in estimates),
            "estimator_versions": sorted({item["result"]["version"] for item in estimates}),
            "regions": region_table([item["result"]["regions"] for item in estimates]),
            "registration": registration_summary(
                [block.get("registration") for block in downstream]),
        }
        if result["downstream"]["estimate_complete"] != summary["estimated_complete"]:
            raise ValueError(f"{name}: estimate counts disagree with the cohort summary")
    else:
        result["downstream"] = {"status": "not_requested"}
    return result, records, states


CISTERN_OVERWRITE_SHARE = 0.5


def registration_summary(blocks: list[dict[str, Any] | None]) -> dict[str, Any]:
    """Measured registration outcome over the cases where localization was run.

    ``blocks`` holds one registration record per case, or ``None`` when the
    case has none (for example a failure before registration).
    """
    records = [block for block in blocks if block and block.get("transform")]
    accepted = [block for block in records if (block.get("plausibility") or {}).get("passed")]
    rejected = [block for block in records if not (block.get("plausibility") or {}).get("passed")]

    def spread(values: list[float]) -> dict[str, Any] | None:
        return distribution(values) if values else None

    def measures(group: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "smallest_scale": spread([b["transform"]["scale_singular_values"][0] for b in group]),
            "largest_scale": spread([b["transform"]["scale_singular_values"][-1] for b in group]),
            "rotation_degrees": spread([b["transform"]["rotation_degrees"] for b in group]),
            "template_to_intracranial_mask_dice": spread([b["overlap"]["dice"] for b in group]),
        }

    cisterns: dict[str, list[float]] = {}
    refined = 0
    for block in accepted:
        territory = (block.get("ventricle_refinement") or {}).get("cistern_territory")
        if territory is None:
            continue
        refined += 1
        for name, row in territory.items():
            cisterns.setdefault(name, []).append(
                row["reassigned_to_ventricle_voxels"] / row["registered_voxels"])
    return {
        "cases_with_a_registration_record": len(records),
        "cases_without_a_registration_record": len(blocks) - len(records),
        "accepted": len(accepted), "rejected": len(rejected),
        "accepted_measurements": measures(accepted),
        "rejected_measurements": measures(rejected),
        "rejection_reasons": dict(Counter(
            compare.reason_class("; ".join(block["plausibility"].get("reasons") or []))
            for block in rejected)),
        "threads": sorted({block.get("threads") for block in records
                           if block.get("threads") is not None}),
        "ventricle_refinement": {
            "cases_refined_from_the_segmentation": refined,
            "share_of_cistern_territory_reassigned_to_ventricles": {
                name: {
                    **distribution(shares),
                    f"cases_above_{CISTERN_OVERWRITE_SHARE:g}": sum(
                        share > CISTERN_OVERWRITE_SHARE for share in shares),
                    "cases_entirely_reassigned": sum(share >= 1.0 for share in shares),
                }
                for name, shares in sorted(cisterns.items())
            },
        },
    }


def rio_cohort(read, members: set[str]) -> tuple[dict[str, Any], dict[str, list], dict]:
    for required in ("rio-downstream/records.json", "rio-downstream/summary.json",
                     "rio-estimates/records.json", "rio-estimates/summary.json"):
        if required not in members:
            raise ValueError(f"rio-hortega: {required} is missing; the cohort is not terminal")
    loaded = {}
    for stage in ("rio-downstream", "rio-estimates"):
        record_bytes = read(f"{stage}/records.json")
        summary = json.loads(read(f"{stage}/summary.json"))
        records = json.loads(record_bytes)
        if summary["records_sha256"] != digest(record_bytes):
            raise ValueError(f"{stage}: records do not match the summary checksum")
        if not len(records) == summary["denominator"] == EXPECTED["rio-hortega"]:
            raise ValueError(f"{stage}: denominator is not the frozen 100")
        loaded[stage] = (records, summary)
    downstream, downstream_summary = loaded["rio-downstream"]
    estimated, estimated_summary = loaded["rio-estimates"]
    if [r["case_id"] for r in downstream] != [r["case_id"] for r in estimated]:
        raise ValueError("rio-hortega: the two stages cover different cases")
    states = {record["case_id"]: compare.rio_state(record) for record in estimated}
    completed = [record for record in estimated if record["status"] == "completed"]
    if len(completed) != estimated_summary["completed"]:
        raise ValueError("rio-hortega: outcome counts disagree with the summary")
    complete = sum(bool(state["estimate_complete"]) for state in states.values())
    if complete != estimated_summary["complete_estimated_sums"]:
        raise ValueError("rio-hortega: complete totals disagree with the summary")
    result = {
        "denominator": len(estimated), "completed": len(completed),
        "failed": len(estimated) - len(completed),
        "route": "imported_model_output_replay",
        "reasons": failure_reasons(states),
        "downstream": {
            "localization_completed": sum(r["status"] == "completed" for r in downstream),
            "localization_not_completed": sum(r["status"] != "completed" for r in downstream),
            "strict_complete": downstream_summary["prediction_exact14_available_cases"],
            "estimate_complete": complete,
            "estimate_partial": len(completed) - complete,
            "estimate_available_region_grades":
                estimated_summary["available_estimated_regional_grades"],
            "estimator_versions": estimated_summary["estimator_versions"],
            "regions": region_table([r["estimates"]["regions"] for r in completed]),
            "registration": registration_summary([
                ((record.get("localization") or {}).get("metadata") or {}).get("registration")
                for record in downstream]),
        },
        "provenance": {
            "downstream_run_spec_sha256": downstream_summary["run_spec_sha256"],
            "downstream_records_sha256": downstream_summary["records_sha256"],
            "estimates_records_sha256": estimated_summary["records_sha256"],
        },
    }
    return result, {"downstream": downstream, "estimates": estimated}, states


def build(args: argparse.Namespace) -> dict[str, Any]:
    archive_bytes = Path(args.results).read_bytes()
    archive = zipfile.ZipFile(args.results)
    members = set(archive.namelist())
    forbidden = [name for name in members
                 if not name.endswith((".json", ".csv", ".log.tail.txt"))]
    if forbidden:
        raise ValueError(f"results archive holds files that are not JSON or CSV: {forbidden[:3]}")
    preparation = json.loads(archive.read("preparation.json"))
    if preparation.get("smoke"):
        raise ValueError("a smoke run is not evidence")
    root = Path(args.repository)
    protocol_sha256 = digest((root / PROTOCOL).read_bytes())
    if preparation["protocol_sha256"] != protocol_sha256 and not args.allow_protocol_change:
        raise ValueError(
            "the protocol file differs from the one frozen with the run; record the change "
            "under Deviations and pass --allow-protocol-change")
    cohorts: dict[str, Any] = {}
    records: dict[str, Any] = {}
    after_states: dict[str, dict[str, dict[str, Any]]] = {}
    for name in COHORT_DIRECTORIES:
        cohorts[name], records[name], after_states[name] = evaluation_cohort(
            name, archive.read, members)
    cohorts["rio-hortega"], records["rio-hortega"], after_states["rio-hortega"] = rio_cohort(
        archive.read, members)

    transitions = compare.build(SimpleNamespace(
        before_archive=Path(args.before_archive), before_results=None,
        after_archive=Path(args.results), after_results=None,
        rio_before=Path(args.rio_before), rio_after=None,
        before_label="v0.1.1", after_label="v2", skip=None,
        dice_tolerance=compare.DEFAULT_DICE_TOLERANCE,
        accepted_regressions=root / DECLARATIONS / "accepted_regressions.json",
        rio_after_bytes=archive.read("rio-estimates/records.json")))
    for name, cohort in cohorts.items():
        table = transitions["cohorts"][name]
        cohort["compared_with_v0_1_1"] = {
            key: table[key] for key in ("before", "after", "transitions", "regression_counts",
                                        "unaccepted_regressions")}
        cohort["compared_with_v0_1_1"]["improved_cases"] = len(table["improved_cases"])
        cohort["compared_with_v0_1_1"]["regressed_cases"] = table["regressed_cases"]
    summary = {
        "schema_version": "public-ct-v2-evidence-v1",
        "experiment": "v2 corrected rerun of the v0.1.1 public cohorts",
        "protocol": str(PROTOCOL), "protocol_sha256": protocol_sha256,
        "protocol_sha256_frozen_with_run": preparation["protocol_sha256"],
        "source_archive_sha256": preparation.get("source_archive_sha256"),
        "results_archive_sha256": digest(archive_bytes),
        "accounted_cases": sum(cohort["denominator"] for cohort in cohorts.values()),
        "cohorts_not_pooled": True, "clinical_validation": False,
        "independent_validation": False,
        "unaccepted_regressions": transitions["unaccepted_regressions"],
        "cohorts": cohorts, "claim_boundaries": CLAIM_BOUNDARIES,
    }
    run_directory = preparation["run_directory"]
    return {"summary": public_view(summary, run_directory),
            "transitions": public_view(transitions, run_directory),
            "records": public_view(records, run_directory)}


RELEASE_RECORD = "public_ct_v2_release_record.json"


def release_record(summary: dict[str, Any], evidence_sha256: dict[str, str]) -> dict[str, Any]:
    """Case accounting of the rerun for the release evidence archive.

    The counts say how many cases reached a terminal state, per cohort and in
    total. They are accounting, not accuracy: a completed case is one the
    workflow processed, whatever its overlap with the reference. The total is
    a sum of case counts only; no metric is pooled across cohorts.
    """
    from research.tools.build_technical_evidence import RELEASE

    if summary["unaccepted_regressions"]:
        raise ValueError("a release record needs a rerun without unaccepted regressions")
    cohorts = {name: {key: cohort[key] for key in ("denominator", "completed", "failed")}
               for name, cohort in sorted(summary["cohorts"].items())}
    if any(cohort["completed"] + cohort["failed"] != cohort["denominator"]
           for cohort in cohorts.values()):
        raise ValueError("every case must be completed or failed")
    attempted = sum(cohort["denominator"] for cohort in cohorts.values())
    if attempted != summary["accounted_cases"]:
        raise ValueError("cohort denominators disagree with the accounted cases")
    return {
        "schema_version": "1.0", "release": RELEASE, "status": "completed", "historical": False,
        "operation": "v2 corrected rerun of the public cohorts on fixed denominators",
        "attempted": attempted, "denominator": attempted,
        "completed": sum(cohort["completed"] for cohort in cohorts.values()),
        "failed": sum(cohort["failed"] for cohort in cohorts.values()), "abstained": 0,
        "counts_are_case_accounting_not_accuracy": True,
        "cohort_summaries_not_pooled": True, "cohorts": cohorts,
        "unaccepted_regressions": 0,
        "independent_validation": False, "clinical_validation": False,
        "development_cohorts_not_an_untouched_test": True,
        "protocol_sha256_frozen_with_run": summary["protocol_sha256_frozen_with_run"],
        "source_archive_sha256": summary["source_archive_sha256"],
        "results_archive_sha256": summary["results_archive_sha256"],
        "evidence_sha256": dict(sorted(evidence_sha256.items())),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, required=True,
                        help="results zip exported by the evaluation worker")
    parser.add_argument("--before-archive", type=Path, required=True,
                        help="v0.1.1 terminal results archive")
    parser.add_argument("--rio-before", type=Path, required=True,
                        help="records.json of the v0.1.1 Rio estimated replay")
    parser.add_argument("--repository", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--allow-protocol-change", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(args)
    args.output.mkdir(parents=True, exist_ok=True)
    for key, name in (("summary", "public_ct_v2_summary.json"),
                      ("transitions", "public_ct_v2_transitions.json")):
        (args.output / name).write_text(json.dumps(result[key], indent=2, allow_nan=False) + "\n")
    # Fixed timestamps and order: the same results always give the same bytes.
    with zipfile.ZipFile(args.output / "public_ct_v2_records.zip", "w",
                         zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for cohort, records in sorted(result["records"].items()):
            entry = zipfile.ZipInfo(f"{cohort}-records.json", date_time=(2026, 12, 4, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(entry, json.dumps(records, sort_keys=True, allow_nan=False))
    summary = result["summary"]
    # A rerun with unaccepted regressions is reported but is not release evidence.
    (args.output / RELEASE_RECORD).unlink(missing_ok=True)
    if not summary["unaccepted_regressions"]:
        (args.output / RELEASE_RECORD).write_text(json.dumps(release_record(summary, {
            name: digest((args.output / name).read_bytes())
            for name in ("public_ct_v2_summary.json", "public_ct_v2_transitions.json",
                         "public_ct_v2_records.zip")}), indent=2, allow_nan=False) + "\n")
    print(json.dumps({
        name: {key: cohort[key] for key in ("denominator", "completed", "failed")}
        | {"estimate_complete": cohort["downstream"].get("estimate_complete")}
        for name, cohort in summary["cohorts"].items()}
        | {"unaccepted_regressions": summary["unaccepted_regressions"]}, indent=2))
    if summary["unaccepted_regressions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    from research.tools.public_evaluation_config import cli

    cli(main)
