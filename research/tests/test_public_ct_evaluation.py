"""Synthetic technical contracts; no public downloads or large inference."""

import json
from pathlib import Path

import numpy as np
import pytest

from autohijdra.io import save_nifti
from autohijdra.pipeline import file_sha256
from autohijdra.segmentation import SegmentationResult
from autohijdra.volume import Volume
from research.tools import run_public_ct_evaluation as runner


class StubInference:
    def __init__(self, labels, affine=None):
        self.labels = labels
        self.affine = affine
        self.calls = 0

    def segment(self, image, *, artifact_directory):
        self.calls += 1
        return SegmentationResult(
            self.labels.copy(), image.affine if self.affine is None else self.affine,
            "synthetic-ct-inference", {},
        )


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2))
    return path


def binary_mapping():
    return {"kind": "binary", "allowed_labels": [0, 1], "foreground_labels": [1]}


def setup_run(tmp_path, *, route="nnunet_inference", target="SAH_IVH", count=1):
    source = tmp_path / "frozen-source.txt"
    source.write_text("synthetic source provenance")
    model = tmp_path / "model.bin"
    model.write_bytes(b"synthetic checkpoint")
    blood = np.zeros((4, 4, 4), dtype=np.uint8)
    blood[1:3, 1:3, 1:3] = 1
    cases = []
    for index in range(count):
        image, reference = tmp_path / f"ct-{index}.nii.gz", tmp_path / f"ref-{index}.nii.gz"
        save_nifti(Volume(np.full(blood.shape, 40, dtype=np.int16), np.eye(4)), image)
        save_nifti(Volume(blood, np.eye(4)), reference)
        case = {
            "case_id": f"case-{index}", "dataset_id": "synthetic",
            "image": str(image), "image_sha256": file_sha256(image),
            "reference": str(reference), "reference_sha256": file_sha256(reference),
            "label_mapping": binary_mapping(),
            "reference_semantics": {"target": target, "source": "synthetic annotation contract"},
            "input_domain": "CT_HU", "input_domain_source": "synthetic CT specification",
        }
        if route == "saved_prediction_replay":
            prediction = tmp_path / f"pred-{index}.nii.gz"
            save_nifti(Volume(blood, np.eye(4)), prediction)
            case.update(prediction=str(prediction), prediction_sha256=file_sha256(prediction))
        cases.append(case)
    manifest = write_json(tmp_path / "manifest.json", {"cases": cases})
    config = {
        "route": route, "manifest": str(manifest), "manifest_sha256": file_sha256(manifest),
        "output": str(tmp_path / "evaluation"),
        "source_files": {str(source): file_sha256(source)},
        "model": {"files": {str(model): file_sha256(model)}, "config": {}},
        "prediction": {"semantics": {"target": "SAH_IVH", "source": "frozen model class map"},
                       "label_mapping": binary_mapping()},
        "eligibility": {"description": "All prespecified synthetic cases",
                        "dataset_ids": ["synthetic"], "input_domains": ["CT_HU"],
                        "model_input_domain": "CT_HU"},
    }
    config_path = write_json(tmp_path / "config.json", config)
    return config_path, config, cases, blood


def records(config):
    return json.loads((Path(config["output"]) / "records.json").read_text())


def update_manifest(config_path, config, cases):
    write_json(Path(config["manifest"]), {"cases": cases})
    config["manifest_sha256"] = file_sha256(Path(config["manifest"]))
    write_json(config_path, config)


def test_stub_inference_metrics_and_deterministic_resume(tmp_path):
    path, config, _, blood = setup_run(tmp_path)
    backend = StubInference(blood)
    summary = runner.run(path, backend=backend)
    record = records(config)[0]
    assert summary["denominator"] == summary["ct_only_successes"] == 1
    assert record["segmentation_metrics"]["union"]["dice"] == 1
    assert record["segmentation_metrics"]["union"]["volume_error_ml"] == 0
    assert record["segmentation_metrics"]["subtypes"]["SAH"]["metrics"] is None
    assert record["integrity"] == {"before": "verified", "after": "verified"}
    original = records(config)
    assert runner.run(path, backend=backend) == summary
    assert records(config) == original
    assert backend.calls == 1


