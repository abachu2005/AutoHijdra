"""Release gate for processing-source equivalence to observed public reports.

Documentation, packaging and release assembly are not processing inputs. Their
original spec hashes remain in the record, but they need not equal release bytes.
This never asserts that the observed run used the release commit.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile


DENOMINATORS = {"bhsd": 109, "seg-cq500": 51, "rio-reference": 100}
ROLES = {
    "bhsd": "model inference and downstream workflow",
    "seg-cq500": "model inference and downstream workflow",
    "rio-reference": "reference-mask workflow, not model inference",
}
PROCESSING_MODULES = (
    "verify_real_public_workflow", "public_evaluation_config", "stage_public_archives",
    "prepare_public_worker_evaluation", "prepare_seg_cq500_evaluation",
    "run_public_ct_evaluation", "compare_public_evaluations", "build_v2_evidence",
)
# Inspected processing imports are all in this module set or src/autohijdra.
# build_v2_evidence's lazy RELEASE import only serves archival assembly, not
# metric_summary, the function executed by the real verification workflow.
PROCESSING_INPUTS = (
    "research/tools/__init__.py",
    "src/autohijdra/resources/models.json",
    "research/protocols/public_ct_v2/case_header_policies.json",
    "research/protocols/public_ct_v2/flag_cases.json",
    "research/reproducibility/v2/public_ct_v2_records.zip",
    "resources/datasets.json",
)
ASSEMBLY_FILES = {
    "research/tools/assemble_patch_verification.py",
    "research/tools/build_technical_evidence.py",
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_role(name: str) -> str:
    if (name.startswith("src/autohijdra/") and name.endswith(".py")
            or name in PROCESSING_INPUTS
            or name in {f"research/tools/{module}.py" for module in PROCESSING_MODULES}):
        return "processing"
    if name in ASSEMBLY_FILES:
        return "release-assembly"
    if name.startswith("packaging/"):
        return "packaging"
    if name.startswith(("docs/", ".github/", "research/tests/", "tests/")):
        return "documentation-or-verification-orchestration"
    return "non-processing-research-or-release-material"


def processing_digests(spec: dict) -> dict:
    files = spec.get("source_files")
    if not isinstance(files, dict) or not files:
        raise ValueError("missing processing source specification")
    for name, digest in files.items():
        if (not isinstance(name, str) or PurePosixPath(name).is_absolute()
                or ".." in PurePosixPath(name).parts or "\\" in name
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError("invalid source specification path or digest")
    required = set(PROCESSING_INPUTS) | {
        f"research/tools/{module}.py" for module in PROCESSING_MODULES
    }
    if not required <= files.keys():
        raise ValueError("missing required processing source")
    processing = {name: value for name, value in files.items() if source_role(name) == "processing"}
    if not any(name.endswith(".py") and name.startswith("src/autohijdra/") for name in processing):
        raise ValueError("missing application processing source")
    return dict(sorted(processing.items()))


def provenance(run_url: str, source_commit: str, repository_url: str | None = None) -> dict:
    match = re.fullmatch(
        r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/actions/runs/([1-9][0-9]*)",
        run_url,
    )
    if not match or not re.fullmatch(r"[0-9a-f]{40}", source_commit):
        raise ValueError("invalid GitHub run URL or full source commit")
    repo_url = "https://github.com/" + match[1]
    if repository_url is not None and repo_url != repository_url:
        raise ValueError("run URL does not belong to the trusted repository")
    return {"run_url": run_url, "run_id": int(match[2]),
            "repository_url": repo_url, "source_commit": source_commit,
            "workflow_path": ".github/workflows/public-data-verification.yml"}


def check(record: dict, root: Path, repository_url: str | None = None,
          reports: Path | None = None) -> dict:
    if (record.get("status") != "verified" or record.get("historical") is not False
            or record.get("clinical_validation") is not False
            or record.get("independent_validation") is not False
            or record.get("cohort_metrics_not_pooled") is not True
            or any(record.get(key) != value for key, value in {
                "attempted": 260, "completed": 260, "failed": 0, "denominator": 260}.items())):
        raise ValueError("invalid real-data release status or denominator")
    origin = record.get("real_public_data_provenance", {})
    expected_origin = provenance(origin.get("run_url", ""), origin.get("source_commit", ""),
                                 repository_url)
    if origin != expected_origin:
        raise ValueError("run provenance identity mismatch")
    cohorts = record.get("cohorts", {})
    if set(cohorts) != set(DENOMINATORS):
        raise ValueError("incorrect cohort set")
    processing = None
    for name, denominator in DENOMINATORS.items():
        cohort = cohorts[name]
        spec = cohort.get("verification_specification", {})
        report = cohort.get("verification_report", {})
        hashes = record.get("verification_report_sha256", {}).get(name, {})
        if (cohort.get("denominator") != denominator
                or cohort.get("verification_status") != "passed"
                or cohort.get("evidence_role") != ROLES[name]
                or spec.get("cohort") != name or spec.get("denominator") != denominator
                or spec.get("clinical_validation") is not False
                or report.get("cohort") != name or report.get("status") != "passed"
                or report.get("clinical_validation") is not False
                or report.get("verification_spec_sha256") != hashes.get("verification-spec.json")
                or not hashes.get("verification.json")
                or not isinstance(report.get("runtime"), dict) or not report["runtime"]
                or cohort.get("runtime") != report.get("runtime")
                or cohort.get("acquisition") != report.get("acquisition")
                or cohort.get("assets") != report.get("assets")):
            raise ValueError(f"{name}: report/spec linkage, status or evidence role mismatch")
        current = processing_digests(spec)
        if processing is not None and processing != current:
            raise ValueError("cohort processing specifications disagree")
        processing = current
        if name == "rio-reference":
            detail = cohort.get("reference_report", {})
            rows = detail.get("records", [])
            review = detail.get("review_workflow", {})
            if (detail.get("status") != "passed" or detail.get("denominator") != denominator
                    or report.get("model_inference") is not False
                    or report.get("historical_swin_reproduction") is not False
                    or detail.get("model_inference") is not False
                    or detail.get("historical_swin_reproduction") is not False
                    or len(rows) != denominator
                    or len({r.get("case_id") for r in rows}) != denominator
                    or any(r.get("status") != "completed" or r.get("conserved") is not True for r in rows)
                    or detail.get("status_counts") != {"completed": denominator}
                    or review.get("status") != "passed"
                    or not all(review.get(key) is True for key in (
                        "historical_revision_preserved", "correction_invalidated_review",
                        "export_verified", "reopen_verified"))):
                raise ValueError("Rio reference evidence role or accounting mismatch")
        else:
            detail = cohort.get("comparison", {})
            rows = detail.get("case_transitions", [])
            review = report.get("review_workflow", {})
            if (detail.get("status") != "within_prespecified_tolerances"
                    or detail.get("denominator") != denominator or len(rows) != denominator
                    or spec.get("scoring_tolerance") != 0
                    or spec.get("scoring_comparison") !=
                    "exact_estimated_grades_totals_and_strict_proposals"
                    or len({r.get("case_id") for r in rows}) != denominator
                    or any(r.get("accounting_changed") is not False
                           or r.get("scoring_changed") is not False
                           or r.get("scoring_differences") != []
                           or r.get("outside_dice_tolerance") is not False for r in rows)
                    or review.get("status") != "passed"
                    or cohort.get("review_workflow") != review
                    or not all(review.get(key) is True for key in (
                        "historical_revision_preserved", "correction_invalidated_review",
                        "export_verified", "reopen_verified"))
                    or report.get("resume_verified") is not True):
                raise ValueError(f"{name}: comparison, review or resume accounting mismatch")
        if reports is not None:
            folder = reports / f"public-real-data-{name}"
            actual = {p.name: sha(p) for p in folder.glob("*.json")}
            if actual != hashes:
                raise ValueError(f"{name}: observed report hashes mismatch")
            for filename, embedded in (
                ("verification-spec.json", spec), ("verification.json", report),
                ("rio-reference.json" if name == "rio-reference" else "comparison.json", detail),
            ):
                if json.loads((folder / filename).read_text()) != embedded:
                    raise ValueError(f"{name}: observed report content mismatch")
    if record.get("processing_source_sha256") != processing:
        raise ValueError("release processing digest retention mismatch")
    classification = {
        name: {path: source_role(path) for path in cohort["verification_specification"]["source_files"]}
        for name, cohort in cohorts.items()
    }
    if record.get("verification_source_roles") != classification:
        raise ValueError("source classification mismatch")
    application = {p.relative_to(root).as_posix() for p in (root / "src/autohijdra").rglob("*.py")}
    frozen_application = {p for p in processing if p.startswith("src/autohijdra/") and p.endswith(".py")}
    if application != frozen_application:
        raise ValueError("missing or added application processing source")
    for name, digest in processing.items():
        path = root / name
        if not path.is_file() or sha(path) != digest:
            raise ValueError(f"missing or changed processing source: {name}")
    return {"status": "passed", "comparison": "processing-source equivalence, not same commit",
            "processing_files": len(processing), **expected_origin}


def verify_run(record: dict, root: Path, repository_url: str) -> dict:
    result = check(record, root, repository_url)
    repo = repository_url.removeprefix("https://github.com/")
    run_id = str(result["run_id"])
    observed = json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{repo}/actions/runs/{run_id}"], text=True))
    if (observed.get("status") != "completed" or observed.get("conclusion") != "success"
            or observed.get("head_sha") != result["source_commit"]
            or observed.get("html_url") != result["run_url"]
            or observed.get("id") != result["run_id"]
            or observed.get("path") != result["workflow_path"]):
        raise ValueError("observed GitHub run success, head or workflow provenance mismatch")
    with tempfile.TemporaryDirectory(prefix="real-data-reports-") as directory:
        subprocess.run(["gh", "run", "download", run_id, "--repo", repo, "--dir", directory],
                       check=True)
        return check(record, root, repository_url, Path(directory))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--repository-url", required=True)
    parser.add_argument("--verify-run", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    record = json.loads(args.record.read_text())
    result = (verify_run(record, args.root, args.repository_url) if args.verify_run
              else check(record, args.root, args.repository_url))
    raw = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(raw)
    print(raw, end="")


if __name__ == "__main__":
    main()
