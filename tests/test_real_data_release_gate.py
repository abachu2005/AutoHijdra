"""Synthetic report tests; these do not substitute for observed real-data runs."""
from importlib import util
import json
from pathlib import Path
import shutil

import pytest

from research.tools.assemble_patch_verification import assemble


_spec = util.spec_from_file_location(
    "real_data_gate", Path(__file__).resolve().parents[1]
    / "packaging/check_real_data_verification.py")
gate = util.module_from_spec(_spec)
_spec.loader.exec_module(gate)
REPO = "https://github.com/example/public-project"
RUN_URL = REPO + "/actions/runs/12345"
COMMIT = "a" * 40


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2) + "\n")


@pytest.fixture
def evidence(tmp_path):
    root = tmp_path / "source"
    names = set(gate.PROCESSING_INPUTS) | {
        f"research/tools/{module}.py" for module in gate.PROCESSING_MODULES
    } | {"src/autohijdra/engine.py", "docs/PUBLIC_DATA_REPRODUCTION.md",
         "research/tools/assemble_patch_verification.py", "packaging/build.py"}
    files = {}
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic processing input\n")
        files[name] = gate.sha(path)
    reports = tmp_path / "reports"
    for name, denominator in gate.DENOMINATORS.items():
        folder = reports / f"public-real-data-{name}"
        folder.mkdir(parents=True)
        spec = {"schema_version": "real-public-workflow-v1", "cohort": name,
                "denominator": denominator, "clinical_validation": False,
                "source_files": files, "device": "cpu", "threads": 2,
                "scoring_tolerance": 0,
                "scoring_comparison": "exact_estimated_grades_totals_and_strict_proposals",
                "extra_args": ["--disable_tta", "-npp", "1", "-nps", "1"]}
        write_json(folder / "verification-spec.json", spec)
        review = {"status": "passed", "historical_revision_preserved": True,
                  "correction_invalidated_review": True,
                  "export_verified": True, "reopen_verified": True}
        payload = {
            "cohort": name, "status": "passed", "clinical_validation": False,
            "verification_spec_sha256": gate.sha(folder / "verification-spec.json"),
            "resume_verified": True, "runtime": {"python": "3.12", "system": "Linux"},
            "acquisition": {"sha256": "b" * 64, "bytes": 123},
            "review_workflow": review,
        }
        if name == "rio-reference":
            payload.update(model_inference=False, historical_swin_reproduction=False)
        write_json(folder / "verification.json", payload)
        detail = ({
            "status": "passed", "denominator": denominator,
            "model_inference": False, "historical_swin_reproduction": False,
            "status_counts": {"completed": denominator}, "review_workflow": review,
            "records": [{"case_id": str(i), "status": "completed", "conserved": True}
                        for i in range(denominator)],
        } if name == "rio-reference" else {
            "status": "within_prespecified_tolerances", "denominator": denominator,
            "case_transitions": [{"case_id": str(i), "accounting_changed": False,
                                 "scoring_changed": False, "scoring_differences": [],
                                 "outside_dice_tolerance": False} for i in range(denominator)],
        })
        write_json(folder / ("rio-reference.json" if name == "rio-reference"
                             else "comparison.json"), detail)
    record = assemble(reports, run_url=RUN_URL, source_commit=COMMIT)
    return root, reports, record


def test_processing_equivalence_retains_provenance_and_original_hashes(evidence):
    root, reports, record = evidence
    result = gate.check(record, root, REPO, reports)
    assert result["status"] == "passed"
    assert result["source_commit"] == COMMIT
    assert result["comparison"] == "processing-source equivalence, not same commit"
    assert record["verification_report_sha256"]["bhsd"]["verification-spec.json"] == gate.sha(
        reports / "public-real-data-bhsd/verification-spec.json")
    assert record["verification_source_roles"]["bhsd"]["packaging/build.py"] == "packaging"


@pytest.mark.parametrize("name", [
    "src/autohijdra/engine.py", "src/autohijdra/resources/models.json",
    "research/tools/public_evaluation_config.py",
    "research/protocols/public_ct_v2/case_header_policies.json",
    "research/reproducibility/v2/public_ct_v2_records.zip",
])
@pytest.mark.parametrize("operation", ["change", "remove"])
def test_changed_or_missing_processing_fails(evidence, name, operation):
    root, _, record = evidence
    if operation == "change":
        (root / name).write_text("changed\n")
    else:
        (root / name).unlink()
    with pytest.raises(ValueError, match="processing source"):
        gate.check(record, root, REPO)


