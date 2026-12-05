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


# --- Paths are redacted by value; finalized manifests carry provenance ---

from pathlib import Path  # noqa: E402

from autohijdra.export import export_review_bundle  # noqa: E402
from autohijdra.export.writers import redact_paths  # noqa: E402
from autohijdra.review import ReviewSession  # noqa: E402

HOME = str(Path.home())


@pytest.mark.parametrize("value, expected", [
    ("/Users/jane/atlas/template_2mm.nii.gz", "[redacted-path]/template_2mm.nii.gz"),
    ("/home/jdoe/.autohijdra/models/fold_0/3d_checkpoint_best.pth",
     "[redacted-path]/3d_checkpoint_best.pth"),
    (r"C:\Users\jane\cases\ct.nii.gz", "[redacted-path]/ct.nii.gz"),
    ("D:/scans/head/ct.nii", "[redacted-path]/ct.nii"),
    (r"\\nas01\radiology\ct.nii", "[redacted-path]/ct.nii"),
    ("file:///Users/jane/atlas/regions.nii.gz", "[redacted-path]/regions.nii.gz"),
    ("~/data/ct.nii.gz", "[redacted-path]/ct.nii.gz"),
    (HOME, "[redacted-path]"),
    (HOME + "/Library/Application Support/AutoHijdra/cases/a.json", "[redacted-path]/a.json"),
    ("/home/jdoe", "[redacted-path]"),
    ("registration failed for /mnt/data/study 1/ct.nii.gz (retry)",
     "registration failed for [redacted-path] (retry)"),
    (f"atlas at {HOME}/atlas is unusable", "atlas at [redacted-path] is unusable"),
    (r"could not open C:\Users\jane\ct.nii", "could not open [redacted-path]"),
])
def test_absolute_paths_are_redacted_by_value(value, expected):
    assert redact_paths(value) == expected
    assert redact_paths(expected) == expected           # idempotent


@pytest.mark.parametrize("value", [
    "https://zenodo.org/records/12579491", "https://doi.org/10.1161/01.STR.21.8.1156",
    "SAH/IVH", "14/30", "2026/12/03", "imported-mask", "template_2mm.nii.gz",
    "src/autohijdra/cli.py", "mm^3/voxel", "n/a", "registered-derived-atlas-patient-refined-v3",
    "", "a\\b",
])
def test_ordinary_text_with_slashes_is_left_alone(value):
    assert redact_paths(value) == value


def finalized_session(metadata: dict) -> ReviewSession:
    session = ReviewSession.from_proposals(
        {region.value: 1 for region in Region}, {"flow": "test"}, case_id="anonymous-7")
    session.set_artifact_metadata(metadata)
    for region in Region:
        session.accept(region.value)
    session.set_review_metadata(reviewer_id="reviewer-01", notes=None, amendment_reason=None)
    session.finalize()
    return session


def bundle_text(directory) -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(directory.iterdir()))


LOCALIZATION_FORMS = {
    # As written by v0.1.1: absolute paths of the atlas files.
    "v0.1.1 strings": {
        "template": "/Users/jane.doe/atlas/template_2mm.nii.gz",
        "atlas": HOME + "/atlas/hijdra_regions_2mm.nii.gz",
    },
    # As written now: file name and content hash only.
    "name and hash": {
        "template": {"file": "template_2mm.nii.gz", "sha256": "6f" * 32},
        "atlas": {"file": "hijdra_regions_2mm.nii.gz", "sha256": "bb" * 32},
    },
}


