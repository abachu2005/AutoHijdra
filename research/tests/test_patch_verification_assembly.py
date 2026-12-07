import json

import pytest

from research.tools.assemble_patch_verification import assemble


def reports(root):
    for name, denominator in (("bhsd", 109), ("seg-cq500", 51), ("rio-reference", 100)):
        folder = root / f"public-real-data-{name}"
        folder.mkdir()
        (folder / "verification.json").write_text(json.dumps({
            "cohort": name, "status": "passed", "clinical_validation": False,
        }))
        detail = ({"denominator": denominator} if name == "rio-reference" else {
            "status": "within_prespecified_tolerances", "denominator": denominator,
        })
        (folder / ("rio-reference.json" if name == "rio-reference" else "comparison.json")).write_text(json.dumps(detail))


def test_assembly_keeps_reference_and_inference_evidence_distinct(tmp_path):
    reports(tmp_path)
    result = assemble(tmp_path)
    assert result["attempted"] == 260
    assert result["cohort_metrics_not_pooled"] is True
    assert result["independent_validation"] is False
    assert "not model inference" in result["cohorts"]["rio-reference"]["evidence_role"]


def test_assembly_refuses_unfinished_or_unreviewed_reports(tmp_path):
    reports(tmp_path)
    path = tmp_path / "public-real-data-bhsd/verification.json"
    payload = json.loads(path.read_text())
    payload["status"] = "failed"
    path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="successful real-data"):
        assemble(tmp_path)
