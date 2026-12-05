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


# --- Geometry contract: header policy, physical grid matching, tilt ---------


def spec(config):
    return json.loads((Path(config["output"]) / "run_spec.json").read_text())


def rewrite_case(path, config, cases, *, image=None, reference=None):
    """Replace a case's files (nibabel images) and re-pin their checksums."""
    import nibabel as nib

    for key, value in (("image", image), ("reference", reference)):
        if value is not None:
            nib.save(value, cases[0][key])
            cases[0][key + "_sha256"] = file_sha256(Path(cases[0][key]))
    update_manifest(path, config, cases)


def tilted_images(blood, *, reference_affine=None):
    """A gantry-tilted CT as public datasets store it: sheared sform plus the
    shear-stripped qform. The reference mask defaults to float32 rounding."""
    import nibabel as nib

    affine = np.eye(4)
    affine[:3, :3] = np.array([[-0.4648, 0, 0], [0, 0.4603, 0.0647], [0, 0, 0.6312]]).T
    affine[:3, 3] = (311.7137, -287.4409, -1012.3381)
    rounded = affine.astype(np.float32).astype(np.float64)
    images = []
    for data, stored in ((np.full(blood.shape, 40, dtype=np.int16), affine),
                         (blood, rounded if reference_affine is None else reference_affine)):
        image = nib.Nifti1Image(data, stored)
        image.set_sform(stored, code=1)
        image.set_qform(stored, code=1, strip_shears=True)
        images.append(image)
    return affine, images[0], images[1]


def test_geometry_contract_is_frozen_and_recorded(tmp_path):
    path, config, _, blood = setup_run(tmp_path)
    runner.run(path, backend=StubInference(blood))
    assert "geometry" not in config  # the default is resolved, not required
    assert spec(config)["geometry"] == {
        "header_policy": "auto", "case_header_policies": {},
        "header_agreement_voxel_fraction": 0.01,
        "grid_match_voxel_fraction": 0.01, "affine_atol": 1e-5,
    }
    geometry = records(config)[0]["geometry"]
    assert geometry["status"] == "matched" and geometry["reference_clipped"] is False
    assert geometry["header_policy"] == "auto"
    assert geometry["affine_atol"] == 1e-5 and geometry["grid_match_voxel_fraction"] == 0.01
    assert geometry["shape"] == [4, 4, 4]
    assert geometry["grid"]["grid_kind"] == "axis_aligned"
    assert geometry["grid"]["shear_angle_degrees"] == 0
    for key in ("reference_grid", "prediction_grid"):
        assert geometry[key]["matched"] is True
        assert geometry[key]["displacement_mm"] == 0
        assert geometry[key]["tolerance_mm"] == pytest.approx(0.01)
    for key in ("image_header", "reference_header"):
        assert geometry[key]["conflict"] is False
        assert geometry[key]["resolution"] == "sform"
        assert geometry[key]["grid_kind"] == "axis_aligned"
    assert geometry["geometry_normalization"] is None  # the stub reports none
    saved = json.loads(Path(
        records(config)[0]["artifacts"]["segmentation_result"]["path"]).read_text())
    assert saved["geometry"] == geometry


def test_tilted_ct_with_float_rounded_reference_is_evaluated_on_its_native_grid(tmp_path):
    path, config, cases, blood = setup_run(tmp_path)
    affine, image, reference = tilted_images(blood)
    rewrite_case(path, config, cases, image=image, reference=reference)

    class TiltAwareInference(StubInference):
        def segment(self, image, *, artifact_directory):
            result = super().segment(image, artifact_directory=artifact_directory)
            return SegmentationResult(
                result.labels, result.affine, result.backend,
                {"geometry_normalization": {"mode": "resampled", "grid_kind": "sheared"}},
            )

    summary = runner.run(path, backend=TiltAwareInference(blood))
    record = records(config)[0]
    assert summary["completed"] == summary["ct_only_successes"] == 1, record
    geometry = record["geometry"]
    assert geometry["status"] == "matched"
    assert geometry["grid"]["grid_kind"] == "sheared"
    assert geometry["grid"]["shear_angle_degrees"] == pytest.approx(8.0, abs=0.05)
    np.testing.assert_allclose(geometry["affine"], affine, atol=1e-4)
    header = geometry["image_header"]
    assert header["conflict"] is True and header["conflict_explained_by_shear"] is True
    assert header["resolution"] == "sform" and header["qform_code"] == header["sform_code"] == 1
    assert header["conflict_displacement_mm"] > header["conflict_tolerance_mm"]
    assert geometry["reference_header"]["resolution"] == "sform"
    # The reference affine was rounded to float32 by another tool: a measured,
    # nonzero displacement far inside the tolerance of 1 percent of a voxel.
    match = geometry["reference_grid"]
    assert match["matched"] is True
    assert 0 <= match["displacement_mm"] < match["tolerance_mm"]
    assert match["tolerance_mm"] == pytest.approx(0.01 * 0.4648, rel=1e-3)
    assert geometry["geometry_normalization"] == {"mode": "resampled", "grid_kind": "sheared"}
    union = record["segmentation_metrics"]["union"]
    assert union["dice"] == 1
    # Volumes use the true voxel volume of the sheared grid.
    voxel_ml = 0.4648 * 0.4603 * 0.6312 / 1000
    assert union["reference_volume_ml"] == pytest.approx(8 * voxel_ml, rel=1e-4)


