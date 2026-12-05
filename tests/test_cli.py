"""The command line, end to end, on synthetic data only.

No patient data, model weights, atlas download or network is used: the
synthetic demo supplies a CT, a blood mask and a stand-in atlas, and the
nnU-Net executable is a small script.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

import nibabel as nib
import numpy as np
import pytest
from typer.testing import CliRunner

from autohijdra import __version__
from autohijdra.application import assets
from autohijdra.cli import app, default_case_id
from autohijdra.domain import Region
from autohijdra.export import verify_bundle

REGIONS = [region.value for region in Region]
CISTERNS = [name for name in REGIONS if "ventricle" not in name]


def invoke(*arguments, **kwargs):
    return CliRunner().invoke(app, [str(argument) for argument in arguments], **kwargs)


def ok(*arguments, **kwargs):
    result = invoke(*arguments, **kwargs)
    assert result.exit_code == 0, result.output
    return result


@pytest.fixture(autouse=True)
def isolated_user_settings(tmp_path, monkeypatch):
    """Nothing on this machine (atlas, models, debug switch) leaks into a test."""
    for name in (assets.ATLAS_ENVIRONMENT_VARIABLE, assets.MODELS_ENVIRONMENT_VARIABLE,
                 "AUTOHIJDRA_DEBUG", "AUTOHIJDRA_NIFTI_HEADER_POLICY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(assets, "default_atlas_directory", lambda: tmp_path / "no-user-atlas")
    monkeypatch.setattr(assets, "default_models_directory", lambda: tmp_path / "no-user-models")


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    """Synthetic demo plus one imported, unreviewed case; copied per test."""
    root = tmp_path_factory.mktemp("walkthrough")
    demo = root / "demo"
    ok("demo", "synthetic", "--output", demo)
    ok("imported-mask", demo / "SYNTHETIC_ct.nii.gz", demo / "SYNTHETIC_blood.nii.gz",
       "--atlas-directory", demo / "stand-in-atlas", "--case-id", "demo-001",
       "--output", root / "cases")
    return root


@pytest.fixture
def work(prepared, tmp_path):
    shutil.copytree(prepared / "cases", tmp_path / "cases")
    return {"demo": prepared / "demo", "atlas": prepared / "demo" / "stand-in-atlas",
            "cases": tmp_path / "cases", "case": tmp_path / "cases" / "demo-001.json"}


_COLOUR_CODE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_FRAME = re.compile(r"[\u2500-\u257f]")


def flat(result) -> str:
    """Output as one line of words.

    Usage errors are drawn in a wrapped box, and on a continuous-integration
    runner in colour; neither the frame nor the colour codes are part of the
    message.
    """
    return " ".join(_FRAME.sub(" ", _COLOUR_CODE.sub("", result.output)).split())


def exported_text(directory: Path) -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(directory.iterdir()))


# ----------------------------------------------------------- basic behaviour


def test_version_option_prints_the_package_version():
    result = ok("--version")
    assert result.output.strip() == f"autohijdra {__version__}"


@pytest.mark.parametrize("name, expected", [
    ("ct.nii.gz", "ct"), ("scan.NII.GZ", "scan"), ("head.nii", "head"),
    ("series-folder", "series-folder"), ("case.v2.nii.gz", "case.v2"),
])
def test_default_case_id_drops_the_whole_nifti_suffix(name, expected):
    assert default_case_id(Path("somewhere") / name) == expected


def test_demo_record_verifies_and_stand_in_atlas_is_valid_but_not_reference(prepared):
    demo = prepared / "demo"
    assert "verified" in ok("demo", "verify", demo / "synthetic_demo.json").output
    result = ok("atlas", "verify", demo / "stand-in-atlas")
    assert "is valid" in result.output and "not the reference build" in result.output
    # An existing destination is a one-line error, not a traceback.
    again = invoke("demo", "synthetic", "--output", demo)
    assert again.exit_code == 1
    assert again.output.startswith("Error: demo destination already exists")


def test_imported_mask_uses_the_file_name_without_nii_gz_as_case_id(prepared, tmp_path):
    demo = prepared / "demo"
    result = ok("imported-mask", demo / "SYNTHETIC_ct.nii.gz", demo / "SYNTHETIC_blood.nii.gz",
                "--atlas-directory", demo / "stand-in-atlas", "--output", tmp_path / "cases")
    assert Path(result.output.strip()).name == "SYNTHETIC_ct.json"
    assert json.loads((tmp_path / "cases/SYNTHETIC_ct.json").read_text())["case_id"] == "SYNTHETIC_ct"


# ------------------------------------------- review, finalize, export (fix 2, 8)


def test_headless_review_finalize_export_and_amendment(work):
    case = work["case"]
    listing = ok("inspect", case).output
    assert "Regions: 14" in listing and "fourth_ventricle: proposed=" in listing

    accepted = ok("grade", case, "--accept-all", "--reviewer", "reviewer-01").output
    assert "Pending:" in accepted
    before = case.read_bytes()
    blocked = invoke("finalize", case)
    assert blocked.exit_code == 1
    assert blocked.output.startswith("Error: ") and "pending" in blocked.output
    assert "Traceback" not in blocked.output and len(blocked.output.strip().splitlines()) == 1
    assert case.read_bytes() == before

    document = json.loads(case.read_text())
    pending = [name for name, region in document["regions"].items()
               if region["status"] == "pending"]
    assert pending
    arguments = []
    for name in pending:
        if name not in ("left_ambient_cistern", "fourth_ventricle"):
            arguments += ["--set", f"{name}=2"]
    graded = ok("grade", case, *arguments, "--set", "left_ambient_cistern=3",
                "--note", "left_ambient_cistern=dense clot",
                "--ungradable", "fourth_ventricle").output
    assert "Every region has a disposition" in graded
    document = json.loads(case.read_text())
    assert document["regions"]["left_ambient_cistern"]["reviewed_grade"] == 3
    assert document["regions"]["fourth_ventricle"]["status"] == "ungradable"
    # A region without a grade is never counted as zero.
    assert json.loads(graded.split("Reviewed totals: ")[1].splitlines()[0])["total"] is None

    finalized = ok("finalize", case).output
    assert finalized.startswith("Finalized revision 1: ")
    revision_one = finalized.split(": ")[1].split()[0]

    export = work["cases"].parent / "export"
    written = ok("export", case, "--output", export).output.split()
    assert {Path(path).name for path in written} == {
        "review.json", "review.csv", "review.html", "manifest.json"}
    manifest = json.loads((export / "manifest.json").read_text())
    assert manifest["revision"]["revision_id"] == revision_one
    assert json.loads((export / "review.json").read_text())["review_state"] != "draft"
    verify_bundle(export)                      # raises when anything is inconsistent
    # Input hashes and model provenance come from the finalized snapshot.
    assert len(manifest["input_hashes"]["image_sha256"]) == 64
    assert len(manifest["input_hashes"]["mask_sha256"]) == 64
    assert manifest["models"] and manifest["models"][0]["backend"] == "imported-mask"
    text = exported_text(export)
    for private in (str(work["cases"].parent), str(Path.home()), "dense clot"):
        assert private not in text

    by_number = work["cases"].parent / "export-1"
    ok("export", case, "--revision", "1", "-o", by_number)
    assert (json.loads((by_number / "review.json").read_text())["data"]
            == json.loads((export / "review.json").read_text())["data"])

    # Amend: approval is invalid until finalized again, which adds revision 2.
    ok("grade", case, "--set", "fourth_ventricle=1", "--amendment-reason", "re-read thin slices")
    assert json.loads(case.read_text())["approval_valid"] is False
    second = ok("finalize", case).output
    assert second.startswith("Finalized revision 2: ")
    latest = work["cases"].parent / "export-latest"
    ok("export", case, "--revision", "latest", "-o", latest)
    newest = json.loads((latest / "manifest.json").read_text())["revision"]
    assert newest["revision_number"] == 2 and newest["revision_id"] != revision_one
    first_again = work["cases"].parent / "export-first"
    ok("export", case, "--revision", revision_one, "-o", first_again)
    assert json.loads(
        (first_again / "manifest.json").read_text())["revision"]["revision_id"] == revision_one
    unknown = invoke("export", case, "--revision", "9", "-o", work["cases"].parent / "none")
    assert unknown.exit_code == 1
    assert unknown.output.strip() == "Error: unknown revision '9'; the case has revisions 1, 2"
    listing = ok("inspect", case).output
    assert "Revision 1:" in listing and "Revision 2:" in listing and "reviewer-01" in listing


def test_draft_export_is_labelled_and_revision_needs_a_finalized_case(work):
    export = work["cases"].parent / "draft"
    ok("export", work["case"], "-o", export)
    manifest = json.loads((export / "manifest.json").read_text())
    assert manifest["revision"] is None
    assert json.loads((export / "review.json").read_text())["review_state"] == "draft"
    assert len(manifest["input_hashes"]["image_sha256"]) == 64
    refused = invoke("export", work["case"], "--revision", "latest", "-o", export)
    assert refused.exit_code == 1 and "no finalized revision" in refused.output


def test_grades_file_and_input_validation(work, tmp_path):
    case = work["case"]
    grades = tmp_path / "grades.json"
    grades.write_text(json.dumps({
        **{name: 1 for name in CISTERNS}, "third_ventricle": "unknown",
        "fourth_ventricle": "ungradable", "left_lateral_ventricle": 0,
        "right_lateral_ventricle": "0",
    }))
    result = ok("grade", case, "--grades-file", grades, "--reviewer", "reviewer-02")
    assert "Every region has a disposition" in result.output
    document = json.loads(case.read_text())
    assert document["regions"]["third_ventricle"]["status"] == "unknown"
    assert document["regions"]["right_lateral_ventricle"]["reviewed_grade"] == 0
    assert document["reviewer_id"] == "reviewer-02"
    before = case.read_bytes()
    for arguments, message in (
        (["--set", "not_a_region=1"], "unknown region"),
        (["--set", "third_ventricle=4"], "grade must be 0, 1, 2 or 3"),
        (["--set", "third_ventricle"], "expected REGION=VALUE"),
        (["--set", "third_ventricle=1", "--unknown", "third_ventricle"], "two different dispositions"),
        (["--note", "third_ventricle=text"], "a note needs a disposition"),
        ([], "nothing to do"),
    ):
        refused = invoke("grade", case, *arguments)
        assert refused.exit_code == 2, refused.output
        assert message in flat(refused) and "Traceback" not in refused.output
        assert case.read_bytes() == before


def test_accepting_a_region_without_a_proposal_names_the_alternative(work):
    document = json.loads(work["case"].read_text())
    without = next(name for name, region in document["regions"].items()
                   if region["proposed_grade"] is None)
    refused = invoke("grade", work["case"], "--accept", without)
    assert refused.exit_code == 1
    assert refused.output.strip() == (
        f"Error: {without} has no proposal to accept; enter a grade with --set {without}=GRADE")


# --------------------------------------------------- errors and debug (fix 9)


def test_user_errors_are_one_line_and_debug_restores_the_traceback(work, monkeypatch):
    demo = work["demo"]
    arguments = ("imported-mask", demo / "SYNTHETIC_ct.nii.gz", demo / "SYNTHETIC_blood.nii.gz",
                 "--output", work["cases"])
    plain = invoke(*arguments)
    assert plain.exit_code == 1
    lines = plain.output.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("Error: No anatomy atlas is configured")
    assert "autohijdra atlas build" in lines[0] and assets.ATLAS_ENVIRONMENT_VARIABLE in lines[0]

    debugged = invoke("--debug", *arguments)
    assert isinstance(debugged.exception, assets.AssetError)
    monkeypatch.setenv("AUTOHIJDRA_DEBUG", "1")
    assert isinstance(invoke(*arguments).exception, assets.AssetError)
    monkeypatch.setenv("AUTOHIJDRA_DEBUG", "0")
    assert invoke(*arguments).exit_code == 1 and invoke(*arguments).exception.__class__ is SystemExit


def test_corrupt_case_file_and_wrong_grid_are_one_line_errors(work, tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    result = invoke("inspect", broken)
    assert result.exit_code == 2 and "cannot read JSON" in flat(result)
    assert "Traceback" not in result.output

    other = tmp_path / "other_mask.nii.gz"
    nib.save(nib.Nifti1Image(np.ones((3, 3, 3), dtype=np.uint8), np.eye(4)), other)
    mismatch = invoke("imported-mask", work["demo"] / "SYNTHETIC_ct.nii.gz", other,
                      "--atlas-directory", work["atlas"], "--output", tmp_path / "cases")
    assert mismatch.exit_code == 1
    assert mismatch.output.startswith("Error: ") and len(mismatch.output.strip().splitlines()) == 1


def test_atlas_environment_variable_is_honoured(work, tmp_path, monkeypatch):
    monkeypatch.setenv(assets.ATLAS_ENVIRONMENT_VARIABLE, str(work["atlas"]))
    demo = work["demo"]
    ok("imported-mask", demo / "SYNTHETIC_ct.nii.gz", demo / "SYNTHETIC_blood.nii.gz",
       "--case-id", "from-env", "--output", tmp_path / "cases")
    assert (tmp_path / "cases/from-env.json").is_file()
    assert "is valid" in ok("atlas", "verify").output
    # An incomplete directory is reported with the way to fix it.
    empty = tmp_path / "empty-atlas"
    empty.mkdir()
    monkeypatch.setenv(assets.ATLAS_ENVIRONMENT_VARIABLE, str(empty))
    refused = invoke("atlas", "verify")
    assert refused.exit_code == 1 and "missing template_2mm.nii.gz" in refused.output
    assert "autohijdra atlas build" in refused.output


# ----------------------------------------------- masks and estimates (fix 6, 8)


def test_blood_labels_option_selects_the_blood_classes(work, tmp_path):
    demo = work["demo"]
    blood = nib.load(demo / "SYNTHETIC_blood.nii.gz")
    data = np.asarray(blood.dataobj).astype(np.uint8)
    multi = data.copy()
    multi[0, 0, 0] = 5                      # a non-blood class in the same file
    path = tmp_path / "multiclass.nii.gz"
    nib.save(nib.Nifti1Image(multi, blood.affine), path)
    ok("imported-mask", demo / "SYNTHETIC_ct.nii.gz", path, "--blood-labels", "1,2",
       "--atlas-directory", work["atlas"], "--case-id", "labelled", "--output", tmp_path / "cases")
    labelled = json.loads((tmp_path / "cases/labelled.json").read_text())
    assert labelled["evidence"]["segmentation"]["blood_labels"] == [1, 2]
    reference = json.loads(work["case"].read_text())
    assert ({name: region["proposed_grade"] for name, region in labelled["regions"].items()}
            == {name: region["proposed_grade"] for name, region in reference["regions"].items()})
    for value in ("0", "1,1", "a", ""):
        refused = invoke("imported-mask", demo / "SYNTHETIC_ct.nii.gz", path,
                         "--blood-labels", value, "--atlas-directory", work["atlas"],
                         "--output", tmp_path / "cases")
        assert refused.exit_code == 2 and "--blood-labels" in flat(refused)
    assert "--blood-labels" in ok("imported-mask", "--help").output


def test_ventricle_labels_option_declares_which_labels_refine_the_ventricles(work, tmp_path):
    demo = work["demo"]
    blood = nib.load(demo / "SYNTHETIC_blood.nii.gz")
    multi = np.asarray(blood.dataobj).astype(np.uint8)
    free = np.argwhere(multi == 0)[0]
    multi[tuple(free)] = 3                  # one voxel of another class
    path = tmp_path / "multiclass.nii.gz"
    nib.save(nib.Nifti1Image(multi, blood.affine), path)
    common = ("--blood-labels", "1", "--atlas-directory", work["atlas"],
              "--output", tmp_path / "cases")
    ok("imported-mask", demo / "SYNTHETIC_ct.nii.gz", path, "--case-id", "plain", *common)
    plain = json.loads((tmp_path / "cases/plain.json").read_text())
    assert plain["evidence"]["segmentation"]["ventricle_labels"] == []
    ok("imported-mask", demo / "SYNTHETIC_ct.nii.gz", path, "--case-id", "declared",
       "--ventricle-labels", "3", *common)
    declared = json.loads((tmp_path / "cases/declared.json").read_text())
    assert declared["evidence"]["segmentation"]["ventricle_labels"] == [3]
    refused = invoke("imported-mask", demo / "SYNTHETIC_ct.nii.gz", path,
                     "--ventricle-labels", "0", *common)
    assert refused.exit_code == 2 and "--ventricle-labels" in flat(refused)
    refused = invoke("run", demo / "SYNTHETIC_ct.nii.gz", "--ventricle-labels", "3",
                     "--atlas-directory", work["atlas"], "--output", tmp_path / "cases")
    assert refused.exit_code == 2 and "only applies together with --mask" in flat(refused)
    for command in ("imported-mask", "batch", "run"):
        assert "--ventricle-labels" in ok(command, "--help").output


def test_run_with_mask_keeps_artifacts_so_the_case_can_be_estimated(work, tmp_path):
    demo = work["demo"]
    result = ok("run", demo / "SYNTHETIC_ct.nii.gz", "--mask", demo / "SYNTHETIC_blood.nii.gz",
                "--atlas-directory", work["atlas"], "--output", tmp_path / "cases")
    case = Path(result.output.strip())
    assert case.name == "SYNTHETIC_ct.json"
    assert (tmp_path / "cases/.artifacts/SYNTHETIC_ct").is_dir()
    estimated = ok("estimate", case, "--research-unvalidated").output
    totals = json.loads(estimated.strip().splitlines()[-1])
    assert set(totals) == {"cistern", "ventricle", "total"}
    document = json.loads(case.read_text())
    assert document["evidence"]["estimates"]["version"].startswith("hybrid-estimated-hijdra")
    # Estimates are proposals: nothing is reviewed by generating them.
    assert all(region["reviewed_grade"] is None for region in document["regions"].values())
    refused = invoke("run", demo / "SYNTHETIC_ct.nii.gz", "--blood-labels", "1",
                     "--atlas-directory", work["atlas"], "--output", tmp_path / "cases")
    assert refused.exit_code == 2 and "only applies together with --mask" in flat(refused)


# -------------------------------------------------------- CT-only route (fix 4)


FAKE_NNUNET = """#!{python}
import json, os, pathlib, shutil, sys
args = sys.argv[1:]
results = pathlib.Path(os.environ["nnUNet_results"])
(results / "invocation.json").write_text(json.dumps(args))
output = pathlib.Path(args[args.index("-o") + 1])
shutil.copyfile(os.environ["FAKE_NNUNET_PREDICTION"], output / "case.nii.gz")
"""


def nnunet_tree(root: Path, *, configuration="3d_fullres", fold="0",
                checkpoint="3d_checkpoint_best.pth") -> Path:
    folder = root / f"Dataset001_SAH/nnUNetTrainer__nnUNetPlans__{configuration}"
    (folder / f"fold_{fold}").mkdir(parents=True)
    (folder / f"fold_{fold}" / checkpoint).write_bytes(b"synthetic checkpoint")
    (folder / "plans.json").write_text("{}")
    (folder / "dataset.json").write_text('{"labels": {}}')
    return folder / f"fold_{fold}" / checkpoint


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(os.name == "nt", reason="the stand-in executable is a POSIX script")
def test_ct_only_run_passes_device_configuration_fold_and_extra_arguments(
        work, tmp_path, monkeypatch):
    results = tmp_path / "nnunet"
    checkpoint = nnunet_tree(results, configuration="2d", fold="1", checkpoint="custom.pth")
    executable = tmp_path / "bin" / "nnUNetv2_predict"
    executable.parent.mkdir()
    executable.write_text(FAKE_NNUNET.format(python=sys.executable))
    executable.chmod(0o755)
    monkeypatch.setenv("FAKE_NNUNET_PREDICTION", str(work["demo"] / "SYNTHETIC_blood.nii.gz"))
    common = (
        "run", work["demo"] / "SYNTHETIC_ct.nii.gz", "--atlas-directory", work["atlas"],
        "--nnunet-executable", executable, "--nnunet-results", results,
        "--configuration", "2d", "--fold", "1", "--model-file", checkpoint,
        "--output", tmp_path / "cases",
    )
    # A checkpoint that is not the registered one needs explicit checksums.
    unpinned = invoke(*common, "--case-id", "ct-only")
    assert unpinned.exit_code == 1 and "--model-sha256" in unpinned.output
    missing_companions = invoke(*common, "--case-id", "ct-only",
                                "--model-sha256", digest(checkpoint))
    assert missing_companions.exit_code == 1 and "Traceback" not in missing_companions.output
    companions = [
        "--companion-sha256", f"plans.json={digest(checkpoint.parents[1] / 'plans.json')}",
        "--companion-sha256", f"dataset.json={digest(checkpoint.parents[1] / 'dataset.json')}",
    ]
    result = ok(*common, "--case-id", "ct-only", "--model-sha256", digest(checkpoint),
                *companions, "--device", "cpu", "--nnunet-arg=--disable_tta",
                "--nnunet-arg=-npp", "--nnunet-arg=1")
    case = json.loads(Path(result.output.strip().splitlines()[-1]).read_text())
    assert case["case_id"] == "ct-only" and len(case["regions"]) == 14
    arguments = json.loads((results / "invocation.json").read_text())
    for flag, value in (("-d", "001"), ("-c", "2d"), ("-f", "1"), ("-device", "cpu"),
                        ("-npp", "1"), ("-chk", "custom.pth")):
        assert arguments[arguments.index(flag) + 1] == value
    assert "--disable_tta" in arguments
    assert arguments.index("-device") < arguments.index("-chk")

    # --device auto asks PyTorch; without CUDA it settles on cpu and says so.
    monkeypatch.setattr(assets, "detect_device", lambda executable: ("cpu", "stubbed probe"))
    automatic = ok(*common, "--case-id", "ct-auto", "--model-sha256", digest(checkpoint),
                   *companions)
    assert "nnU-Net device: cpu (stubbed probe)" in automatic.output
    arguments = json.loads((results / "invocation.json").read_text())
    assert arguments[arguments.index("-device") + 1] == "cpu"
    # A device given through --nnunet-arg is not overridden.
    ok(*common, "--case-id", "ct-own", "--model-sha256", digest(checkpoint), *companions,
       "--nnunet-arg=-device", "--nnunet-arg=mps")
    arguments = json.loads((results / "invocation.json").read_text())
    assert arguments.count("-device") == 1
    assert arguments[arguments.index("-device") + 1] == "mps"


def test_ct_only_run_without_model_files_says_how_to_get_them(work, tmp_path):
    arguments = ("run", work["demo"] / "SYNTHETIC_ct.nii.gz", "--atlas-directory", work["atlas"],
                 "--output", tmp_path / "cases")
    missing = invoke(*arguments)
    assert missing.exit_code == 1
    assert len(missing.output.strip().splitlines()) == 1
    assert "autohijdra models fetch --accept-noncommercial-license" in missing.output
    assert "--mask" in missing.output
    empty = tmp_path / "results"
    empty.mkdir()
    no_checkpoint = invoke(*arguments, "--nnunet-results", empty)
    assert no_checkpoint.exit_code == 1 and "Model checkpoint not found" in no_checkpoint.output
    bad_device = invoke(*arguments, "--nnunet-results", empty, "--device", "gpu")
    assert bad_device.exit_code == 2 and "auto, cpu, cuda or mps" in flat(bad_device)
    bad_companion = invoke(*arguments, "--nnunet-results", nnunet_tree(empty).parents[3],
                           "--model-sha256", "0" * 64, "--companion-sha256", "weights.bin=abc")
    assert bad_companion.exit_code == 2 and "--companion-sha256" in flat(bad_companion)


def test_detect_device_never_selects_an_accelerator_it_cannot_confirm(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", None)       # importing torch fails
    assert assets.detect_device(str(tmp_path / "absent")) == (
        "cpu", "PyTorch could not be queried; defaulting to cpu")

    class Cuda:
        @staticmethod
        def is_available():
            return True

    class Torch:
        cuda = Cuda

    monkeypatch.setitem(sys.modules, "torch", Torch)
    assert assets.detect_device(str(tmp_path / "absent"))[0] == "cuda"
    Cuda.is_available = staticmethod(lambda: False)
    assert assets.detect_device(str(tmp_path / "absent"))[0] == "cpu"


@pytest.mark.skipif(os.name == "nt", reason="the stand-in interpreter is a POSIX script")
def test_detect_device_asks_the_interpreter_beside_the_nnunet_executable(tmp_path):
    for answer in ("cuda", "cpu"):
        folder = tmp_path / answer
        folder.mkdir()
        (folder / "nnUNetv2_predict").write_text("#!/bin/sh\n")
        (folder / "python").write_text(f"#!/bin/sh\necho {answer}\n")
        for name in ("nnUNetv2_predict", "python"):
            (folder / name).chmod(0o755)
        device, how = assets.detect_device(str(folder / "nnUNetv2_predict"))
        assert device == answer and "nnU-Net environment" in how


# --------------------------------------------------------------- doctor (fix 4)


def test_doctor_reports_optional_pieces_without_failing(work, tmp_path):
    bare = ok("doctor").output
    assert f"AutoHijdra: {__version__}" in bare and "SimpleITK:" in bare
    assert "Atlas: not configured" in bare and "autohijdra atlas build" in bare
    assert "Model files: no directory configured" in bare
    assert "nnU-Net:" in bare

    results = tmp_path / "results"
    nnunet_tree(results)
    broken = tmp_path / "broken-atlas"
    broken.mkdir()
    (broken / "template_2mm.nii.gz").write_bytes(b"not a volume")
    configured = ok("doctor", "--atlas-directory", work["atlas"], "--nnunet-results", results,
                    "--nnunet-executable", tmp_path / "absent-nnunet").output
    assert "valid, but not the reference build" in configured
    assert "mismatch  charite-asah-multiclass-3d" in configured
    assert "missing   charite-asah-multiclass-2d" in configured
    assert "not found on PATH" in configured and "autohijdra[nnunet]" in configured
    unusable = ok("doctor", "--atlas-directory", broken).output
    assert "is NOT usable: missing hijdra_regions_2mm.nii.gz" in unusable


# ------------------------------------------------------ models command (fix 4)


def small_registry(tmp_path: Path, *, pinned=True, corrupt=None) -> tuple[Path, Path]:
    """A registry of one tiny model whose files are served from a local folder."""
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    payloads = {"checkpoint.pth": b"tiny checkpoint", "plans.json": b'{"plans": 1}',
                "dataset.json": b'{"labels": {}}'}
    for name, data in payloads.items():
        (upstream / name).write_bytes(data)
    registered = dict(payloads)
    if corrupt:
        registered[corrupt] = b"what the registry expected"
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"models": [{
        "id": "tiny-model", "configuration": "3d_fullres", "fold": "0", "dataset": "001",
        "license": "CC-BY-NC-4.0", "redistribution": False,
        "checkpoint_name": "checkpoint.pth",
        "results_directory": "Dataset001_SAH/nnUNetTrainer__nnUNetPlans__3d_fullres",
        "download_url": (upstream / "checkpoint.pth").as_uri(),
        "size_bytes": len(registered["checkpoint.pth"]),
        "sha256": hashlib.sha256(registered["checkpoint.pth"]).hexdigest() if pinned else None,
        "upstream_checksum": {"algorithm": "md5",
                              "value": hashlib.md5(registered["checkpoint.pth"]).hexdigest()},
        "companion_download_base": upstream.as_uri(),
        "companion_sha256": {
            name: hashlib.sha256(registered[name]).hexdigest()
            for name in ("plans.json", "dataset.json")},
    }]}))
    return registry, upstream


def test_models_list_names_licence_and_pinning():
    listing = ok("models").output
    assert "charite-asah-multiclass-3d: 3d_fullres, CC-BY-NC-4.0, bundled=False, sha256 pinned" in listing
    assert "charite-asah-multiclass-2d" in listing and "sha256 NOT pinned" in listing


def test_models_fetch_needs_the_licence_flag_then_downloads_and_verifies(tmp_path):
    registry, _ = small_registry(tmp_path)
    destination = tmp_path / "models"
    refused = invoke("models", "fetch", "--registry", registry, "--model-id", "tiny-model",
                     "--destination", destination)
    assert refused.exit_code == 1
    assert "--accept-noncommercial-license" in refused.output and "CC-BY-NC-4.0" in refused.output
    assert not destination.exists()

    fetched = ok("models", "fetch", "--registry", registry, "--model-id", "tiny-model",
                 "--destination", destination, "--accept-noncommercial-license").output
    assert fetched.count("downloaded: ") == 3 and "Model files verified" in fetched
    folder = destination / "Dataset001_SAH/nnUNetTrainer__nnUNetPlans__3d_fullres"
    assert (folder / "fold_0/checkpoint.pth").read_bytes() == b"tiny checkpoint"
    assert (folder / "plans.json").is_file() and (folder / "dataset.json").is_file()
    assert not list(destination.rglob("*.part"))

    verified = ok("models", "verify", destination, "--registry", registry).output
    assert verified.count("verified ") == 3 and "Ready to use: tiny-model" in verified
    # Running fetch again verifies what is there instead of downloading.
    again = ok("models", "fetch", "--registry", registry, "--model-id", "tiny-model",
               "--destination", destination, "--accept-noncommercial-license").output
    assert again.count("already-present: ") == 3

    # verify reports a changed file and a missing file, and exits non-zero.
    (folder / "plans.json").write_text("changed")
    (folder / "dataset.json").unlink()
    report = invoke("models", "verify", destination, "--registry", registry)
    assert report.exit_code == 1
    assert "mismatch  tiny-model" in report.output and "missing   tiny-model" in report.output
    assert "Ready to use: none" in report.output
    # A changed file is never silently replaced.
    blocked = invoke("models", "fetch", "--registry", registry, "--model-id", "tiny-model",
                     "--destination", destination, "--accept-noncommercial-license")
    assert blocked.exit_code == 1 and "does not have the registered SHA-256" in blocked.output


@pytest.mark.parametrize("corrupt", ["checkpoint.pth", "plans.json"])
def test_models_fetch_discards_a_download_that_fails_its_checksum(tmp_path, corrupt):
    registry, _ = small_registry(tmp_path, corrupt=corrupt)
    destination = tmp_path / "models"
    result = invoke("models", "fetch", "--registry", registry, "--model-id", "tiny-model",
                    "--destination", destination, "--accept-noncommercial-license")
    assert result.exit_code == 1
    assert "mismatch" in result.output or "bytes; the registry says" in result.output
    assert not [path for path in destination.rglob("*")
                if path.is_file() and path.name in (corrupt, corrupt + ".part")]


def test_models_fetch_refuses_an_unpinned_model_and_unknown_ids(tmp_path):
    registry, _ = small_registry(tmp_path, pinned=False)
    unpinned = invoke("models", "fetch", "--registry", registry, "--model-id", "tiny-model",
                      "--destination", tmp_path / "models", "--accept-noncommercial-license")
    assert unpinned.exit_code == 1 and "no pinned SHA-256" in unpinned.output
    # The shipped 2D entry has no SHA-256 and is refused the same way, offline.
    two_d = invoke("models", "fetch", "--model-id", "charite-asah-multiclass-2d",
                   "--destination", tmp_path / "models", "--accept-noncommercial-license")
    assert two_d.exit_code == 1 and "no pinned SHA-256" in two_d.output
    unknown = invoke("models", "fetch", "--model-id", "nope", "--accept-noncommercial-license")
    assert unknown.exit_code == 1 and "Unknown model id 'nope'" in unknown.output
    absent = invoke("models", "verify", tmp_path / "absent")
    assert absent.exit_code == 1 and "autohijdra models fetch" in absent.output
    assert not (tmp_path / "models").exists()


def test_downloads_are_https_only_apart_from_loopback_and_local_files(tmp_path):
    for url in ("http://example.org/model.pth", "ftp://example.org/model.pth",
                "https://user:secret@example.org/model.pth"):
        with pytest.raises(assets.AssetError):
            assets.download_verified(url, tmp_path / "model.pth", sha256="0" * 64)
    with pytest.raises(assets.AssetError, match="registered SHA-256 is required"):
        assets.download_verified("https://example.org/x", tmp_path / "x", sha256="")
    assert not list(tmp_path.iterdir())


def test_models_fetch_over_local_http(tmp_path):
    """The same path a real download takes, against a server on this machine."""
    import functools
    import http.server
    import threading

    registry, upstream = small_registry(tmp_path)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(upstream))
    handler.log_message = lambda *args, **kwargs: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        document = json.loads(registry.read_text())
        document["models"][0]["download_url"] = f"{base}/checkpoint.pth"
        document["models"][0]["companion_download_base"] = base
        registry.write_text(json.dumps(document))
        fetched = ok("models", "fetch", "--registry", registry, "--model-id", "tiny-model",
                     "--destination", tmp_path / "models", "--accept-noncommercial-license")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    assert fetched.output.count("downloaded: ") == 3
    assert ok("models", "verify", tmp_path / "models", "--registry", registry)


# ------------------------------------------------------- atlas command (fix 5)


def test_atlas_build_needs_the_licence_flag_and_an_empty_destination(tmp_path):
    refused = invoke("atlas", "build", "--destination", tmp_path / "atlas")
    assert refused.exit_code == 1
    assert "--accept-noncommercial-license" in refused.output and "CC BY-NC-SA" in refused.output
    assert not (tmp_path / "atlas").exists()
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("mine")
    blocked = invoke("atlas", "build", "--accept-noncommercial-license", "--destination", occupied)
    assert blocked.exit_code == 1 and "already exists and is not empty" in blocked.output
    assert (occupied / "keep.txt").read_text() == "mine"
    # A source folder without the template files is reported, not traced.
    empty = tmp_path / "empty-source"
    empty.mkdir()
    missing = invoke("atlas", "build", "--accept-noncommercial-license", "--source", empty,
                     "--destination", tmp_path / "atlas")
    assert missing.exit_code == 1 and "template file is missing" in missing.output
    assert not (tmp_path / "atlas").exists()