def test_added_application_processing_fails(evidence):
    root, _, record = evidence
    (root / "src/autohijdra/new.py").write_text("new\n")
    with pytest.raises(ValueError, match="processing source"):
        gate.check(record, root, REPO)


@pytest.mark.parametrize("cohort", ["bhsd", "seg-cq500"])
@pytest.mark.parametrize("field", [
    "status", "historical_revision_preserved", "correction_invalidated_review",
    "export_verified", "reopen_verified",
])
def test_gate_requires_completed_real_review(evidence, cohort, field):
    root, _, record = evidence
    del record["cohorts"][cohort]["verification_report"]["review_workflow"][field]
    with pytest.raises(ValueError, match="review"):
        gate.check(record, root, REPO)


@pytest.mark.parametrize("field,value", [
    ("scoring_changed", True), ("scoring_changed", None),
    ("scoring_differences", [{"field": "estimates.grades.1"}]),
    ("scoring_differences", None),
])
def test_gate_refuses_missing_or_changed_score_checks(evidence, field, value):
    root, _, record = evidence
    record["cohorts"]["bhsd"]["comparison"]["case_transitions"][0][field] = value
    with pytest.raises(ValueError, match="comparison"):
        gate.check(record, root, REPO)


def test_docs_packaging_and_assembly_changes_do_not_invalidate(evidence):
    root, _, record = evidence
    for name in ("docs/PUBLIC_DATA_REPRODUCTION.md", "packaging/build.py",
                 "research/tools/assemble_patch_verification.py"):
        (root / name).write_text("updated non-processing material\n")
    assert gate.check(record, root, REPO)["status"] == "passed"


def test_assembly_rejects_disagreeing_cohort_processing(evidence):
    _, reports, _ = evidence
    folder = reports / "public-real-data-seg-cq500"
    spec = json.loads((folder / "verification-spec.json").read_text())
    spec["source_files"]["src/autohijdra/engine.py"] = "c" * 64
    write_json(folder / "verification-spec.json", spec)
    report = json.loads((folder / "verification.json").read_text())
    report["verification_spec_sha256"] = gate.sha(folder / "verification-spec.json")
    write_json(folder / "verification.json", report)
    with pytest.raises(ValueError, match="specifications disagree"):
        assemble(reports, run_url=RUN_URL, source_commit=COMMIT)


def test_checker_rejects_disagreeing_cohort_processing(evidence):
    root, _, record = evidence
    record["cohorts"]["seg-cq500"]["verification_specification"]["source_files"][
        "src/autohijdra/engine.py"] = "c" * 64
    with pytest.raises(ValueError, match="specifications disagree"):
        gate.check(record, root, REPO)


def test_assembly_rejects_missing_processing_spec(evidence):
    _, reports, _ = evidence
    folder = reports / "public-real-data-bhsd"
    spec = json.loads((folder / "verification-spec.json").read_text())
    del spec["source_files"]["research/tools/run_public_ct_evaluation.py"]
    write_json(folder / "verification-spec.json", spec)
    report = json.loads((folder / "verification.json").read_text())
    report["verification_spec_sha256"] = gate.sha(folder / "verification-spec.json")
    write_json(folder / "verification.json", report)
    with pytest.raises(ValueError, match="missing required processing"):
        assemble(reports, run_url=RUN_URL, source_commit=COMMIT)


def test_accounting_only_legacy_reports_cannot_pass_release_gate(evidence):
    root, reports, _ = evidence
    for name in gate.DENOMINATORS:
        folder = reports / f"public-real-data-{name}"
        spec = json.loads((folder / "verification-spec.json").read_text())
        del spec["source_files"]
        write_json(folder / "verification-spec.json", spec)
        report = json.loads((folder / "verification.json").read_text())
        report["verification_spec_sha256"] = gate.sha(folder / "verification-spec.json")
        write_json(folder / "verification.json", report)
    legacy = assemble(reports)
    assert legacy["status"] == "accounting_only"
    with pytest.raises(ValueError, match="status"):
        gate.check(legacy, root, REPO)
    with pytest.raises(ValueError, match="processing source"):
        assemble(reports, run_url=RUN_URL, source_commit=COMMIT)