def test_reference_saved_through_a_quaternion_is_evaluated_on_the_tilted_image_grid(tmp_path):
    """Seg-CQ500 pattern: the reference header lost the shear of its image.

    Both headers describe one voxel array, so the case is evaluated voxel for
    voxel on the image grid and the rule that matched the grids is recorded.
    """
    import nibabel as nib

    from autohijdra.geometry import quaternion_approximation

    path, config, cases, blood = setup_run(tmp_path)
    affine, image, _ = tilted_images(blood)
    stored = quaternion_approximation(affine)
    reference = nib.Nifti1Image(blood, stored)
    reference.set_sform(stored, code=1)
    reference.set_qform(stored, code=2)
    rewrite_case(path, config, cases, image=image, reference=reference)
    summary = runner.run(path, backend=StubInference(blood))
    record = records(config)[0]
    assert summary["completed"] == 1, record
    match = record["geometry"]["reference_grid"]
    assert match["matched"] is True
    assert match["basis"] == "quaternion_storage_of_sheared_grid"
    assert match["displacement_mm"] > match["tolerance_mm"]
    assert record["geometry"]["grid"]["grid_kind"] == "sheared"
    assert record["geometry"]["reference_header"]["grid_kind"] == "oblique"
    assert record["segmentation_metrics"]["union"]["dice"] == 1


def test_reference_off_the_image_grid_fails_with_its_measured_displacement(tmp_path):
    path, config, cases, blood = setup_run(tmp_path)
    shifted = np.eye(4)
    shifted[1, 3] = 0.5
    save_nifti(Volume(blood, shifted), Path(cases[0]["reference"]))
    cases[0]["reference_sha256"] = file_sha256(Path(cases[0]["reference"]))
    update_manifest(path, config, cases)
    backend = StubInference(blood)
    assert runner.run(path, backend=backend)["failed"] == 1
    assert backend.calls == 0
    record = records(config)[0]
    assert record["segmentation_metrics"] is None
    assert record["geometry"]["status"] == "reference_grid_mismatch"
    assert record["geometry"]["reference_grid"] == {
        "matched": False, "displacement_mm": 0.5, "tolerance_mm": 0.01,
        "reason": "corner displacement 0.5 mm exceeds tolerance 0.01 mm",
        "basis": None,
    }
    assert "corner displacement 0.5 mm exceeds tolerance 0.01 mm" in record["failure_detail"]
    assert record["geometry"]["reference_clipped"] is False


def test_prediction_off_the_image_grid_records_its_displacement(tmp_path):
    path, config, _, blood = setup_run(tmp_path)
    affine = np.eye(4)
    affine[2, 3] = 3
    assert runner.run(path, backend=StubInference(blood, affine))["failed"] == 1
    geometry = records(config)[0]["geometry"]
    assert geometry["status"] == "prediction_grid_mismatch"
    assert geometry["reference_grid"]["matched"] is True
    assert geometry["prediction_grid"]["matched"] is False
    assert geometry["prediction_grid"]["displacement_mm"] == pytest.approx(3.0)


def conflicting_image(blood):
    """qform and sform that differ by a 5 mm translation: not shear."""
    import nibabel as nib

    sform = np.eye(4)
    qform = np.eye(4)
    qform[0, 3] = 5.0
    image = nib.Nifti1Image(np.full(blood.shape, 40, dtype=np.int16), sform)
    image.set_sform(sform, code=1)
    image.set_qform(qform, code=1)
    return image