def test_corrupted_image_stays_in_attempt_denominator(tmp_path):
    path, config, cases, blood = setup_run(tmp_path, count=2)
    Path(cases[0]["image"]).write_bytes(b"corrupted")
    backend = StubInference(blood)
    summary = runner.run(path, backend=backend)
    assert summary["denominator"] == summary["attempted"] == 2
    assert summary["failed"] == 1
    assert summary["segmentation_completed"] == 1
    assert records(config)[0]["segmentation_metrics"] is None
    assert summary["metrics_by_dataset_target"]["synthetic:SAH_IVH"]["cases_with_metrics"] == 1
    runner.run(path, backend=backend)
    assert backend.calls == 1  # Failed terminal attempts are not automatically retried.


def test_corrupt_reference_never_calls_inference(tmp_path):
    path, config, cases, blood = setup_run(tmp_path)
    Path(cases[0]["reference"]).write_bytes(b"corrupted reference")
    backend = StubInference(blood)
    assert runner.run(path, backend=backend)["failed"] == 1
    assert backend.calls == 0


def test_anatomy_failure_retains_segmentation(tmp_path, monkeypatch):
    path, config, _, blood = setup_run(tmp_path)
    atlas = tmp_path / "atlas"
    atlas.mkdir()
    atlas_manifest = atlas / "manifest.json"
    atlas_manifest.write_text("{}")
    config["downstream"] = {"enabled": True, "atlas_directory": str(atlas),
                            "atlas_files": {str(atlas_manifest): file_sha256(atlas_manifest)}}
    write_json(path, config)

    def fail_anatomy(*args, **kwargs):
        raise RuntimeError("Anatomy localization failed")

    monkeypatch.setattr(runner, "run_segmented_case", fail_anatomy)
    summary = runner.run(path, backend=StubInference(blood))
    record = records(config)[0]
    assert summary["segmentation_completed"] == summary["ct_only_successes"] == 1
    assert summary["downstream_failed"] == 1
    assert record["segmentation_metrics"]["union"]["dice"] == 1
    assert record["downstream"]["status"] == "failed"
    assert Path(record["artifacts"]["segmentation_result"]["path"]).is_file()
    assert summary["strict_complete"] == summary["estimated_complete"] == 0


def test_all_ich_reference_cannot_validate_sah_ivh_prediction(tmp_path):
    path, config, _, blood = setup_run(tmp_path, target="ALL_ICH")
    summary = runner.run(path, backend=StubInference(blood))
    metric = records(config)[0]["segmentation_metrics"]
    assert summary["segmentation_completed"] == 1
    assert metric["status"] == "unavailable"
    assert metric["union"] is None
    assert summary["metrics_by_dataset_target"] == {}


def test_all_ich_against_all_ich_is_valid_but_not_subtype_truth(tmp_path):
    path, config, _, blood = setup_run(tmp_path, target="ALL_ICH")
    config["prediction"]["semantics"]["target"] = "ALL_ICH"
    write_json(path, config)
    summary = runner.run(path, backend=StubInference(blood))
    assert summary["metrics_by_dataset_target"]["synthetic:ALL_ICH"]["cases_with_metrics"] == 1
    assert records(config)[0]["segmentation_metrics"]["subtypes"]["IVH"]["metrics"] is None


def test_imported_reference_is_measurement_only(tmp_path):
    path, config, _, blood = setup_run(tmp_path, route="imported_reference_workflow")
    backend = StubInference(blood)
    summary = runner.run(path, backend=backend)
    assert backend.calls == 0
    assert summary["imported_reference_workflows"] == 1
    assert summary["segmentation_completed"] == summary["ct_only_successes"] == 0
    assert summary["metrics_by_dataset_target"] == {}
    assert records(config)[0]["segmentation_metrics"]["status"] == "not_applicable"
    assert records(config)[0]["reference_measurement"]["blood_volume_ml"] == pytest.approx(.008)


def test_prediction_replay_not_current_ct_only_inference(tmp_path):
    path, config, _, _ = setup_run(tmp_path, route="saved_prediction_replay")
    summary = runner.run(path)
    assert summary["segmentation_completed"] == 1
    assert summary["ct_only_successes"] == 0
    assert records(config)[0]["segmentation_metrics"]["union"]["dice"] == 1


@pytest.mark.parametrize("artifact_name", ["evaluated_prediction", "segmentation_result", "image", "reference"])
def test_resume_verifies_completed_artifact_hashes(tmp_path, artifact_name):
    path, config, _, blood = setup_run(tmp_path)
    runner.run(path, backend=StubInference(blood))
    artifact = records(config)[0]["artifacts"][artifact_name]
    Path(artifact["path"]).write_bytes(b"modified")
    with pytest.raises(ValueError, match="checksum"):
        runner.run(path, backend=StubInference(blood))


