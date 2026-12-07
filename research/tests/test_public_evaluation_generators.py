"""The public-evaluation generators run on any machine and feed the runner.

Everything here is synthetic: tiny volumes laid out like the extracted BHSD
and Seg-CQ500 archives, a stand-in atlas and a fake checkpoint. No dataset,
model or network access is needed.
"""
import hashlib
import json
from pathlib import Path
import sys

import nibabel as nib
import numpy as np
import pytest

from autohijdra.segmentation import SegmentationResult
from research.tools import correct_seg_manifest
from research.tools import prepare_public_worker_evaluation as bhsd_tool
from research.tools import prepare_seg_cq500_evaluation as seg_tool
from research.tools import public_evaluation_config as shared
from research.tools import run_public_ct_evaluation as runner

REPOSITORY = Path(__file__).resolve().parents[2]


class StubInference:
    def __init__(self, labels):
        self.labels = labels

    def segment(self, image, *, artifact_directory):
        return SegmentationResult(self.labels.copy(), image.affine, "synthetic", {})


def save(path, data, affine=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    nib.save(nib.Nifti1Image(data, np.eye(4) if affine is None else affine), path)
    return path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def workspace(tmp_path):
    """ROOT with both datasets, an atlas and a model description."""
    root = tmp_path / "work"
    bhsd = root / "datasets/bhsd/extracted/label_192"
    ct = np.full((6, 6, 6), 40, dtype=np.int16)
    sah = np.zeros((6, 6, 6), dtype=np.uint8)
    sah[1:3, 1:3, 1:3] = 4
    sah[4, 4, 4] = 3
    no_sah = np.zeros((6, 6, 6), dtype=np.uint8)
    no_sah[1:3, 1:3, 1:3] = 5
    for name, labels in (("ID_aaaa_ID_0001", sah), ("ID_bbbb_ID_0002", no_sah),
                         ("ID_cccc_ID_0003", sah)):
        save(bhsd / "images" / f"{name}.nii.gz", ct)
        save(bhsd / "ground truths" / f"{name}.nii.gz", labels)
    volumes = root / "datasets/seg_cq500/extracted/Seg-CQ500/data/volumes"
    mask = np.zeros((6, 6, 6), dtype=np.uint8)
    mask[2:4, 2:4, 2:4] = 2          # upstream masks are not always 0/1
    for name in ("CQ500-CT-1", "CQ500-CT-2"):
        save(volumes / name / "CT.nii", ct)
        save(volumes / name / "ICH_mask.nii.gz", mask)
        save(volumes / name / "brain.nii.gz", np.ones((6, 6, 6), dtype=np.uint8))
    atlas = tmp_path / "atlas"
    regions = np.zeros((4, 4, 4), dtype=np.uint8)
    regions.flat[:15] = np.arange(15)
    save(atlas / "template_2mm.nii.gz", np.zeros((4, 4, 4), dtype=np.float32))
    save(atlas / "hijdra_regions_2mm.nii.gz", regions)
    (atlas / "manifest.json").write_text("{}\n")
    results = tmp_path / "nnunet"
    fold = results / "Dataset900_Test/nnUNetTrainer__nnUNetPlans__3d_fullres/fold_0"
    fold.mkdir(parents=True)
    (fold / "checkpoint_best.pth").write_bytes(b"synthetic checkpoint")
    (fold.parent / "plans.json").write_text("{}")
    (fold.parent / "dataset.json").write_text('{"labels": {}}')
    description = tmp_path / "model.json"
    description.write_text(json.dumps({
        "atlas_directory": str(atlas),
        "model": {
            "id": "synthetic-test-model",
            "checkpoint": str(fold / "checkpoint_best.pth"),
            "checkpoint_sha256": sha(fold / "checkpoint_best.pth"),
            "companion_sha256": {"plans.json": sha(fold.parent / "plans.json"),
                                 "dataset.json": sha(fold.parent / "dataset.json")},
            "dataset": "900", "device": "cpu", "threads": 2,
            "executable": "nnUNetv2_predict",
            "extra_args": json.loads(
                (REPOSITORY / "research/examples/public_evaluation_model.example.json")
                .read_text())["model"]["extra_args"],
        },
    }))
    return {"root": root, "model": description, "atlas": atlas, "results": results}


def invoke(monkeypatch, tool, *arguments):
    monkeypatch.setattr(sys, "argv", [tool.__name__, *map(str, arguments)])
    tool.main()


def test_bhsd_generator_writes_a_configuration_the_runner_accepts(workspace, monkeypatch, capsys):
    flags = workspace["root"].parent / "flags.json"
    flags.write_text(json.dumps({"ID_aaaa_ID_0001": ["gantry-tilt", "gantry-tilt", "thin-slice"]}))
    invoke(monkeypatch, bhsd_tool, "--root", workspace["root"], "--model-config",
           workspace["model"], "--expect-bhsd-cases", 3, "--header-policy", "strict",
           "--flag-cases", flags, "--run-name", "mine", "--no-downstream")
    printed = json.loads(capsys.readouterr().out)
    assert printed["bhsd_screened"] == 3 and printed["bhsd_selected"] == 2
    assert printed["flagged_cases"] == 1
    run = workspace["root"] / "artifacts/mine"
    config = json.loads((run / "bhsd-config.json").read_text())
    assert config["geometry"] == {"header_policy": "strict"}
    assert config["output"] == str(run.resolve() / "bhsd-evaluation")
    assert config["model"]["id"] == "synthetic-test-model"
    assert config["model"]["config"]["extra_args"] == [
        "-device", "cpu", "--disable_tta", "-npp", "1", "-nps", "1"]
    assert config["model"]["config"]["environment"] == {
        "nnUNet_results": str(workspace["results"].resolve()),
        "OMP_NUM_THREADS": "2", "MKL_NUM_THREADS": "2",
    }
    assert len(config["model"]["files"]) == 3
    assert config["prediction"]["label_mapping"]["class_names"] == shared.CHARITE_CLASS_NAMES
    manifest = json.loads((run / "bhsd-manifest.json").read_text())["cases"]
    assert [case["case_id"] for case in manifest] == ["ID_aaaa_ID_0001", "ID_cccc_ID_0003"]
    assert manifest[0]["flags"] == ["gantry-tilt", "thin-slice"] and "flags" not in manifest[1]
    assert manifest[0]["label_mapping"]["class_names"] == shared.BHSD_CLASS_NAMES
    eligibility = json.loads((run / "bhsd-eligibility.json").read_text())
    assert eligibility["screened"] == 3 and eligibility["selected"] == 2
    assert [row["eligible"] for row in eligibility["records"]] == [True, False, True]

    # The runner accepts the configuration as written, extra "flags" key included.
    prediction = np.zeros((6, 6, 6), dtype=np.uint8)
    prediction[1:3, 1:3, 1:3] = 1
    summary = runner.run(run / "bhsd-config.json", backend=StubInference(prediction))
    assert summary["denominator"] == summary["completed"] == 2
    records = json.loads((run / "bhsd-evaluation/records.json").read_text())
    assert all(record["status"] == "completed" for record in records)
    assert records[0]["geometry"]["header_policy"] == "strict"
    assert records[0]["class_confusion"]["status"] == "available"
    assert records[0]["class_confusion"]["matched_classes"]["SAH"]["dice"] == 1
    assert summary["class_confusion_by_dataset"]["bhsd"]["cases"] == 2


def test_bhsd_generator_pins_downstream_atlas_and_refuses_a_wrong_count(workspace, monkeypatch):
    with pytest.raises(ValueError, match="expected 192 cases, got 3"):
        invoke(monkeypatch, bhsd_tool, "--root", workspace["root"], "--model-config",
               workspace["model"], "--expect-bhsd-cases", 192)
    invoke(monkeypatch, bhsd_tool, "--root", workspace["root"], "--model-config",
           workspace["model"])
    run = workspace["root"] / "artifacts" / shared.DEFAULT_RUN_NAME
    config = json.loads((run / "bhsd-config.json").read_text())
    assert config["geometry"] == {"header_policy": "auto"}
    downstream = config["downstream"]
    assert downstream["enabled"] and downstream["estimate"]
    assert downstream["atlas_directory"] == str(workspace["atlas"].resolve())
    assert sorted(Path(name).name for name in downstream["atlas_files"]) == [
        "hijdra_regions_2mm.nii.gz", "manifest.json", "template_2mm.nii.gz"]
    assert config["source_files"] == {
        str(REPOSITORY / "research/tools/run_public_ct_evaluation.py"):
            sha(REPOSITORY / "research/tools/run_public_ct_evaluation.py")}


def test_flags_must_name_manifest_cases(workspace, monkeypatch):
    flags = workspace["root"].parent / "flags.json"
    flags.write_text(json.dumps({"ID_bbbb_ID_0002": ["excluded-case"]}))
    with pytest.raises(ValueError, match="not in the manifest"):
        invoke(monkeypatch, bhsd_tool, "--root", workspace["root"], "--model-config",
               workspace["model"], "--flag-cases", flags)


def test_declared_case_header_policy_is_written_to_the_manifest_and_validated(
        workspace, monkeypatch, capsys):
    policies = workspace["root"].parent / "policies.json"
    policies.write_text(json.dumps({"ID_cccc_ID_0003": {
        "header_policy": "qform", "rationale": "qform matches   pixdim and the reference mask"}}))
    invoke(monkeypatch, bhsd_tool, "--root", workspace["root"], "--model-config",
           workspace["model"], "--case-header-policies", policies, "--no-downstream")
    assert json.loads(capsys.readouterr().out)["case_header_policies"] == 1
    run = workspace["root"] / "artifacts" / shared.DEFAULT_RUN_NAME
    first, second = json.loads((run / "bhsd-manifest.json").read_text())["cases"]
    assert "header_policy" not in first
    assert second["header_policy"] == "qform"
    assert second["header_policy_rationale"] == "qform matches pixdim and the reference mask"
    spec, _ = runner._freeze(json.loads((run / "bhsd-config.json").read_text()),
                             {"cases": [first, second]})
    assert spec["geometry"]["header_policy"] == "auto"
    assert list(spec["geometry"]["case_header_policies"]) == ["ID_cccc_ID_0003"]

    for bad, message in (
            ({"ID_bbbb_ID_0002": {"header_policy": "qform", "rationale": "x"}}, "not in the manifest"),
            ({"ID_cccc_ID_0003": {"header_policy": "qform"}}, "header_policy and rationale"),
            ({"ID_cccc_ID_0003": {"header_policy": "best", "rationale": "x"}}, "must be one of"),
            ({"ID_cccc_ID_0003": {"header_policy": "qform", "rationale": " "}}, "rationale"),
    ):
        policies.write_text(json.dumps(bad))
        with pytest.raises(ValueError, match=message):
            invoke(monkeypatch, bhsd_tool, "--root", workspace["root"], "--model-config",
                   workspace["model"], "--case-header-policies", policies, "--no-downstream",
                   "--run-name", "refused")


def test_seg_cq500_generator_runs_and_reruns_without_the_bhsd_configuration(
        workspace, monkeypatch, capsys):
    arguments = ("--root", workspace["root"], "--model-config", workspace["model"],
                 "--expect-pairs", 2, "--header-policy", "qform")
    invoke(monkeypatch, seg_tool, *arguments)
    run = workspace["root"] / "artifacts" / shared.DEFAULT_RUN_NAME
    assert not (run / "bhsd-config.json").exists()
    first = (run / "seg-cq500-manifest.json").read_bytes()
    # Re-running verifies and keeps the harmonized masks instead of failing.
    invoke(monkeypatch, seg_tool, *arguments)
    assert (run / "seg-cq500-manifest.json").read_bytes() == first
    capsys.readouterr()
    config = json.loads((run / "seg-cq500-config.json").read_text())
    assert config["model"]["config"]["extra_args"] == [
        "-device", "cpu", "--disable_tta", "-npp", "1", "-nps", "1"]
    assert config["geometry"] == {"header_policy": "qform"}
    assert config["allow_partial_target_overlap"] is True
    assert config["downstream"] == {"enabled": False, "estimate": False}
    assert config["prediction"]["label_mapping"]["foreground_labels"] == [1, 2, 4, 6]
    assert config["prediction"]["label_mapping"]["class_names"] == shared.CHARITE_CLASS_NAMES
    cases = json.loads(first)["cases"]
    assert [Path(case["image"]).name for case in cases] == ["CT.nii", "CT.nii"]
    harmonized = np.asarray(nib.load(cases[0]["reference"]).dataobj)
    assert harmonized.dtype == np.uint8 and set(np.unique(harmonized)) == {0, 1}
    assert harmonized.sum() == 8

    prediction = np.zeros((6, 6, 6), dtype=np.uint8)
    prediction[2:4, 2:4, 2:4] = 4
    summary = runner.run(run / "seg-cq500-config.json", backend=StubInference(prediction))
    assert summary["denominator"] == summary["completed"] == 2

    # The historical repair tool shares the harmonized directory without colliding.
    invoke(monkeypatch, correct_seg_manifest, "--root", workspace["root"])
    assert json.loads(capsys.readouterr().out) == {"corrected_cases": 2}
    corrected = json.loads((run / "seg-cq500-manifest-corrected.json").read_text())["cases"]
    assert [case["reference_sha256"] for case in corrected] == [
        case["reference_sha256"] for case in cases]


def test_harmonized_reference_with_other_content_is_refused(workspace, tmp_path):
    original = (workspace["root"]
                / "datasets/seg_cq500/extracted/Seg-CQ500/data/volumes/CQ500-CT-1/ICH_mask.nii.gz")
    destination = tmp_path / "harmonized/CQ500-CT-1.nii.gz"
    save(destination, np.ones((6, 6, 6), dtype=np.uint8))
    with pytest.raises(ValueError, match="different content"):
        shared.harmonize_reference(original, destination)


def test_model_description_failures_are_actionable(workspace, tmp_path):
    description = json.loads(workspace["model"].read_text())
    broken = tmp_path / "broken.json"

    description["model"]["checkpoint_sha256"] = "0" * 64
    broken.write_text(json.dumps(description))
    with pytest.raises(ValueError, match="checkpoint SHA-256 mismatch"):
        shared.model_and_atlas(broken)

    description = json.loads(workspace["model"].read_text())
    del description["model"]["companion_sha256"]["plans.json"]
    broken.write_text(json.dumps(description))
    with pytest.raises(ValueError, match="no SHA-256 is pinned for plans.json"):
        shared.model_and_atlas(broken)

    description = json.loads(workspace["model"].read_text())
    description["atlas_directory"] = str(tmp_path / "absent")
    broken.write_text(json.dumps(description))
    with pytest.raises(ValueError, match="atlas at .* is not usable"):
        shared.model_and_atlas(broken)

    # A registered model id without the downloaded checkpoint names the fix.
    broken.write_text(json.dumps({
        "atlas_directory": str(workspace["atlas"]),
        "model": {"nnunet_results": str(tmp_path / "empty-results")},
    }))
    with pytest.raises(ValueError, match="autohijdra models fetch"):
        shared.model_and_atlas(broken)


def test_shipped_example_matches_what_the_generators_read():
    example = json.loads(
        (REPOSITORY / "research/examples/public_evaluation_model.example.json").read_text())
    assert set(example) == {"atlas_directory", "model"}
    assert example["model"]["id"] == "charite-asah-multiclass-3d"
    assert example["model"]["extra_args"] == ["--disable_tta", "-npp", "1", "-nps", "1"]
    # Placeholders only: nothing machine-specific is shipped.
    text = json.dumps(example)
    assert "/Users/" not in text and "/mnt/" not in text and "/home/" not in text
    flags = json.loads(
        (REPOSITORY / "research/examples/flag_cases.example.json").read_text())
    assert all(isinstance(value, list) and value for value in flags.values())


def test_tools_report_one_line_instead_of_a_traceback(tmp_path, capsys):
    def failing():
        raise ValueError("no BHSD images under\n  somewhere")

    with pytest.raises(SystemExit) as stop:
        shared.cli(failing)
    assert stop.value.code == 1
    assert capsys.readouterr().err == "Error: no BHSD images under somewhere\n"
