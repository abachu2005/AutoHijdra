"""Package terminal public-cohort results with distinct claim boundaries.

Reads the two evaluation result directories (from a results archive or
straight from a run directory) and the Río Hortega integrity audit, and
writes one pixel-free summary. Cohorts are never pooled.

Every count is taken from the results themselves and cross-checked: the
records, each cohort's own summary and its frozen denominator must agree.
``--expect`` adds assertions about what the results should contain; it is how
the committed v0.1.1 summary is regenerated from the maintainers' archive:

    python -m research.tools.summarize_public_freeze \\
        --archive public-evaluation-terminal-20261203.zip \\
        --rio-audit research/reproducibility/rio_integrity_audit.json \\
        --expect v0.1.1 --output summary.json

A new run is summarized from its run directory, naming the release it
belongs to:

    python -m research.tools.summarize_public_freeze \\
        --results "$ROOT/artifacts/public-ct-evaluation" \\
        --rio-audit research/reproducibility/rio_integrity_audit.json \\
        --release v0.2.0 --output summary.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Mapping
import zipfile

from research.tools.build_technical_evidence import redact_public

# Result directory names, most specific first. The v0.1.1 archive holds both
# the interrupted first attempt (plain name) and the terminal run
# ("-corrected"); a new run directory holds only the plain name.
COHORT_DIRECTORIES = {
    "bhsd": ("bhsd-evaluation-corrected", "bhsd-evaluation"),
    "seg_cq500": ("seg-cq500-evaluation-corrected", "seg-cq500-evaluation"),
}
# Named expectations: what a frozen release's results must contain.
EXPECTATIONS = {
    "v0.1.1": {"release": "v0.1.1", "attempted": 260, "bhsd": 109, "seg_cq500": 51,
               "rio_hortega": 100},
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def parse_expectation(value: str | None) -> dict[str, Any]:
    """``v0.1.1`` or ``attempted=260,bhsd=109,seg_cq500=51,rio_hortega=100``."""
    if not value:
        return {}
    if value in EXPECTATIONS:
        return dict(EXPECTATIONS[value])
    expectation: dict[str, Any] = {}
    for item in value.split(","):
        key, separator, number = item.partition("=")
        key = key.strip()
        if not separator or key not in {"attempted", "bhsd", "seg_cq500", "rio_hortega"}:
            raise ValueError(
                f"--expect takes one of {sorted(EXPECTATIONS)} or KEY=N pairs with keys "
                "attempted, bhsd, seg_cq500, rio_hortega"
            )
        expectation[key] = int(number)
    return expectation


def _reader(archive: Path | None, results: Path | None) -> tuple[set[str], Callable[[str], bytes]]:
    if (archive is None) == (results is None):
        raise ValueError("give exactly one of --archive and --results")
    if archive is not None:
        source = zipfile.ZipFile(archive)
        return set(source.namelist()), source.read
    root = Path(results)
    if not root.is_dir():
        raise ValueError(f"results directory not found: {root}")
    members = {path.relative_to(root).as_posix() for path in root.rglob("*.json")}
    return members, lambda name: (root / name).read_bytes()


def summarize(archive: Path | None, rio: Path, *, results: Path | None = None,
              release: str | None = None, expect: Mapping[str, Any] | None = None):
    expect = dict(expect or {})
    release = release or expect.get("release")
    if not release:
        raise ValueError("name the release the results belong to (--release) or use --expect")
    if expect.get("release") not in (None, release):
        raise ValueError("--release contradicts --expect")
    members, read = _reader(archive, results)
    cohorts = {}
    provenance = {}
    used = {}
    selection = json.loads(read("bhsd-eligibility.json")) if "bhsd-eligibility.json" in members else None
    if selection is None:
        raise ValueError("bhsd-eligibility.json is unavailable; do not publish without the selection record")
    for name, candidates in COHORT_DIRECTORIES.items():
        directory = next((item for item in candidates
                          if f"{item}/summary.json" in members and f"{item}/records.json" in members),
                         None)
        if directory is None:
            raise ValueError(f"{name}: terminal summary is unavailable; do not publish partial cohort")
        used[name] = directory
        summary_bytes, record_bytes = read(f"{directory}/summary.json"), read(f"{directory}/records.json")
        summary, records = json.loads(summary_bytes), json.loads(record_bytes)
        if summary["records_sha256"] != digest(record_bytes):
            raise ValueError("cohort record hash mismatch")
        # The cohort's own frozen denominator, cross-checked three ways.
        denominator = summary.get("denominator", summary["attempted"])
        spec_name = f"{directory}/run_spec.json"
        if spec_name in members and json.loads(read(spec_name)).get("denominator") != denominator:
            raise ValueError("terminal denominator mismatch")
        if len(records) != denominator or summary["attempted"] != denominator:
            raise ValueError("terminal denominator mismatch")
        if name in expect and denominator != expect[name]:
            raise ValueError(f"{name}: expected {expect[name]} cases, results hold {denominator}")
        cohorts[name] = {
            "historical": False, "summary": redact_public(summary),
            "records": redact_public(records),
            "evaluation_scope": (
                "SAH/IVH segmentation transfer on every SAH-positive scan among "
                f"{selection['screened']} BHSD volumes"
                if name == "bhsd" else
                "Hemorrhage-union transfer overlap: no explicit EDH class; not complete all-ICH accuracy"
            ),
            "clinical_validation": False, "training_overlap": "unknown",
        }
        provenance[name] = {"records_sha256": digest(record_bytes),
                            "summary_sha256": digest(summary_bytes),
                            "run_spec_sha256": summary["run_spec_sha256"]}
        if summary["completed"] + summary["failed"] != denominator:
            raise ValueError("terminal outcome counts do not cover the cohort")
    # An interrupted first BHSD attempt exists only beside a "-corrected" run.
    initial_name = "bhsd-evaluation/records.json"
    has_initial = used["bhsd"] != "bhsd-evaluation" and initial_name in members
    initial = json.loads(read(initial_name)) if has_initial else []
    interrupted = {
        "status": "stopped_contract_error_not_final_cohort",
        "records_preserved": len(initial), "historical": False,
        "reason": "Initial prediction allowed_labels omitted non-target output classes 3–6.",
        "records_sha256": digest(read(initial_name)) if initial else None,
        "records": redact_public(initial),
    } if has_initial or used["bhsd"] != "bhsd-evaluation" else {
        "status": "not_applicable", "records_preserved": 0, "historical": False,
        "reason": "No interrupted earlier attempt accompanies these results.",
        "records_sha256": None, "records": [],
    }
    rio_bytes = rio.read_bytes()
    rio_result = json.loads(rio_bytes)
    if rio_result["status"] != "verified":
        raise ValueError("Río integrity audit must be verified")
    rio_cases = rio_result.get("completed")
    if type(rio_cases) is not int or rio_result.get("attempted", rio_cases) != rio_cases:
        raise ValueError("Río integrity audit must state its audited case count")
    if "rio_hortega" in expect and rio_cases != expect["rio_hortega"]:
        raise ValueError(f"rio_hortega: expected {expect['rio_hortega']} cases, audit holds {rio_cases}")
    # The total includes the *audited historical* Río segmentation cases; do not
    # describe it as newly inferred CTs or pool Dice targets.
    attempted = rio_cases + sum(c["summary"]["attempted"] for c in cohorts.values())
    if "attempted" in expect and attempted != expect["attempted"]:
        raise ValueError(f"expected {expect['attempted']} accounted cases, results hold {attempted}")
    return {
        "release": release, "status": "completed", "historical": False,
        "operation": "current cross-cohort evidence packaging; Río results are historical",
        "attempted": attempted,
        "completed": rio_cases + sum(c["summary"]["completed"] for c in cohorts.values()),
        "failed": sum(c["summary"]["failed"] for c in cohorts.values()),
        "independent_validation": False, "clinical_validation": False,
        "cohort_summaries_not_pooled": True,
        "rio_hortega": rio_result, "cohorts": cohorts,
        "bhsd_selection": {"screened": selection["screened"], "selected": selection["selected"],
                           "excluded_no_SAH": sum(not r["eligible"] for r in selection["records"]),
                           "criterion": "every annotated SAH-positive scan; fixed before inference"},
        "initial_contract_failure": interrupted,
        "instance": {"status": "blocked_access_and_use_terms", "attempted": 0,
                     "metrics_available": False, "protocol": "research/protocols/instance_access_status.md"},
        "hemorica": {"status": "excluded_withdrawn", "attempted": 0},
        "provenance": {**provenance, "rio_audit_sha256": digest(rio_bytes),
                       "retrieved_archive_sha256": (
                           digest(archive.read_bytes()) if archive is not None else None)},
        "claim_boundaries": [
            "Do not pool Dice across distinct SAH/IVH and incomplete-task all-ICH targets.",
            "Río integrity confirmation is not newly executed CT inference.",
            "Missing geometry or anatomy remains failure/unavailable, never zero-imputed.",
            "Complete numerical estimates are not Hijdra grading accuracy.",
            "No expert regional grades, reader time savings, or outcome validation are available.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--archive", type=Path, help="results archive (zip)")
    parser.add_argument("--results", type=Path,
                        help="run directory holding the evaluation result folders")
    parser.add_argument("--rio-audit", type=Path, required=True)
    parser.add_argument("--release",
                        help="release the results belong to, for example v0.2.0")
    parser.add_argument(
        "--expect",
        help="assert what the results contain: a named release (v0.1.1) or "
             "attempted=N,bhsd=N,seg_cq500=N,rio_hortega=N",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = summarize(args.archive, args.rio_audit, results=args.results,
                       release=args.release, expect=parse_expectation(args.expect))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({key: result[key] for key in ("attempted", "completed", "failed")}))


if __name__ == "__main__":
    from research.tools.public_evaluation_config import cli

    cli(main)
