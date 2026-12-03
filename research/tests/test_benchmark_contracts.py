from copy import deepcopy

import numpy as np
import pytest

from research.tools.benchmark_contracts import reference_blood_mask, validate_case_contract


def case():
    return {
        "input_domain": "clinical_ncct_hu",
        "input_domain_source": "https://example.test/dataset",
        "reference": "mask.nii.gz",
        "reference_semantics": {
            "target": "SAH_IVH",
            "source": "https://github.com/White65534/BHSD/blob/main/dataset.json",
            "allowed_labels": [0, 1, 2, 3, 4, 5],
            "foreground_labels": [3, 4],
        },
    }


def test_accepts_declared_compatible_domain():
    validate_case_contract(case(), {"input_domain": "clinical_ncct_hu"})


@pytest.mark.parametrize("domain", [None, "", "skull_stripped_normalized_template"])
def test_rejects_missing_or_incompatible_domain(domain):
    item = case()
    item["input_domain"] = domain
    with pytest.raises(ValueError):
        validate_case_contract(item, {"input_domain": "clinical_ncct_hu"})


@pytest.mark.parametrize(
    "field,value",
    [
        ("target", "all_hemorrhage"),
        ("source", ""),
        ("foreground_labels", [0, 3]),
        ("foreground_labels", [9]),
        ("foreground_labels", [True]),
        ("allowed_labels", []),
    ],
)
def test_rejects_ambiguous_reference_semantics(field, value):
    item = deepcopy(case())
    item["reference_semantics"][field] = value
    with pytest.raises(ValueError):
        validate_case_contract(item, {"input_domain": "clinical_ncct_hu"})


def test_bhsd_reference_mapping_excludes_other_hemorrhage_types():
    data = np.arange(6).reshape(1, 2, 3)
    mask = reference_blood_mask(data, case()["reference_semantics"])
    assert data[mask].tolist() == [3, 4]


@pytest.mark.parametrize("value", [6, 1.5, np.nan, np.inf])
def test_rejects_invalid_reference_label_values(value):
    with pytest.raises(ValueError):
        reference_blood_mask(np.array([[[value]]]), case()["reference_semantics"])


def test_incompatible_cohort_never_invokes_backend(tmp_path, monkeypatch):
    from research.tools import run_ct_only_benchmark as runner

    item = case()
    item["input_domain"] = "skull_stripped_normalized_template"

    def forbidden(*args, **kwargs):
        pytest.fail("incompatible input reached inference")

    monkeypatch.setattr(runner, "backend_from", forbidden)
    with pytest.raises(ValueError, match="incompatible input domains"):
        runner.run_case(item, {"model": {"input_domain": "clinical_ncct_hu"}}, tmp_path)
    assert not list(tmp_path.iterdir())


def test_failure_after_pipeline_completion_is_not_recorded_as_success(tmp_path, monkeypatch):
    from research.tools import run_ct_only_benchmark as runner

    image = tmp_path / "image.nii.gz"
    image.write_bytes(b"mock-input")
    item = {
        **case(), "case_id": "test", "cohort": "synthetic",
        "image": str(image), "image_sha256": runner.file_sha256(image),
        "reference": None,
    }
    config = {
        "benchmark_id": "test", "source_sha256": "source",
        "software_version": "test", "anatomy_version": "atlas",
        "ruleset_version": "rules", "atlas_directory": str(tmp_path),
        "model": {
            "input_domain": "clinical_ncct_hu", "id": "test",
            "checkpoint_sha256": "checkpoint",
        },
    }
    evidence = {
        "artifacts": {"segmentation": {"path": str(image)}},
        "localization": {"method": "wrong-atlas"},
        "dependencies": {"scorer": "rules"},
    }
    monkeypatch.setattr(runner, "backend_from", lambda _: object())
    monkeypatch.setattr(runner, "run_local_model_case", lambda *a, **k: (None, evidence))
    monkeypatch.setattr(runner, "verify_evidence_artifacts", lambda _: None)
    monkeypatch.setattr(runner, "load_nifti", lambda _: None)
    monkeypatch.setattr(runner, "_regional_rows", lambda _: [])
    record = runner.run_case(item, config, tmp_path / "output")
    assert record["status"] == "failed"
    assert "anatomy version" in record["failure_detail"]