@pytest.mark.parametrize("form", sorted(LOCALIZATION_FORMS))
def test_exported_bundle_never_contains_local_paths(tmp_path, form):
    localization = LOCALIZATION_FORMS[form]
    session = finalized_session({
        "localization": {"method": "registered-derived-atlas-patient-refined-v3", **localization},
        "dependencies": {"image_sha256": "a" * 64, "mask_sha256": "b" * 64,
                         "model": {"checkpoint": HOME + "/models/fold_0/3d_checkpoint_best.pth",
                                   "checkpoint_sha256": "c" * 64}},
        "segmentation": {"backend": "nnunet-v2", "blood_labels": [1, 2],
                         "command": ["nnUNetv2_predict", "-i", "/tmp/autohijdra-x/input"]},
        "limitations": [f"Atlas loaded from {HOME}/atlas."],
        r"C:\Users\jane.doe\cache": "a key can be a path too",
    })
    # The saved case document (what the desktop and the CLI store) is exported.
    paths = export_review_bundle(session.to_dict(), tmp_path / "export")
    assert {path.name for path in paths} == {
        "review.json", "review.csv", "review.html", "manifest.json"}
    text = bundle_text(tmp_path / "export")
    for private in (HOME, "jane.doe", "/Users/", "/tmp/", "C:\\\\Users", "C:\\Users"):
        assert private not in text, private
    exported = json.loads((tmp_path / "export/review.json").read_text())
    metadata = exported["data"]["revision"]["artifact_metadata"]
    if form == "v0.1.1 strings":
        assert metadata["localization"]["template"] == "[redacted-path]/template_2mm.nii.gz"
        assert metadata["localization"]["atlas"] == "[redacted-path]/hijdra_regions_2mm.nii.gz"
    else:
        assert metadata["localization"]["template"] == localization["template"]
        assert metadata["localization"]["atlas"] == localization["atlas"]
    assert metadata["localization"]["method"] == "registered-derived-atlas-patient-refined-v3"
    assert metadata["dependencies"]["model"]["checkpoint"] == (
        "[redacted-path]/3d_checkpoint_best.pth")
    assert metadata["limitations"] == ["Atlas loaded from [redacted-path]."]
    verify_bundle(tmp_path / "export")


def test_finalized_manifest_carries_input_hashes_and_model_provenance(tmp_path):
    import hashlib

    artifacts = {}
    for name in ("image", "prediction"):
        path = tmp_path / f"{name}.nii.gz"
        path.write_bytes(name.encode())
        artifacts[name] = {"path": str(path), "sha256": hashlib.sha256(name.encode()).hexdigest()}
    image, prediction = artifacts["image"]["sha256"], artifacts["prediction"]["sha256"]
    session = finalized_session({
        "dependencies": {"image_sha256": image, "mask_sha256": "b" * 64,
                         "localization_sha256": "d" * 64,
                         "model": {"checkpoint_sha256": "c" * 64, "configuration": "3d_fullres"}},
        "segmentation": {"backend": "nnunet-v2", "blood_labels": [1, 2]},
        "artifacts": artifacts,
    })
    export_review_bundle(session.to_dict(), tmp_path / "export")
    manifest = json.loads((tmp_path / "export/manifest.json").read_text())
    # An artifact that is one of the listed inputs is not repeated.
    assert manifest["input_hashes"] == {
        "image_sha256": image, "localization_sha256": "d" * 64, "mask_sha256": "b" * 64,
        "prediction_artifact_sha256": prediction,
    }
    assert str(tmp_path) not in bundle_text(tmp_path / "export")
    assert manifest["models"] == [{
        "backend": "nnunet-v2", "blood_labels": [1, 2],
        "model": {"checkpoint_sha256": "c" * 64, "configuration": "3d_fullres"},
    }]
    assert manifest["revision"]["revision_id"] == session.revisions[-1].revision_id
    verify_bundle(tmp_path / "export")
    # The manifest's provenance is bound to the snapshot: editing it is detected.
    manifest["input_hashes"]["image_sha256"] = "f" * 64
    (tmp_path / "export/manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        verify_bundle(tmp_path / "export")
    # A caller cannot attach hashes that contradict the finalized snapshot.
    with pytest.raises(ValueError):
        export_bundle(session, tmp_path / "other",
                      dependency_fingerprint=session.dependency_fingerprint,
                      input_hashes={"image_sha256": "0" * 64})


def test_case_without_recorded_inputs_exports_empty_provenance(tmp_path):
    session = finalized_session({})
    export_review_bundle(session.to_dict(), tmp_path / "export")
    manifest = json.loads((tmp_path / "export/manifest.json").read_text())
    assert manifest["input_hashes"] == {} and manifest["models"] == []
    verify_bundle(tmp_path / "export")