def test_resume_verifies_record_hash_and_spec(tmp_path):
    path, config, _, blood = setup_run(tmp_path)
    runner.run(path, backend=StubInference(blood))
    record_path = Path(config["output"]) / "cases" / "case-0" / "record.json"
    record_path.write_text(record_path.read_text() + "\n")
    with pytest.raises(ValueError, match="record checksum"):
        runner.run(path, backend=StubInference(blood))


def test_changed_frozen_config_rejected(tmp_path):
    path, config, _, blood = setup_run(tmp_path)
    runner.run(path, backend=StubInference(blood))
    config["eligibility"]["description"] = "post-hoc selection"
    write_json(path, config)
    with pytest.raises(ValueError, match="specification changed"):
        runner.run(path, backend=StubInference(blood))


@pytest.mark.parametrize("reference_empty,prediction_empty,dice,precision,recall", [
    (True, True, 1, 1, 1),
    (False, True, 0, None, 0),
    (True, False, 0, 0, None),
])
def test_explicit_empty_metrics(reference_empty, prediction_empty, dice, precision, recall):
    reference = np.full((2, 2, 2), not reference_empty, dtype=bool)
    prediction = np.full((2, 2, 2), not prediction_empty, dtype=bool)
    metrics = runner.binary_metrics(reference, prediction, .001)
    assert metrics["dice"] == dice
    assert metrics["precision"] == precision
    assert metrics["recall"] == recall
    assert metrics["relative_volume_error"] is None if reference_empty else True


def test_mismatched_geometry_is_failure_not_clipped(tmp_path):
    path, config, cases, blood = setup_run(tmp_path)
    affine = np.eye(4)
    affine[0, 3] = 2
    save_nifti(Volume(blood, affine), Path(cases[0]["reference"]))
    cases[0]["reference_sha256"] = file_sha256(Path(cases[0]["reference"]))
    update_manifest(path, config, cases)
    backend = StubInference(blood)
    assert runner.run(path, backend=backend)["failed"] == 1
    assert backend.calls == 0
    assert records(config)[0]["segmentation_metrics"] is None


def test_inference_output_geometry_must_match(tmp_path):
    path, config, _, blood = setup_run(tmp_path)
    affine = np.eye(4)
    affine[2, 3] = 3
    summary = runner.run(path, backend=StubInference(blood, affine))
    assert summary["failed"] == 1
    assert summary["ct_only_successes"] == 0


def test_changed_input_during_inference_invalidates_result(tmp_path):
    path, config, cases, blood = setup_run(tmp_path)

    class MutatingInference(StubInference):
        def segment(self, image, *, artifact_directory):
            Path(cases[0]["image"]).write_bytes(b"changed during inference")
            return super().segment(image, artifact_directory=artifact_directory)

    summary = runner.run(path, backend=MutatingInference(blood))
    record = records(config)[0]
    assert summary["failed"] == 1
    assert record["segmentation_metrics"] is None
    assert record["integrity"]["after"] == "failed"


def test_prespecified_distribution_transfer_allowed(tmp_path):
    path, config, cases, blood = setup_run(tmp_path)
    cases[0]["input_domain"] = "CT_WINDOWED"
    config["eligibility"]["input_domains"].append("CT_WINDOWED")
    config["eligibility"]["domain_shift_experiment"] = {
        "enabled": True, "rationale": "Prespecified windowed CT distribution transfer",
    }
    update_manifest(path, config, cases)
    assert runner.run(path, backend=StubInference(blood))["segmentation_completed"] == 1
    assert records(config)[0]["domain_shift"] is True


def test_unprespecified_distribution_transfer_rejected(tmp_path):
    path, config, cases, blood = setup_run(tmp_path)
    cases[0]["input_domain"] = "CT_WINDOWED"
    config["eligibility"]["input_domains"].append("CT_WINDOWED")
    update_manifest(path, config, cases)
    with pytest.raises(ValueError, match="domain-shift"):
        runner.run(path, backend=StubInference(blood))
    assert not Path(config["output"]).exists()


def test_strict_totals_never_zero_impute():
    proposals = {region.value: {"grade": 0, "status": "unvalidated",
                               "ruleset_version": "source-linked-hijdra-v2"} for region in runner.Region}
    proposals[runner.Region.THIRD_VENTRICLE.value]["grade"] = None
    summary = runner._strict_summary(proposals)
    assert summary["totals"] == {"cistern": 0, "ventricle": None, "total": None}
    assert summary["available_region_count"] == 13
    assert summary["complete"] is False