def test_unexplained_header_conflict_fails_and_records_the_conflict(tmp_path, monkeypatch):
    path, config, cases, blood = setup_run(tmp_path)
    rewrite_case(path, config, cases, image=conflicting_image(blood))
    # The environment variable must not change the geometry of a frozen run.
    monkeypatch.setenv("AUTOHIJDRA_NIFTI_HEADER_POLICY", "sform")
    backend = StubInference(blood)
    assert runner.run(path, backend=backend)["failed"] == 1
    assert backend.calls == 0
    record = records(config)[0]
    assert record["failure_detail"].startswith("conflicting NIfTI qform and sform")
    header = record["geometry"]["image_header"]
    assert record["geometry"]["status"] == "not_established"
    assert header["header_policy"] == "auto" and header["resolution"] == "unresolved"
    assert header["conflict"] is True and header["conflict_explained_by_shear"] is False
    assert header["conflict_displacement_mm"] == pytest.approx(5.0)
    assert record["geometry"]["reference_header"]["conflict"] is False


def test_configured_header_policy_is_frozen_and_used(tmp_path, monkeypatch):
    path, config, cases, blood = setup_run(tmp_path)
    rewrite_case(path, config, cases, image=conflicting_image(blood))
    config["geometry"] = {"header_policy": "sform"}
    write_json(path, config)
    monkeypatch.setenv("AUTOHIJDRA_NIFTI_HEADER_POLICY", "strict")
    summary = runner.run(path, backend=StubInference(blood))
    assert summary["completed"] == 1
    assert spec(config)["geometry"]["header_policy"] == "sform"
    assert spec(config)["config"]["geometry"] == {"header_policy": "sform"}
    geometry = records(config)[0]["geometry"]
    assert geometry["header_policy"] == "sform"
    assert geometry["image_header"]["resolution"] == "sform"
    assert geometry["image_header"]["conflict"] is True
    assert geometry["affine"] == np.eye(4).tolist()
    # A different policy is a different frozen specification.
    config["geometry"] = {"header_policy": "qform"}
    write_json(path, config)
    with pytest.raises(ValueError, match="specification changed"):
        runner.run(path, backend=StubInference(blood))


def test_one_case_can_declare_its_own_header_policy_with_a_rationale(tmp_path):
    """Only the declared case is read under qform; the run stays on ``auto``."""
    path, config, cases, blood = setup_run(tmp_path, count=2)
    import nibabel as nib

    nib.save(conflicting_image(blood), cases[0]["image"])
    reference = nib.Nifti1Image(blood, conflicting_image(blood).get_qform())
    nib.save(reference, cases[0]["reference"])
    for key in ("image", "reference"):
        cases[0][key + "_sha256"] = file_sha256(Path(cases[0][key]))
    cases[0].update(header_policy="qform",
                    header_policy_rationale="qform matches pixdim and the reference mask")
    update_manifest(path, config, cases)
    summary = runner.run(path, backend=StubInference(blood))
    assert summary["completed"] == 2
    first, second = (record["geometry"] for record in records(config))
    assert (first["header_policy"], first["header_policy_declared_for"]) == ("qform", "case")
    assert first["image_header"]["resolution"] == "qform" and first["affine"][0][3] == 5.0
    assert (second["header_policy"], second["header_policy_declared_for"]) == ("auto", "run")
    frozen = spec(config)["geometry"]
    assert frozen["header_policy"] == "auto"
    assert frozen["case_header_policies"] == {"case-0": {
        "header_policy": "qform",
        "rationale": "qform matches pixdim and the reference mask"}}


@pytest.mark.parametrize("fields", [
    {"header_policy": "qform"}, {"header_policy": "qform", "header_policy_rationale": " "},
    {"header_policy": "nearest", "header_policy_rationale": "why"},
    {"header_policy_rationale": "why"},
])
def test_case_header_policy_must_be_valid_and_explained(tmp_path, fields):
    path, config, cases, blood = setup_run(tmp_path)
    cases[0].update(fields)
    update_manifest(path, config, cases)
    with pytest.raises(ValueError, match="header_policy"):
        runner.run(path, backend=StubInference(blood))
    assert not Path(config["output"]).exists()