@pytest.mark.parametrize("url", [
    "https://github.com.evil.test/example/public-project/actions/runs/12345",
    "https://github.com@example.test/example/public-project/actions/runs/12345",
    "https://github.com/other/project/actions/runs/12345",
    RUN_URL + "?redirect=elsewhere", RUN_URL + "/../678",
    "http://github.com/example/public-project/actions/runs/12345",
])
def test_hostile_or_wrong_repository_urls_fail(evidence, url):
    root, _, record = evidence
    record["real_public_data_provenance"]["run_url"] = url
    with pytest.raises(ValueError, match="URL|repository"):
        gate.check(record, root, REPO)


@pytest.mark.parametrize("mutation", [
    "status", "denominator", "role", "rio-role", "spec-link", "runtime", "processing-map",
])
def test_invalid_release_evidence_fails(evidence, mutation):
    root, _, record = evidence
    if mutation == "status":
        record["status"] = "pending"
    elif mutation == "denominator":
        record["denominator"] = 259
    elif mutation == "role":
        record["cohorts"]["rio-reference"]["evidence_role"] = gate.ROLES["bhsd"]
    elif mutation == "rio-role":
        record["cohorts"]["rio-reference"]["reference_report"]["model_inference"] = True
    elif mutation == "spec-link":
        record["cohorts"]["bhsd"]["verification_report"]["verification_spec_sha256"] = "f" * 64
    elif mutation == "runtime":
        record["cohorts"]["bhsd"]["runtime"] = {"python": "invented"}
    else:
        record["processing_source_sha256"] = {}
    with pytest.raises(ValueError):
        gate.check(record, root, REPO)


def test_downloaded_report_tampering_fails(evidence):
    root, reports, record = evidence
    with (reports / "public-real-data-bhsd/verification.json").open("a") as stream:
        stream.write(" ")
    with pytest.raises(ValueError, match="report hashes mismatch"):
        gate.check(record, root, REPO, reports)


def test_assembly_refuses_machine_specific_report_text(evidence):
    _, reports, _ = evidence
    path = reports / "public-real-data-bhsd/verification.json"
    report = json.loads(path.read_text())
    report["runtime"]["unexpected_directory"] = "/home/example/work"
    write_json(path, report)
    with pytest.raises(ValueError, match="machine-specific"):
        assemble(reports, run_url=RUN_URL, source_commit=COMMIT)


def test_embedded_spec_tampering_fails_against_observed_bytes(evidence):
    root, reports, record = evidence
    record["cohorts"]["bhsd"]["verification_specification"]["threads"] = 3
    with pytest.raises(ValueError, match="report content mismatch"):
        gate.check(record, root, REPO, reports)


@pytest.mark.parametrize("field,value", [
    ("status", "in_progress"), ("conclusion", "failure"), ("head_sha", "d" * 40),
    ("path", ".github/workflows/different.yml"), ("id", 999),
])
def test_remote_run_must_match_successful_provenance(evidence, monkeypatch, field, value):
    root, _, record = evidence
    observed = {"status": "completed", "conclusion": "success", "head_sha": COMMIT,
                "html_url": RUN_URL, "id": 12345,
                "path": ".github/workflows/public-data-verification.yml"}
    observed[field] = value
    monkeypatch.setattr(gate.subprocess, "check_output", lambda *a, **kw: json.dumps(observed))
    with pytest.raises(ValueError, match="observed GitHub run"):
        gate.verify_run(record, root, REPO)


def test_remote_success_checks_downloaded_reports(evidence, monkeypatch):
    root, reports, record = evidence
    observed = {"status": "completed", "conclusion": "success", "head_sha": COMMIT,
                "html_url": RUN_URL, "id": 12345,
                "path": ".github/workflows/public-data-verification.yml"}
    def download(command, **kwargs):
        assert command[:4] == ["gh", "run", "download", "12345"]
        assert kwargs["check"] is True
        shutil.copytree(reports, Path(command[-1]), dirs_exist_ok=True)
    monkeypatch.setattr(gate.subprocess, "check_output", lambda *a, **kw: json.dumps(observed))
    monkeypatch.setattr(gate.subprocess, "run", download)
    assert gate.verify_run(record, root, REPO)["status"] == "passed"


def test_workflow_keeps_same_commit_tests_but_uses_observed_public_run():
    workflow = (Path(__file__).resolve().parents[1]
                / ".github/workflows/release-build.yml").read_text()
    assert "for workflow in test quickstart; do" in workflow
    assert '--commit "$GITHUB_SHA"' in workflow
    assert "--verify-run --output real-data-gate.json" in workflow
    assert "real_public_data_source_commit" in workflow