def test_undeclared_labels_fail_not_booleanized(tmp_path):
    path, config, _, blood = setup_run(tmp_path)
    bad = blood.copy()
    bad[0, 0, 0] = 7
    assert runner.run(path, backend=StubInference(bad))["failed"] == 1
    assert records(config)[0]["segmentation_metrics"] is None


def test_subtype_union_mapping_and_metrics(tmp_path):
    path, config, cases, blood = setup_run(tmp_path)
    mapping = {"kind": "subtype_union", "allowed_labels": [0, 1, 2],
               "foreground_labels": [1, 2], "subtypes": {"SAH": [1], "IVH": [2]}}
    blood[2, 2, 2] = 2
    save_nifti(Volume(blood, np.eye(4)), Path(cases[0]["reference"]))
    cases[0]["reference_sha256"] = file_sha256(Path(cases[0]["reference"]))
    cases[0]["label_mapping"] = mapping
    config["prediction"]["label_mapping"] = mapping
    update_manifest(path, config, cases)
    runner.run(path, backend=StubInference(blood))
    metrics = records(config)[0]["segmentation_metrics"]
    assert metrics["subtypes"]["SAH"]["metrics"]["dice"] == 1
    assert metrics["subtypes"]["IVH"]["metrics"]["dice"] == 1


def test_sah_only_cannot_validate_all_ich(tmp_path):
    path, config, _, blood = setup_run(tmp_path, target="ALL_ICH")
    config["prediction"]["semantics"]["target"] = "SAH"
    write_json(path, config)
    runner.run(path, backend=StubInference(blood))
    assert records(config)[0]["segmentation_metrics"]["union"] is None


def setup_partial_run(tmp_path):
    path, config, cases, blood = setup_run(tmp_path, target="ALL_ICH")
    cases[0]["reference_semantics"].update(
        included_classes=["IPH", "IVH", "SAH", "SDH", "EDH"],
        source="Seg-CQ500 paper: binary IPH/IVH/SAH/SDH/EDH; 5/51 scans contain EDH",
    )
    config["allow_partial_target_overlap"] = True
    config["prediction"] = {
        "semantics": {
            "target": "ICH_PARTIAL_COVERAGE", "source": "Official pinned Charite dataset.json",
            "covered_classes": ["SAH", "IVH", "IPH", "SDH"],
            "missing_classes": ["EDH"], "complete_target": False,
        },
        "label_mapping": {
            "kind": "blood_union", "allowed_labels": list(range(7)),
            "foreground_labels": [1, 2, 4, 6],
            "class_names": {"0": "background", "1": "SAH", "2": "IVH",
                            "3": "ventricle", "4": "ICH", "5": "aneurysm", "6": "SDH"},
        },
    }
    update_manifest(path, config, cases)
    prediction = blood.copy()
    prediction[1, 1, 1] = 2
    prediction[1, 1, 2] = 4
    prediction[1, 2, 1] = 6
    # Nonblood anatomy must not enter the evaluated union.
    prediction[0, 0, 0] = 3
    prediction[0, 0, 1] = 5
    return path, config, cases, prediction


def test_partial_transfer_overlap_has_numeric_metrics_and_explicit_boundary(tmp_path):
    path, config, _, prediction = setup_partial_run(tmp_path)
    backend = StubInference(prediction)
    summary = runner.run(path, backend=backend)
    metrics = records(config)[0]["segmentation_metrics"]
    assert metrics["status"] == "available_transfer_overlap"
    assert metrics["union"]["dice"] == 1
    assert metrics["union"]["prediction_voxels"] == 8
    assert metrics["coverage_boundary"]["missing_classes"] == ["EDH"]
    assert metrics["coverage_boundary"]["covered_classes"] == ["IPH", "IVH", "SAH", "SDH"]
    assert metrics["coverage_boundary"]["has_EDH_class"] is False
    assert metrics["coverage_boundary"]["complete_target"] is False
    assert metrics["coverage_boundary"]["all_ich_segmentation_correctness"] is False
    assert all(row["metrics"] is None for row in metrics["subtypes"].values())
    assert summary["metrics_by_dataset_target"] == {}
    assert summary["transfer_overlap_count"] == 1
    group = summary["transfer_overlap_by_dataset_target"]["synthetic:ICH_PARTIAL_COVERAGE"]
    assert group["metrics"]["dice"]["mean"] == 1
    assert runner.run(path, backend=backend) == summary
    assert backend.calls == 1