def test_ct_outside_hounsfield_units_fails_before_inference_and_stays_counted(tmp_path):
    path, config, cases, blood = setup_run(tmp_path, count=2)
    save_nifti(Volume(np.full(blood.shape, 1064, dtype=np.int16), np.eye(4)),
               Path(cases[0]["image"]))
    cases[0]["image_sha256"] = file_sha256(Path(cases[0]["image"]))
    update_manifest(path, config, cases)
    backend = StubInference(blood)
    summary = runner.run(path, backend=backend)
    assert (summary["denominator"], summary["failed"], summary["completed"]) == (2, 1, 1)
    assert backend.calls == 1
    failed, passed = records(config)
    assert failed["failure_code"] == "PipelineFailure"
    assert "not in Hounsfield units" in failed["failure_detail"]
    assert failed["input_qc"][0]["passed"] is False
    assert failed["input_qc"][0]["details"]["central_third_median"] == 1064
    assert failed["segmentation_metrics"] is None
    assert passed["input_qc"][0]["passed"] is True


@pytest.mark.parametrize("geometry", [
    {"header_policy": "nearest"}, {"header_policy": None}, {"policy": "auto"}, "auto",
])
def test_invalid_geometry_configuration_is_rejected_before_any_output(tmp_path, geometry):
    path, config, _, blood = setup_run(tmp_path)
    config["geometry"] = geometry
    write_json(path, config)
    with pytest.raises(ValueError, match="geometry"):
        runner.run(path, backend=StubInference(blood))
    assert not Path(config["output"]).exists()


def test_region_outside_the_scan_abstains_alone_in_downstream_estimates(tmp_path, monkeypatch):
    """Per-region availability reaches the runner: one missing region leaves
    13 scored regions and null ventricular/combined totals, not a failed case."""
    import SimpleITK as sitk
    from autohijdra.anatomy import HybridPatientAtlas

    monkeypatch.setattr(HybridPatientAtlas, "_register", classmethod(
        lambda cls, *args: (sitk.Transform(3, sitk.sitkIdentity), {"stages": ("test-identity",)})))
    path, config, cases, _ = setup_run(tmp_path)
    shape = (65, 24, 24)  # the atlas spans 70 voxels: region 14 is outside
    save_nifti(Volume(np.full(shape, 40, dtype=np.int16), np.eye(4)), Path(cases[0]["image"]))
    save_nifti(Volume(np.zeros(shape, dtype=np.uint8), np.eye(4)), Path(cases[0]["reference"]))
    for key in ("image", "reference"):
        cases[0][key + "_sha256"] = file_sha256(Path(cases[0][key]))
    atlas = tmp_path / "atlas"
    labels = np.zeros((70, 24, 24), dtype=np.uint8)
    for region_id, indices in enumerate(np.array_split(np.arange(70), 14), start=1):
        labels[indices] = region_id
    save_nifti(Volume(np.zeros(labels.shape, dtype=np.float32), np.eye(4)),
               atlas / "template_2mm.nii.gz")
    save_nifti(Volume(labels, np.eye(4)), atlas / "hijdra_regions_2mm.nii.gz")
    config["downstream"] = {
        "enabled": True, "estimate": True, "atlas_directory": str(atlas),
        "atlas_files": {str(p): file_sha256(p) for p in sorted(atlas.iterdir())},
    }
    update_manifest(path, config, cases)

    summary = runner.run(path, backend=StubInference(np.zeros(shape, dtype=np.uint8)))
    downstream = records(config)[0]["downstream"]
    assert downstream["status"] == "completed", downstream
    assert downstream["strict"]["available_region_count"] == 13
    assert downstream["strict"]["totals"] == {"cistern": 0, "ventricle": None, "total": None}
    assert downstream["region_qc"]["fourth_ventricle"]["valid"] is False
    assert sum(row["valid"] for row in downstream["region_qc"].values()) == 13
    assert downstream["region_availability"]["fourth_ventricle"]["reason"] == (
        "outside the scan field of view")
    estimates = downstream["estimates"]
    assert estimates["available_region_count"] == 13 and estimates["complete"] is False
    assert estimates["result"]["totals"] == {"cistern": 0, "ventricle": None, "total": None}
    assert estimates["result"]["regions"]["fourth_ventricle"]["reason"] == (
        "Region is absent from the localized anatomy (outside the scan field of view).")
    assert estimates["result"]["version"] == "hybrid-estimated-hijdra-research-v2"
    assert summary["strict_complete"] == summary["estimated_complete"] == 0
    evidence = json.loads(Path(records(config)[0]["artifacts"]["evidence"]["path"]).read_text())
    assert evidence["geometry"]["header_policy"] == "auto"
    assert evidence["geometry"]["image_header"]["resolution"] == "sform"


