import hashlib
import json

import pytest

from research.tools.assemble_patch_verification import assemble
from research.tools.build_technical_evidence import check_closure_member, json_bytes, source_name_allowed


def reports(root):
    for name, denominator in (("bhsd", 109), ("seg-cq500", 51), ("rio-reference", 100)):
        folder = root / f"public-real-data-{name}"
        folder.mkdir()
        spec = json.dumps({"cohort": name, "denominator": denominator,
                           "scoring_tolerance": 0,
                           "scoring_comparison": "exact_estimated_grades_totals_and_strict_proposals",
                           "clinical_validation": False}).encode()
        (folder / "verification-spec.json").write_bytes(spec)
        (folder / "verification.json").write_text(json.dumps({
            "cohort": name, "status": "passed", "clinical_validation": False,
            "verification_spec_sha256": hashlib.sha256(spec).hexdigest(),
            "resume_verified": True,
            "runtime": {"python": "3.12", "system": "Linux"},
            "review_workflow": {"status": "passed",
                "historical_revision_preserved": True, "correction_invalidated_review": True,
                "export_verified": True, "reopen_verified": True},
        }))
        detail = ({
            "denominator": denominator, "status": "passed",
            "model_inference": False, "historical_swin_reproduction": False,
            "status_counts": {"completed": denominator},
            "records": [{"case_id": str(i), "status": "completed", "conserved": True}
                        for i in range(denominator)],
            "review_workflow": {"status": "passed",
                "historical_revision_preserved": True, "correction_invalidated_review": True,
                "export_verified": True, "reopen_verified": True},
        } if name == "rio-reference" else {
            "status": "within_prespecified_tolerances", "denominator": denominator,
            "case_transitions": [
                {"case_id": str(i), "accounting_changed": False,
                 "scoring_changed": False, "scoring_differences": [],
                 "outside_dice_tolerance": False} for i in range(denominator)],
        })
        (folder / ("rio-reference.json" if name == "rio-reference" else "comparison.json")).write_text(json.dumps(detail))


def test_assembly_keeps_reference_and_inference_evidence_distinct(tmp_path):
    reports(tmp_path)
    result = assemble(tmp_path)
    assert result["attempted"] == 260
    assert result["cohort_metrics_not_pooled"] is True
    assert result["independent_validation"] is False
    assert "not model inference" in result["cohorts"]["rio-reference"]["evidence_role"]
    name = "research/reproducibility/closure-v021/public_evaluation_release_record.json"
    assert source_name_allowed(name)
    check_closure_member(name, json_bytes(result))


def test_assembly_refuses_unfinished_or_unreviewed_reports(tmp_path):
    reports(tmp_path)
    path = tmp_path / "public-real-data-bhsd/verification.json"
    payload = json.loads(path.read_text())
    payload["status"] = "failed"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="successful real-data"):
        assemble(tmp_path)


@pytest.mark.parametrize("field,value", [
    ("model_inference", True), ("records", []), ("review_workflow", {}),
])
def test_assembly_checks_rio_role_and_every_case(tmp_path, field, value):
    reports(tmp_path)
    path = tmp_path / "public-real-data-rio-reference/rio-reference.json"
    payload = json.loads(path.read_text())
    payload[field] = value
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="Rio reference"):
        assemble(tmp_path)


def test_assembly_refuses_changed_specification(tmp_path):
    reports(tmp_path)
    path = tmp_path / "public-real-data-bhsd/verification-spec.json"
    path.write_text("{}")
    with pytest.raises(ValueError, match="specification identity"):
        assemble(tmp_path)


@pytest.mark.parametrize("cohort", ["bhsd", "seg-cq500"])
@pytest.mark.parametrize("field", [
    "status", "historical_revision_preserved", "correction_invalidated_review",
    "export_verified", "reopen_verified",
])
def test_assembly_requires_real_inference_cohort_review(tmp_path, cohort, field):
    reports(tmp_path)
    path = tmp_path / f"public-real-data-{cohort}/verification.json"
    payload = json.loads(path.read_text())
    del payload["review_workflow"][field]
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="review/export"):
        assemble(tmp_path)