@pytest.mark.parametrize("section,field", [
    ("semantics", "covered_classes"), ("semantics", "missing_classes"),
    ("semantics", "complete_target"), ("label_mapping", "class_names"),
])
def test_partial_contract_missing_required_metadata_fails(tmp_path, section, field):
    path, config, _, prediction = setup_partial_run(tmp_path)
    del config["prediction"][section][field]
    write_json(path, config)
    with pytest.raises(ValueError):
        runner.run(path, backend=StubInference(prediction))
    assert not Path(config["output"]).exists()


def test_partial_contract_missing_reference_class_metadata_fails(tmp_path):
    path, config, cases, prediction = setup_partial_run(tmp_path)
    del cases[0]["reference_semantics"]["included_classes"]
    update_manifest(path, config, cases)
    with pytest.raises(ValueError, match="included_classes"):
        runner.run(path, backend=StubInference(prediction))


def test_partial_target_without_opt_in_preserves_mismatch_gate(tmp_path):
    path, config, _, prediction = setup_partial_run(tmp_path)
    del config["allow_partial_target_overlap"]
    write_json(path, config)
    summary = runner.run(path, backend=StubInference(prediction))
    assert records(config)[0]["segmentation_metrics"]["status"] == "unavailable"
    assert records(config)[0]["segmentation_metrics"]["union"] is None
    assert summary["transfer_overlap_count"] == 0


def test_opt_in_cannot_make_sah_only_an_all_ich_metric(tmp_path):
    path, config, _, blood = setup_run(tmp_path, target="ALL_ICH")
    config["allow_partial_target_overlap"] = True
    config["prediction"]["semantics"]["target"] = "SAH"
    write_json(path, config)
    with pytest.raises(ValueError, match="Partial overlap opt-in"):
        runner.run(path, backend=StubInference(blood))


@pytest.mark.parametrize("target", ["ALL_ICH", "ICH_PARTIAL_COVERAGE"])
def test_ich_union_never_enters_downstream_hijdra(tmp_path, monkeypatch, target):
    path, config, cases, prediction = setup_partial_run(tmp_path)
    if target == "ALL_ICH":
        config["allow_partial_target_overlap"] = False
        config["prediction"]["semantics"]["target"] = target
    atlas = tmp_path / "atlas"
    atlas.mkdir()
    atlas_file = atlas / "manifest.json"
    atlas_file.write_text("{}")
    config["downstream"] = {
        "enabled": True, "atlas_directory": str(atlas),
        "atlas_files": {str(atlas_file): file_sha256(atlas_file)}, "estimate": True,
    }
    write_json(path, config)

    def forbidden(*args, **kwargs):
        pytest.fail("ICH union must never be passed to Hijdra scoring")

    monkeypatch.setattr(runner, "run_segmented_case", forbidden)
    summary = runner.run(path, backend=StubInference(prediction))
    assert records(config)[0]["downstream"]["status"] == "unavailable"
    assert summary["strict_complete"] == summary["estimated_complete"] == 0


def test_blood_union_rejects_wrong_foreground_class_map(tmp_path):
    path, config, _, prediction = setup_partial_run(tmp_path)
    config["prediction"]["label_mapping"]["foreground_labels"] = [1, 2, 3, 4, 6]
    write_json(path, config)
    with pytest.raises(ValueError, match="foreground"):
        runner.run(path, backend=StubInference(prediction))


def test_partial_overlap_keeps_full_reference_including_uncovered_blood(tmp_path):
    path, config, cases, prediction = setup_partial_run(tmp_path)
    reference = (prediction == 1) | (prediction == 2) | (prediction == 4) | (prediction == 6)
    reference[3, 3, 3] = True  # Binary truth has no way to isolate its EDH voxels.
    save_nifti(Volume(reference.astype(np.uint8), np.eye(4)), Path(cases[0]["reference"]))
    cases[0]["reference_sha256"] = file_sha256(Path(cases[0]["reference"]))
    update_manifest(path, config, cases)
    runner.run(path, backend=StubInference(prediction))
    metrics = records(config)[0]["segmentation_metrics"]
    assert metrics["union"]["reference_voxels"] == 9
    assert metrics["union"]["dice"] == pytest.approx(16 / 17)
    assert metrics["union"]["recall"] == pytest.approx(8 / 9)