BHSD_NAMES = {"0": "background", "1": "EDH", "2": "IPH", "3": "IVH", "4": "SAH", "5": "SDH"}
CHARITE_NAMES = {"0": "background", "1": "SAH", "2": "IVH", "3": "ventricle",
                 "4": "ICH", "5": "aneurysm", "6": "SDH"}


def setup_mixed_haemorrhage_run(tmp_path, *, name_reference=True, name_prediction=True):
    """BHSD-style five-class reference scored against the seven-label model."""
    path, config, cases, _ = setup_run(tmp_path)
    reference = np.zeros((4, 4, 4), dtype=np.uint8)
    reference[0, 0, :] = 4          # SAH, 4 voxels
    reference[1, 0, :2] = 3         # IVH, 2 voxels
    reference[2, 0, :] = 2          # IPH, 4 voxels
    reference[3, 0, :2] = 1         # EDH, 2 voxels
    prediction = np.zeros((4, 4, 4), dtype=np.uint8)
    prediction[0, 0, :2] = 1        # SAH on SAH
    prediction[0, 1, :2] = 1        # SAH on background
    prediction[1, 0, :2] = 2        # IVH on IVH
    prediction[2, 0, :3] = 4        # ICH on IPH
    prediction[2, 0, 3] = 1         # SAH on IPH
    prediction[3, 3, :] = 3         # ventricle on background
    save_nifti(Volume(reference, np.eye(4)), Path(cases[0]["reference"]))
    cases[0]["reference_sha256"] = file_sha256(Path(cases[0]["reference"]))
    cases[0]["label_mapping"] = {
        "kind": "subtype_union", "allowed_labels": list(range(6)), "foreground_labels": [3, 4],
        "subtypes": {"SAH": [4], "IVH": [3]},
        **({"class_names": BHSD_NAMES} if name_reference else {}),
    }
    config["prediction"]["label_mapping"] = {
        "kind": "subtype_union", "allowed_labels": list(range(7)), "foreground_labels": [1, 2],
        "subtypes": {"SAH": [1], "IVH": [2]},
        **({"class_names": CHARITE_NAMES} if name_prediction else {}),
    }
    update_manifest(path, config, cases)
    return path, config, prediction


def test_class_confusion_reports_where_predicted_classes_fall(tmp_path):
    path, config, prediction = setup_mixed_haemorrhage_run(tmp_path)
    summary = runner.run(path, backend=StubInference(prediction))
    record = records(config)[0]
    # The prespecified target metric is unchanged by the descriptive block.
    union = record["segmentation_metrics"]["union"]
    assert union["reference_voxels"] == 6 and union["prediction_voxels"] == 7
    assert union["dice"] == pytest.approx(2 * 4 / 13)
    block = record["class_confusion"]
    assert block["status"] == "available"
    assert block["predicted_classes"] == list(CHARITE_NAMES.values())
    assert block["reference_classes"] == list(BHSD_NAMES.values())
    counts = np.array(block["voxel_counts_rows_predicted_columns_reference"])
    assert counts.shape == (7, 6) and counts.sum() == 64
    assert counts[1].tolist() == [2, 0, 1, 0, 2, 0]      # predicted SAH
    assert counts[2].tolist() == [0, 0, 0, 2, 0, 0]      # predicted IVH
    assert counts[3].tolist() == [4, 0, 0, 0, 0, 0]      # predicted ventricle
    assert counts[4].tolist() == [0, 0, 3, 0, 0, 0]      # predicted ICH on reference IPH
    assert counts[0, 1] == 2 and counts[0, 4] == 2       # missed EDH and SAH
    matched = block["matched_classes"]
    assert sorted(matched) == ["IPH", "IVH", "SAH", "SDH"]
    assert matched["SAH"]["dice"] == pytest.approx(2 * 2 / (4 + 5))
    assert matched["IVH"]["dice"] == 1 and matched["IPH"]["dice"] == pytest.approx(6 / 7)
    assert matched["SDH"]["dice"] == 1 and matched["SDH"]["reference_empty"] is True
    assert block["reference_only_classes"] == ["EDH"] and block["prediction_only_classes"] == []
    blood = block["all_blood"]
    assert blood["reference_voxels"] == 12 and blood["prediction_voxels"] == 10
    assert blood["dice"] == pytest.approx(2 * 8 / 22)
    saved = json.loads(Path(record["artifacts"]["segmentation_result"]["path"]).read_text())
    assert saved["class_confusion"] == block
    group = summary["class_confusion_by_dataset"]["synthetic"]
    assert group["cases"] == 1
    assert group["voxel_counts_rows_predicted_columns_reference"] == counts.tolist()
    # Classes absent from the reference do not enter the per-case overlap summary.
    assert sorted(group["dice_over_cases_with_reference_class"]) == [
        "IPH", "IVH", "SAH", "all_blood"]
    assert group["dice_over_cases_with_reference_class"]["SAH"] == {
        "cases": 1, "mean": pytest.approx(4 / 9), "median": pytest.approx(4 / 9)}


