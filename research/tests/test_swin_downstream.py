"""Synthetic replay contracts; no downloads, inference, or clinical validation."""

import json
from pathlib import Path

import numpy as np
import pytest

from autohijdra.anatomy import HIJDRA_LABELS
from autohijdra.anatomy.localization import LocalizationResult
from autohijdra.io import save_nifti
from autohijdra.volume import Volume
from research.tools import run_swin_downstream as runner


def write(path, value):
    path.write_text(json.dumps(value))


def test_provisional_totals_require_complete_valid_grades():
    rows = [{"region_id": region, "proposed_grade": 3}
            for region in HIJDRA_LABELS.values()]
    assert runner.provisional_totals(rows) == {"cistern": 30, "ventricle": 12, "total": 42}
    assert runner.provisional_totals(rows[:-1])["total"] is None
    rows[0]["proposed_grade"] = None
    assert runner.provisional_totals(rows) == {"cistern": None, "ventricle": 12, "total": None}
    rows[0]["proposed_grade"] = True
    assert runner.provisional_totals(rows)["total"] is None


def test_export_preserves_abstentions_and_unreviewed_status(fixture):
    import csv
    from research.tools.export_swin_scores import export
    runner.run(*fixture["args"])
    root = fixture["args"][-1]
    assert export(root).is_file()
    with (root / "case_scores.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2
    assert all(row["combined_provisional_0_42"] == "" for row in rows)
    assert all(row["ventricular_provisional_0_12"] == "0" for row in rows)
    assert all(row["clinician_confirmed"] == "False" for row in rows)
    summary = json.loads((root / "score_summary.json").read_text())
    assert summary["numeric_combined_totals"] == 0
    assert summary["available_regional_grades"] == 26


def test_estimated_replay_retains_failed_cases_and_no_review(fixture, monkeypatch):
    from research.tools import run_estimated_hijdra as estimated
    Path(fixture["items"][0]["image"]).write_bytes(b"tampered")
    runner.run(*fixture["args"])
    calls = []

    def fake_estimator(image, blood, territories, proposals, **kwargs):
        calls.append(blood)
        return {
            "regions": {name: {"grade": 1, "method": "synthetic", "reason": "test"}
                        for name in HIJDRA_LABELS.values()},
            "totals": {"cistern": 10, "ventricle": 4, "total": 14},
            "estimated_region_count": 14,
        }

    monkeypatch.setattr(estimated, "estimate_case", fake_estimator)
    destination = fixture["args"][-1].parent / "estimates"
    report = estimated.run(fixture["args"][-1], destination)
    assert report["denominator"] == 2 and report["failed"] == 1
    assert report["complete_estimated_sums"] == 1 and len(calls) == 1
    assert report["clinician_confirmed_cases"] == 0
    assert not report["clinical_validation"]


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    replication = tmp_path / "replication"
    atlas = tmp_path / "atlas"
    replication.mkdir()
    atlas.mkdir()
    for name in ("template_2mm.nii.gz", "hijdra_regions_2mm.nii.gz"):
        (atlas / name).write_bytes(b"synthetic atlas; localization mocked")
    shape = (15, 3, 3)
    labels = np.broadcast_to(np.arange(15)[:, None, None], shape).copy()
    calls = []

    def localize(self, volume, segmentation_labels):
        # Reference is all zero; prediction has a positive voxel in region 1.
        assert segmentation_labels[1, 0, 0] == 1
        assert set(np.unique(segmentation_labels)) <= {0, 1}
        assert (tmp_path / "output" / "run_spec.json").is_file()
        calls.append(segmentation_labels.copy())
        return LocalizationResult(labels, np.eye(4), "mock-patient-anatomy", True, {})

    monkeypatch.setattr(runner.pipeline.HybridPatientAtlas, "localize", localize)
    items, source_cases, records = [], [], []
    for number in (1, 2):
        case_id = f"sah_rhuh_{number:03d}"
        destination = replication / case_id
        destination.mkdir()
        image = tmp_path / f"{case_id}_ct.nii.gz"
        reference = tmp_path / f"{case_id}_seg.nii.gz"
        prediction = destination / "segmentation.nii.gz"
        data = np.zeros(shape, dtype=np.uint8)
        save_nifti(Volume(data, np.eye(4)), reference)
        save_nifti(Volume(data.astype(float), np.eye(4)), image)
        data[1, 0, 0] = 1
        data[0, 0, 0] = 1  # outside anatomy: must remain in total/unassigned
        save_nifti(Volume(data, np.eye(4)), prediction)
        items.append({
            "case_id": case_id, "image": str(image), "reference": str(reference),
            "input_domain": "synthetic", "input_domain_source": "synthetic fixture",
            "reference_semantics": {
                "source": "synthetic fixture", "target": "SAH_IVH",
                "allowed_labels": [0, 1], "foreground_labels": [1],
            },
        })
        source_cases.append({
            "case_id": case_id, "image": str(image), "reference": str(reference),
            "input_sha256": runner.pipeline.file_sha256(image),
            "reference_sha256": runner.pipeline.file_sha256(reference),
        })
        records.append({
            **source_cases[-1], "status": "completed",
            "checkpoint_sha256": runner.CHECKPOINT_SHA256,
            "runner_sha256": "a" * 64,
            "output_sha256": runner.pipeline.file_sha256(prediction),
        })
    spec = {
        "cases": source_cases, "checkpoint_sha256": runner.CHECKPOINT_SHA256,
        "runner_sha256": "a" * 64, "input_domain": "synthetic",
    }
    spec["run_spec_sha256"] = runner.canonical_sha256(spec)
    for record in records:
        record["run_spec_sha256"] = spec["run_spec_sha256"]
    cohort = tmp_path / "cohort.json"
    write(cohort, {"cases": items})
    write(replication / "run_spec.json", spec)
    write(replication / "records.json", records)
    return {
        "args": (cohort, replication, atlas, tmp_path / "output"),
        "records": records, "spec": spec, "items": items, "calls": calls,
    }


def test_shared_anatomy_and_honest_endpoints(fixture):
    records = runner.run(*fixture["args"])
    assert len(fixture["calls"]) == 2  # only prediction localizes
    assert all(r["status"] == "completed" for r in records)
    record = records[0]
    assert {r["region_id"] for r in record["regions"]} == set(HIJDRA_LABELS.values())
    assert not record["exact14_proposals_available"]  # positive cistern abstains
    assert record["prediction_availability"]["abstained_regions"] == 1
    assert record["reference_exact14_proposals_available"]
    assert record["reference_proposal_abstention"] is False
    assert record["provisional_totals"] == {"cistern": None, "ventricle": 0, "total": None}
    assert record["reference_mask_provisional_totals"] == {"cistern": 0, "ventricle": 0, "total": 0}
    assert record["clinician_confirmed"] is False
    assert all(row["reviewed_grade"] is None for row in record["regions"])
    assert record["total_blood_volume_difference_ml"] == pytest.approx(0.002)
    assert record["prediction_unassigned_blood_volume_ml"] == pytest.approx(0.001)
    assert record["regional_volume_differences"][0]["difference_ml"] == pytest.approx(0.001)
    output = fixture["args"][-1]
    reference = json.loads((output / "cases/sah_rhuh_001/reference-evidence.json").read_text())
    assert reference["shared_anatomy"] == record["shared_anatomy"]
    assert record["independent_validation"] is False
    assert record["hijdra_accuracy_evaluation"] is False
    assert record["end_to_end_ct_only_throughput"] is False
    spec = json.loads((output / "run_spec.json").read_text())
    digest = spec.pop("run_spec_sha256")
    assert runner.canonical_sha256(spec) == digest
    assert spec["source_files_sha256"][str(fixture["args"][1] / "records.json")]
    assert spec["atlas_files_sha256"]
    original = (output / "records.json").read_bytes()
    with pytest.raises(FileExistsError):
        runner.run(*fixture["args"])
    assert (output / "records.json").read_bytes() == original


@pytest.mark.parametrize("target", ["image", "reference", "prediction"])
def test_input_tampering_fails_case_not_denominator(fixture, target):
    if target == "prediction":
        path = fixture["args"][1] / "sah_rhuh_001/segmentation.nii.gz"
    else:
        path = Path(fixture["items"][0][target])
    path.write_bytes(b"tampered")
    records = runner.run(*fixture["args"])
    assert len(records) == 2
    assert records[0]["status"] == "failed"
    assert "checksum mismatch" in records[0]["failure_detail"]
    assert records[1]["status"] == "completed"
    assert len(fixture["calls"]) == 1


@pytest.mark.parametrize("mode", ["failed", "missing", "missing_hash", "wrong_model", "wrong_input_hash"])
def test_upstream_failures_preserve_denominator(fixture, mode):
    records = fixture["records"]
    if mode == "failed":
        records[0]["status"] = "failed"
    elif mode == "missing":
        records.pop(0)
    elif mode == "missing_hash":
        records[0].pop("output_sha256")
    elif mode == "wrong_model":
        records[0]["checkpoint_sha256"] = "0" * 64
    else:
        records[0]["input_sha256"] = "0" * 64
    write(fixture["args"][1] / "records.json", records)
    result = runner.run(*fixture["args"])
    assert [r["status"] for r in result] == ["failed", "completed"]
    assert len(result[0]["regions"]) == 14
    assert result[0]["proposal_abstention"] is None  # failures are NOT model abstentions
    summary = json.loads((fixture["args"][-1] / "summary.json").read_text())
    assert summary["denominator"] == 2
    assert summary["failed"] == summary["not_evaluated_cases"] == 1


@pytest.mark.parametrize("mode", ["no_source", "wrong_target", "multiclass", "undeclared_data", "wrong_grid"])
def test_reference_contract_and_geometry(fixture, mode):
    item = fixture["items"][0]
    if mode == "no_source":
        item["reference_semantics"].pop("source")
    elif mode == "wrong_target":
        item["reference_semantics"]["target"] = "Hijdra"
    elif mode == "multiclass":
        item["reference_semantics"]["allowed_labels"] = [0, 1, 2]
    else:
        reference = Path(item["reference"])
        data = np.zeros((15, 3, 3), dtype=np.uint8)
        affine = np.eye(4)
        if mode == "undeclared_data":
            data[0, 0, 0] = 2
        else:
            affine[0, 3] = 10
        save_nifti(Volume(data, affine), reference)
        digest = runner.pipeline.file_sha256(reference)
        fixture["records"][0]["reference_sha256"] = digest
        spec = fixture["spec"]
        spec["cases"][0]["reference_sha256"] = digest
        spec.pop("run_spec_sha256")
        spec["run_spec_sha256"] = runner.canonical_sha256(spec)
        for r in fixture["records"]:
            r["run_spec_sha256"] = spec["run_spec_sha256"]
        write(fixture["args"][1] / "run_spec.json", spec)
        write(fixture["args"][1] / "records.json", fixture["records"])
    write(fixture["args"][0], {"cases": fixture["items"]})
    result = runner.run(*fixture["args"])
    assert [r["status"] for r in result] == ["failed", "completed"]


def test_missing_anatomy_fails_without_fallback(fixture):
    (fixture["args"][2] / "hijdra_regions_2mm.nii.gz").unlink()
    records = runner.run(*fixture["args"])
    assert all(r["status"] == "failed" for r in records)
    assert not fixture["calls"]


def test_atlas_tamper_during_case_detected(fixture, monkeypatch):
    original = runner.pipeline.run_segmented_case

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        (fixture["args"][2] / "template_2mm.nii.gz").write_bytes(b"changed")
        return result

    monkeypatch.setattr(runner.pipeline, "run_segmented_case", changed)
    records = runner.run(*fixture["args"])
    assert all(r["status"] == "failed" for r in records)
    assert all("checksum mismatch" in r["failure_detail"] for r in records)


@pytest.mark.parametrize("mode", ["spec_tamper", "subset", "duplicate", "unsafe"])
def test_invalid_run_rejected_before_output(fixture, mode):
    if mode == "spec_tamper":
        fixture["spec"]["runner_sha256"] = "b" * 64
        write(fixture["args"][1] / "run_spec.json", fixture["spec"])
    else:
        items = fixture["items"]
        if mode == "subset":
            items.pop()
        elif mode == "duplicate":
            items.append(items[0])
        else:
            items[0]["case_id"] = "../escape"
        write(fixture["args"][0], {"cases": items})
    with pytest.raises(ValueError):
        runner.run(*fixture["args"])
    assert not fixture["args"][-1].exists()


def test_registration_failure_remains_case_failure(fixture, monkeypatch):
    def fail(*args, **kwargs):
        raise ValueError("registration lost required anatomy")

    monkeypatch.setattr(runner.pipeline.HybridPatientAtlas, "localize", fail)
    records = runner.run(*fixture["args"])
    assert len(records) == 2
    assert all(r["status"] == "failed" for r in records)
    assert all("lost required anatomy" in r["failure_detail"] for r in records)


def test_replication_snapshot_tamper_during_run(fixture, monkeypatch):
    original = runner.pipeline.run_segmented_case

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        write(fixture["args"][1] / "records.json", [])
        return result

    monkeypatch.setattr(runner.pipeline, "run_segmented_case", changed)
    records = runner.run(*fixture["args"])
    assert all(r["status"] == "failed" for r in records)
    assert all("checksum mismatch" in r["failure_detail"] for r in records)
    assert len(fixture["calls"]) == 1


@pytest.mark.parametrize("value", [2.0, 0.5, float("nan")])
def test_prediction_semantics_even_with_valid_hash(fixture, value):
    path = fixture["args"][1] / "sah_rhuh_001/segmentation.nii.gz"
    data = np.zeros((15, 3, 3), dtype=float)
    data[1, 0, 0] = value
    save_nifti(Volume(data, np.eye(4)), path)
    fixture["records"][0]["output_sha256"] = runner.pipeline.file_sha256(path)
    write(fixture["args"][1] / "records.json", fixture["records"])
    records = runner.run(*fixture["args"])
    assert records[0]["status"] == "failed"
    expected = "nonfinite" if not np.isfinite(value) else "finite binary"
    assert expected in records[0]["failure_detail"]
    assert records[1]["status"] == "completed"


def test_region_missing_from_anatomy_abstains_alone_for_prediction_and_reference(
        fixture, monkeypatch):
    """Per-region availability: the fourth ventricle outside the scan leaves
    13 scored regions for both masks and null ventricular/combined totals."""
    from research.tools import run_estimated_hijdra as estimated

    shape = (15, 3, 3)
    labels = np.broadcast_to(np.arange(15)[:, None, None], shape).copy()
    labels[labels == 14] = 0
    availability = {
        name: {"present": region_id != 14, "voxels": 9 * (region_id != 14),
               "source": "atlas", "fov_coverage": float(region_id != 14)}
        for region_id, name in HIJDRA_LABELS.items()
    }
    availability["fourth_ventricle"]["reason"] = "outside the scan field of view"

    def localize(self, volume, segmentation_labels):
        return LocalizationResult(
            labels, np.eye(4), "mock-patient-anatomy", True,
            {"region_availability": availability},
        )

    monkeypatch.setattr(runner.pipeline.HybridPatientAtlas, "localize", localize)
    records = runner.run(*fixture["args"])
    assert all(record["status"] == "completed" for record in records)
    record = records[0]
    expected_reason = (
        "Region unavailable: Region is absent from the localized anatomy "
        "(outside the scan field of view)."
    )
    output = fixture["args"][-1]
    for name in ("prediction-evidence.json", "reference-evidence.json"):
        proposals = json.loads((output / "cases/sah_rhuh_001" / name).read_text())["proposals"]
        assert proposals["fourth_ventricle"]["grade"] is None
        assert proposals["fourth_ventricle"]["reason"] == expected_reason
        assert proposals["third_ventricle"]["grade"] == 0
    # Reference mask is empty: 13 zero grades, never an imputed fourteenth.
    assert record["reference_mask_provisional_totals"] == {
        "cistern": 0, "ventricle": None, "total": None}
    assert record["provisional_totals"] == {"cistern": None, "ventricle": None, "total": None}
    assert not record["reference_exact14_proposals_available"]
    assert record["localization"]["case_qc_passed"] is True
    assert record["localization"]["region_qc"]["fourth_ventricle"]["valid"] is False

    calls = []

    def fake_estimator(image, blood, territories, proposals, **kwargs):
        calls.append(kwargs)
        return {
            "regions": {name: {"grade": None if name == "fourth_ventricle" else 1,
                               "method": "synthetic", "reason": "test"}
                        for name in HIJDRA_LABELS.values()},
            "totals": {"cistern": 10, "ventricle": None, "total": None},
            "estimated_region_count": 13,
        }

    monkeypatch.setattr(estimated, "estimate_case", fake_estimator)
    report = estimated.run(output, output.parent / "estimates")
    assert report["completed"] == 2 and report["complete_estimated_sums"] == 0
    assert report["available_estimated_regional_grades"] == 26
    assert calls[0]["localization_valid"] is True
    assert calls[0]["region_valid"] == {
        name: name != "fourth_ventricle" for name in HIJDRA_LABELS.values()}
    assert calls[0]["region_reasons"] == {
        "fourth_ventricle":
            "Region is absent from the localized anatomy (outside the scan field of view).",
    }


def test_case_scope_anatomy_fault_withdraws_every_reference_region(fixture, monkeypatch):
    shape = (15, 3, 3)
    labels = np.broadcast_to(np.arange(15)[:, None, None], shape).copy()
    labels[0, 0, 0] = 15  # a label the protocol does not define

    monkeypatch.setattr(
        runner.pipeline.HybridPatientAtlas, "localize",
        lambda self, volume, segmentation_labels: LocalizationResult(
            labels, np.eye(4), "mock-patient-anatomy", True, {}),
    )
    record = runner.run(*fixture["args"])[0]
    assert record["status"] == "completed"
    assert record["localization"]["case_qc_passed"] is False
    assert record["reference_mask_provisional_totals"] == {
        "cistern": None, "ventricle": None, "total": None}
    reference = json.loads(
        (fixture["args"][-1] / "cases/sah_rhuh_001/reference-evidence.json").read_text())
    assert all(row["reason"] == "Localization or measurement QC did not pass."
               for row in reference["proposals"].values())
