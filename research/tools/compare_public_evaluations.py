"""Per-case transition table between two runs of the same fixed cohorts.

Reads two sets of terminal results (a results archive or a run directory for
the two ``run_public_ct_evaluation`` cohorts, and the retained records of the
Río Hortega replay) and writes one pixel-free JSON document:

* for every case of every cohort: its state before and after, and the stated
  reason for any failure or unavailable result;
* counts of every transition, per cohort (cohorts are never pooled);
* every regression, listed by case.

A regression is any of the following for one case:

``completed_to_failed``
    the case completed before and fails now;
``segmentation_lost``
    a prediction was scored before and is not scored now;
``overlap_changed``
    the case was scored in both runs and its union Dice differs by more than
    ``--dice-tolerance`` (same model and settings, so it should not move);
``downstream_lost``
    downstream localization completed before and does not now;
``estimate_lost``
    a complete estimated total was reported before and is not now.

The tool exits with status 1 when a regression is present, unless every one
is listed in ``--accepted-regressions`` (a JSON object mapping
``"cohort:case_id"`` to a written reason). Accepted regressions stay in the
output with their reason; they are never removed from the table. The file
is written before the later run exists: an entry whose case did not regress
is listed under ``accepted_in_advance_not_regressed``, and an entry for a
case that was not compared is an error.

Example:

    python -m research.tools.compare_public_evaluations \\
        --before-archive research/reproducibility/public-evaluation-terminal-20261203.zip \\
        --after-results "$ROOT/artifacts/public-ct-v2" \\
        --rio-before .research-cache/estimated-hijdra-20261005/records.json \\
        --rio-after "$ROOT/artifacts/public-ct-v2/rio-estimates/records.json" \\
        --before-label v0.1.1 --after-label v2 --output transitions.json
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Callable
import zipfile

# Result directory names, most specific first (the v0.1.1 archive holds the
# interrupted first attempt under the plain name and the terminal run under
# "-corrected"; a new run directory holds only the plain name).
COHORT_DIRECTORIES = {
    "bhsd": ("bhsd-evaluation-corrected", "bhsd-evaluation"),
    "seg-cq500": ("seg-cq500-evaluation-corrected", "seg-cq500-evaluation"),
}
REGRESSIONS = ("completed_to_failed", "segmentation_lost", "overlap_changed",
               "downstream_lost", "estimate_lost")
DEFAULT_DICE_TOLERANCE = 1e-9


def _reader(archive: Path | None, results: Path | None) -> tuple[set[str], Callable[[str], bytes]]:
    if (archive is None) == (results is None):
        raise ValueError("give exactly one of an archive and a results directory")
    if archive is not None:
        bundle = zipfile.ZipFile(archive)
        return set(bundle.namelist()), bundle.read
    root = Path(results)
    members = {path.relative_to(root).as_posix() for path in root.rglob("*.json")}
    return members, lambda name: (root / name).read_bytes()


def load_cohort(archive: Path | None, results: Path | None, cohort: str) -> dict[str, Any]:
    """Records, summary and frozen specification of one cohort of one run."""
    members, read = _reader(archive, results)
    directory = next((name for name in COHORT_DIRECTORIES[cohort]
                      if f"{name}/records.json" in members), None)
    if directory is None:
        raise ValueError(f"no {cohort} results found")
    record_bytes = read(f"{directory}/records.json")
    summary = json.loads(read(f"{directory}/summary.json"))
    if summary["records_sha256"] != hashlib.sha256(record_bytes).hexdigest():
        raise ValueError(f"{cohort}: records do not match the summary checksum")
    records = json.loads(record_bytes)
    spec = json.loads(read(f"{directory}/run_spec.json"))
    if len(records) != summary["denominator"] or spec["case_ids"] != [r["case_id"] for r in records]:
        raise ValueError(f"{cohort}: records do not cover the frozen denominator")
    return {"directory": directory, "records": records, "summary": summary, "spec": spec}


def reason_class(text: str | None) -> str | None:
    """A failure reason with case-specific numbers and names removed, so equal
    causes count together. The full text stays in the per-case row."""
    if not text:
        return None
    text = re.sub(r"\[[^\]]*\]", "[...]", str(text))
    text = re.sub(r"\([^)]*\)", "(...)", text)
    text = re.sub(r"-?\d+(\.\d+)?(e-?\d+)?%?", "N", text)
    return " ".join(text.split())[:160]


def evaluation_state(record: dict[str, Any]) -> dict[str, Any]:
    """The comparable state of one ``run_public_ct_evaluation`` record."""
    metrics = record.get("segmentation_metrics") or {}
    union = metrics.get("union") or {}
    downstream = record.get("downstream") or {}
    # Estimates count only for a completed case with completed localization.
    usable = record["status"] == "completed" and downstream.get("status") == "completed"
    estimates = (downstream.get("estimates") or {}) if usable else {}
    regions = ((estimates.get("result") or {}).get("regions") or {})
    reason = None
    if record["status"] != "completed":
        reason = record.get("failure_detail")
    elif downstream.get("status") in {"failed", "invalidated", "unavailable"}:
        reason = downstream.get("failure_detail") or downstream.get("reason")
    elif downstream.get("status") == "completed" and estimates and not estimates.get("complete"):
        reasons = sorted({row.get("reason") or "unavailable" for row in regions.values()
                          if row.get("grade") is None})
        reason = "; ".join(reasons) or "estimated total unavailable"
    return {
        "status": record["status"],
        "segmentation_scored": metrics.get("status") in {"available", "available_transfer_overlap"},
        "union_dice": union.get("dice"),
        "downstream": downstream.get("status"),
        "estimate_complete": estimates.get("complete") if estimates else None,
        "available_regions": estimates.get("available_region_count") if estimates else None,
        "reason": reason,
        "flags": sorted((record.get("flags") or [])),
    }


def rio_state(record: dict[str, Any]) -> dict[str, Any]:
    """The comparable state of one Río Hortega estimated-replay record."""
    estimates = record.get("estimates") or {}
    regions = estimates.get("regions") or {}
    totals = estimates.get("totals") or {}
    available = sum(row.get("grade") is not None for row in regions.values())
    complete = record["status"] == "completed" and totals.get("total") is not None
    reason = None
    if record["status"] != "completed":
        reason = record.get("failure_detail") or record.get("upstream_failure_detail") \
            or "upstream localization failed"
    elif not complete:
        reasons = sorted({row.get("reason") or "unavailable" for row in regions.values()
                          if row.get("grade") is None})
        reason = "; ".join(reasons) or "estimated total unavailable"
    return {
        "status": record["status"], "segmentation_scored": None, "union_dice": None,
        "downstream": "completed" if record["status"] == "completed" else "failed",
        "estimate_complete": complete if record["status"] == "completed" else None,
        "available_regions": available if record["status"] == "completed" else None,
        "reason": reason, "flags": [],
    }


def regressions(before: dict[str, Any], after: dict[str, Any], tolerance: float) -> list[str]:
    found = []
    if before["status"] == "completed" and after["status"] != "completed":
        found.append("completed_to_failed")
    if before["segmentation_scored"] and not after["segmentation_scored"]:
        found.append("segmentation_lost")
    if (before["segmentation_scored"] and after["segmentation_scored"]
            and before["union_dice"] is not None and after["union_dice"] is not None
            and abs(before["union_dice"] - after["union_dice"]) > tolerance):
        found.append("overlap_changed")
    if before["downstream"] == "completed" and after["downstream"] != "completed":
        found.append("downstream_lost")
    if before["estimate_complete"] and not after["estimate_complete"]:
        found.append("estimate_lost")
    return found


def label(state: dict[str, Any]) -> str:
    """One short phrase for the transition counts."""
    if state["status"] != "completed":
        return "failed"
    if state["downstream"] in {"failed", "invalidated"}:
        return "segmentation only (downstream failed)"
    if state["estimate_complete"]:
        return "complete estimate"
    if state["estimate_complete"] is False:
        return "partial estimate"
    return "completed"


def compare(name: str, before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]],
            tolerance: float, accepted: dict[str, str]) -> dict[str, Any]:
    if list(before) != list(after):
        raise ValueError(f"{name}: the two runs do not cover the same cases in the same order")
    rows, transitions, improved = [], Counter(), []
    reasons_before, reasons_after = Counter(), Counter()
    for case_id in before:
        old, new = before[case_id], after[case_id]
        found = regressions(old, new, tolerance)
        row = {"case_id": case_id, "before": old, "after": new, "regressions": found}
        key = f"{name}:{case_id}"
        if found:
            row["accepted_reason"] = accepted.get(key)
        transitions[f"{label(old)} -> {label(new)}"] += 1
        for state, counter in ((old, reasons_before), (new, reasons_after)):
            if state["reason"]:
                counter[reason_class(state["reason"])] += 1
        if (old["status"] != "completed" and new["status"] == "completed") or (
                not old["estimate_complete"] and new["estimate_complete"]) or (
                old["downstream"] != "completed" and new["downstream"] == "completed"):
            improved.append(case_id)
        rows.append(row)
    regressed = [row for row in rows if row["regressions"]]

    def count(states: dict[str, dict[str, Any]], test: Callable[[dict[str, Any]], Any]) -> int:
        return sum(bool(test(state)) for state in states.values())

    def counts(states: dict[str, dict[str, Any]]) -> dict[str, int]:
        return {
            "completed": count(states, lambda s: s["status"] == "completed"),
            "failed": count(states, lambda s: s["status"] != "completed"),
            "segmentation_scored": count(states, lambda s: s["segmentation_scored"]),
            "downstream_completed": count(states, lambda s: s["downstream"] == "completed"),
            "estimate_complete": count(states, lambda s: s["estimate_complete"]),
            "estimate_partial": count(states, lambda s: s["estimate_complete"] is False),
        }

    return {
        "denominator": len(rows), "before": counts(before), "after": counts(after),
        "transitions": dict(sorted(transitions.items())),
        "reasons_before": dict(reasons_before.most_common()),
        "reasons_after": dict(reasons_after.most_common()),
        "improved_cases": improved,
        "regression_counts": {kind: sum(kind in row["regressions"] for row in rows)
                              for kind in REGRESSIONS},
        "regressed_cases": [
            {"case_id": row["case_id"], "regressions": row["regressions"],
             "accepted_reason": row.get("accepted_reason"),
             "before_reason": row["before"]["reason"], "after_reason": row["after"]["reason"]}
            for row in regressed],
        "unaccepted_regressions": sum(not row.get("accepted_reason") for row in regressed),
        "cases": rows,
    }


def _states(records: list[dict[str, Any]], state: Callable[[dict[str, Any]], dict[str, Any]],
            flags: dict[str, list[str]] | None = None) -> dict[str, dict[str, Any]]:
    result = {}
    for record in records:
        value = state(record)
        if flags and record["case_id"] in flags:
            value["flags"] = sorted(flags[record["case_id"]])
        result[record["case_id"]] = value
    return result


def _manifest_flags(spec: dict[str, Any]) -> dict[str, list[str]]:
    return {case["case_id"]: case["flags"] for case in spec["manifest"]["cases"]
            if case.get("flags")}


def _image_hashes(spec: dict[str, Any]) -> dict[str, str]:
    return {case["case_id"]: case["image_sha256"] for case in spec["manifest"]["cases"]}


def build(args: argparse.Namespace) -> dict[str, Any]:
    accepted = json.loads(args.accepted_regressions.read_text(encoding="utf-8")) if args.accepted_regressions else {}
    if not isinstance(accepted, dict) or any(
            not isinstance(value, str) or not value.strip() for value in accepted.values()):
        raise ValueError("--accepted-regressions must map cohort:case_id to a written reason")
    cohorts: dict[str, Any] = {}
    provenance: dict[str, Any] = {}
    for name in COHORT_DIRECTORIES:
        try:
            old = load_cohort(args.before_archive, args.before_results, name)
            new = load_cohort(args.after_archive, args.after_results, name)
        except ValueError as error:
            if "results found" in str(error) and name in (args.skip or []):
                continue
            raise
        if _image_hashes(old["spec"]) != _image_hashes(new["spec"]):
            raise ValueError(f"{name}: the two runs did not read the same CT files")
        flags = _manifest_flags(new["spec"])
        cohorts[name] = compare(
            name, _states(old["records"], evaluation_state, flags),
            _states(new["records"], evaluation_state, flags),
            args.dice_tolerance, accepted)
        cohorts[name]["same_ct_files_by_sha256"] = True
        provenance[name] = {
            side: {"directory": run["directory"],
                   "run_spec_sha256": run["summary"]["run_spec_sha256"],
                   "records_sha256": run["summary"]["records_sha256"]}
            for side, run in (("before", old), ("after", new))}
    # A caller that already holds the later records (for example from inside
    # a results archive) passes them as ``rio_after_bytes``.
    rio_after_bytes = getattr(args, "rio_after_bytes", None)
    if args.rio_before or args.rio_after or rio_after_bytes:
        if not (args.rio_before and (args.rio_after or rio_after_bytes)):
            raise ValueError("give both --rio-before and --rio-after")
        loaded = {}
        for side, path in (("before", args.rio_before), ("after", args.rio_after)):
            data = rio_after_bytes if side == "after" and rio_after_bytes else Path(path).read_bytes()
            loaded[side] = json.loads(data)
            provenance.setdefault("rio-hortega", {})[side] = {
                "records_sha256": hashlib.sha256(data).hexdigest()}
        cohorts["rio-hortega"] = compare(
            "rio-hortega", _states(loaded["before"], rio_state),
            _states(loaded["after"], rio_state), args.dice_tolerance, accepted)
    # Acceptances are written before the later run exists. One that names a
    # case outside the compared cohorts is a mistake; one whose case did not
    # regress after all is reported, so the list stays auditable.
    compared = {f"{name}:{row['case_id']}" for name, cohort in cohorts.items()
                for row in cohort["cases"]}
    unknown = sorted(set(accepted) - compared)
    if unknown:
        raise ValueError(
            f"--accepted-regressions names cases that were not compared: {unknown[:5]}")
    regressed = {f"{name}:{row['case_id']}" for name, cohort in cohorts.items()
                 for row in cohort["cases"] if row["regressions"]}
    return {
        "accepted_in_advance_not_regressed": sorted(set(accepted) - regressed),
        "schema_version": "public-ct-transition-v1",
        "before": args.before_label, "after": args.after_label,
        "interpretation": (
            "Same fixed cohorts processed by two versions of the software. The later run "
            "is post-correction evidence on cohorts that were used to find the defects; "
            "it is not an untouched test and not clinical validation. Cohorts are not pooled."),
        "regression_definition": {
            "completed_to_failed": "completed before, failed after",
            "segmentation_lost": "prediction scored before, not scored after",
            "overlap_changed": f"union Dice differs by more than {args.dice_tolerance}",
            "downstream_lost": "localization completed before, not after",
            "estimate_lost": "complete estimated total before, none after",
        },
        "unaccepted_regressions": sum(c["unaccepted_regressions"] for c in cohorts.values()),
        "cohorts": cohorts, "provenance": provenance,
        "clinical_validation": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--before-archive", type=Path)
    parser.add_argument("--before-results", type=Path)
    parser.add_argument("--after-archive", type=Path)
    parser.add_argument("--after-results", type=Path)
    parser.add_argument("--rio-before", type=Path, help="records.json of the earlier Río replay")
    parser.add_argument("--rio-after", type=Path, help="records.json of the later Río replay")
    parser.add_argument("--before-label", required=True)
    parser.add_argument("--after-label", required=True)
    parser.add_argument("--skip", action="append", choices=sorted(COHORT_DIRECTORIES),
                        help="cohort that may be absent from the results")
    parser.add_argument("--dice-tolerance", type=float, default=DEFAULT_DICE_TOLERANCE)
    parser.add_argument("--accepted-regressions", type=Path,
                        help='JSON object: "cohort:case_id" -> written reason')
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(json.dumps({
        name: {"before": cohort["before"], "after": cohort["after"],
               "regressions": cohort["regression_counts"],
               "unaccepted_regressions": cohort["unaccepted_regressions"]}
        for name, cohort in result["cohorts"].items()}, indent=2))
    if result["unaccepted_regressions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    from research.tools.public_evaluation_config import cli

    cli(main)