@pytest.mark.parametrize("named", [(True, False), (False, True), (False, False)])
def test_class_confusion_needs_documented_names_on_both_label_sets(tmp_path, named):
    path, config, prediction = setup_mixed_haemorrhage_run(
        tmp_path, name_reference=named[0], name_prediction=named[1])
    summary = runner.run(path, backend=StubInference(prediction))
    assert records(config)[0]["class_confusion"] == {
        "status": "unavailable", "reason": "class_names_not_documented"}
    assert summary["class_confusion_by_dataset"] == {}
    assert summary["completed"] == 1


def test_class_names_must_name_every_allowed_label(tmp_path):
    path, config, prediction = setup_mixed_haemorrhage_run(tmp_path)
    del config["prediction"]["label_mapping"]["class_names"]["6"]
    write_json(path, config)
    with pytest.raises(ValueError, match="class_names must name every allowed label"):
        runner.run(path, backend=StubInference(prediction))


def test_ventricle_evidence_comes_from_documented_class_names_only():
    model = {"allowed_labels": [0, 1, 2, 3, 4, 5, 6], "class_names": {
        "0": "background", "1": "SAH", "2": "IVH", "3": "ventricle", "4": "ICH",
        "5": "aneurysm", "6": "SDH"}}
    reference = {"allowed_labels": [0, 1, 2, 3, 4, 5], "class_names": {
        "0": "background", "1": "EDH", "2": "IPH", "3": "IVH", "4": "SAH", "5": "SDH"}}
    assert runner._ventricle_labels(model) == (2, 3)
    # In this convention 2 is intraparenchymal blood and must not be read as IVH.
    assert runner._ventricle_labels(reference) == (3,)
    assert runner._ventricle_labels({"allowed_labels": [0, 1, 2, 3]}) == ()


def test_rejected_registration_keeps_its_measurements_in_the_record(tmp_path, monkeypatch):
    from autohijdra.anatomy.localization import RegistrationRejected

    def rejected(*args, **kwargs):
        raise RegistrationRejected(
            "registration rejected as anatomically implausible: scale",
            {"transform": {"scale_singular_values": (1.0, 1.1, np.float64(1.79))},
             "plausibility": {"passed": False, "reasons": ("scale",)}})

    monkeypatch.setattr(runner, "run_segmented_case", rejected)
    image = Volume(np.zeros((4, 4, 4), dtype=np.float32), np.eye(4))
    segmentation = SegmentationResult(
        np.zeros((4, 4, 4), dtype=np.uint8), np.eye(4), "test",
        {"available_labels": (0, 1), "foreground_labels": (1,)})
    config = {"route": "nnunet_inference", "_header_policy": "auto", "_spec_sha256": "s" * 64,
              "downstream": {"enabled": True, "atlas_directory": str(tmp_path)},
              "prediction": {"semantics": {"target": "SAH_IVH"}}}
    result = runner._downstream(image, segmentation, config, {"case_id": "a"}, tmp_path, {})
    assert result["status"] == "failed" and result["failure_code"] == "RegistrationRejected"
    assert result["registration"] == {
        "transform": {"scale_singular_values": [1.0, 1.1, 1.79]},
        "plausibility": {"passed": False, "reasons": ["scale"]}}
    json.dumps(result)
