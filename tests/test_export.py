import csv
import json

from autohijdra.domain import Region
import pytest

from autohijdra.export import export_bundle, export_json, verify_bundle


def sample() -> dict:
    return {
        "case_id": "anonymous-1",
        "patient_name": "REMOVE ME",
        "source_path": "/secret/study",
        "regions": {
            region.value: {
                "proposed_grade": 1,
                "reviewed_grade": 1,
                "status": "accepted",
            }
            for region in Region
        },
    }


def test_json_redacts_phi_and_paths_by_default(tmp_path) -> None:
    destination = export_json(sample(), tmp_path / "result.json")
    text = destination.read_text()
    assert "REMOVE ME" not in text
    assert "/secret/study" not in text
    assert json.loads(text)["export_schema_version"] == "1.0"
    assert json.loads(text)["review_state"] == "draft"


def test_estimates_are_distinct_from_reviewed_export_totals(tmp_path):
    from autohijdra.review import ReviewSession
    session = ReviewSession.from_proposals({r.value: 1 for r in Region}, {}, case_id="estimate")
    session.set_artifact_metadata({"estimates": {
        "status": "research_unvalidated",
        "regions": {r.value: {"grade": 1, "method": "uncalibrated_proxy"} for r in Region},
        "totals": {"cistern": 10, "ventricle": 4, "total": 14},
    }})
    export_bundle(session, tmp_path, dependency_fingerprint=session.dependency_fingerprint)
    with (tmp_path / "review.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert all(r["reviewed_grade"] == "" for r in rows)
    assert rows[-1]["record_type"] == "unreviewed_estimate"
    assert rows[-1]["proposed_grade"] == "14"
    assert rows[0]["proposal_method"] == "uncalibrated_proxy"
    assert "unreviewed, uncalibrated" in (tmp_path / "review.html").read_text()


def test_bundle_has_regional_summary_and_manifest(tmp_path) -> None:
    paths = export_bundle(sample(), tmp_path, dependency_fingerprint="abc")
    assert {path.name for path in paths} == {
        "review.json", "review.csv", "review.html", "manifest.json"
    }
    with (tmp_path / "review.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[-1]["record_type"] == "summary"
    assert rows[-1]["reviewed_grade"] == "14"
    assert rows[-3]["reviewed_grade"] == "10"
    assert rows[-2]["reviewed_grade"] == "4"
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["dependency_fingerprint"] == "abc"
    assert set(manifest["artifacts"]) == {"review.json", "review.csv", "review.html"}
    verify_bundle(tmp_path)


def test_incomplete_review_does_not_emit_partial_total(tmp_path) -> None:
    payload = sample()
    payload["regions"][Region.THIRD_VENTRICLE.value]["reviewed_grade"] = None
    export_bundle(payload, tmp_path, dependency_fingerprint="abc")
    with (tmp_path / "review.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[-1]["reviewed_grade"] == ""
    assert "Incomplete" in (tmp_path / "review.html").read_text()


def test_csv_neutralizes_formula_text(tmp_path) -> None:
    payload = sample()
    payload["regions"][Region.THIRD_VENTRICLE.value]["status"] = "=HYPERLINK(\"bad\")"
    export_bundle(payload, tmp_path, dependency_fingerprint="abc")
    assert "'=HYPERLINK" in (tmp_path / "review.csv").read_text()


def test_free_text_notes_are_private_by_default(tmp_path) -> None:
    payload = sample()
    payload["regions"][Region.THIRD_VENTRICLE.value]["note"] = "Patient Jane Doe"
    export_bundle(payload, tmp_path, dependency_fingerprint="abc")
    assert "Jane Doe" not in (tmp_path / "review.json").read_text()
    assert "Jane Doe" not in (tmp_path / "review.csv").read_text()


def test_missing_region_never_emits_complete_total(tmp_path) -> None:
    payload = sample()
    del payload["regions"][Region.FOURTH_VENTRICLE.value]
    export_bundle(payload, tmp_path, dependency_fingerprint="abc")
    with (tmp_path / "review.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[-1]["reviewed_grade"] == ""


def test_bundle_detects_tampered_artifact(tmp_path) -> None:
    export_bundle(sample(), tmp_path, dependency_fingerprint="abc")
    with (tmp_path / "review.csv").open("a", encoding="utf-8") as stream:
        stream.write("tampered")
    with pytest.raises(ValueError, match="checksum"):
        verify_bundle(tmp_path)


def test_duplicate_region_rows_are_rejected(tmp_path) -> None:
    rows = [
        {"region_id": region.value, "reviewed_grade": 1}
        for region in Region
    ]
    rows.append(dict(rows[0]))
    with pytest.raises(ValueError, match="duplicate"):
        export_bundle(rows, tmp_path, dependency_fingerprint="abc")
