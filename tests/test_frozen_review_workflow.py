"""Packaging review smoke checks, isolated from installed/frozen applications."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_packaging(name):
    spec = importlib.util.spec_from_file_location(
        f"frozen_workflow_{name}", ROOT / "packaging" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def verifier():
    return load_packaging("verify_build")


@pytest.fixture
def isolated_cli(monkeypatch):
    from autohijdra.application import assets

    for name in (assets.ATLAS_ENVIRONMENT_VARIABLE, assets.MODELS_ENVIRONMENT_VARIABLE,
                 "AUTOHIJDRA_DEBUG", "AUTOHIJDRA_NIFTI_HEADER_POLICY"):
        monkeypatch.delenv(name, raising=False)


def cli_subprocess(monkeypatch, verifier, fault=None):
    """Mock only process launching; execute real CLI and correction/store APIs."""
    from typer.testing import CliRunner
    from autohijdra.cli import app

    entry = load_packaging("autohijdra_app")
    calls = []

    def run(command, **kwargs):
        assert command[0] == "/synthetic/AutoHijdra"
        assert kwargs["stdin"] == subprocess.DEVNULL
        assert kwargs["capture_output"] and kwargs["text"]
        assert kwargs["timeout"] == 600
        assert kwargs["env"]["QT_QPA_PLATFORM"] == "offscreen"
        calls.append(command[1:])
        arguments = command[1:]
        if arguments[0] == "--verify-review-correction":
            code = 0 if fault == "skip-correction" else entry.main(arguments)
            result = SimpleNamespace(returncode=code, stdout="", stderr="")
        else:
            response = CliRunner().invoke(app, arguments)
            result = SimpleNamespace(returncode=response.exit_code,
                                     stdout=response.output, stderr="")
        if arguments[0] == "export" and result.returncode == 0:
            output = Path(arguments[arguments.index("--output") + 1])
            if fault == "checksum":
                (output / "review.csv").write_text("corrupted")
            if fault == "draft-as-final" and output.name == "corrected-draft":
                path = output / "review.json"
                document = json.loads(path.read_text())
                document["review_state"] = "finalized"
                path.write_text(json.dumps(document))
                # Rehash so this tests state checking, not just checksum checking.
                manifest_path = output / "manifest.json"
                manifest = json.loads(manifest_path.read_text())
                import hashlib
                manifest["artifacts"]["review.json"] = hashlib.sha256(path.read_bytes()).hexdigest()
                manifest_path.write_text(json.dumps(manifest))
        return result

    monkeypatch.setattr(verifier, "subprocess",
                        SimpleNamespace(**{**vars(subprocess), "run": run}))
    return calls


def test_normal_cli_sequence_and_real_correction_transaction(
        tmp_path, monkeypatch, verifier, isolated_cli):
    calls = cli_subprocess(monkeypatch, verifier)
    verifier.verify_review_workflow(["/synthetic/AutoHijdra"], tmp_path)
    assert [call[0] for call in calls] == [
        "demo", "demo", "imported-mask", "inspect", "finalize", "grade",
        "finalize", "inspect", "export", "--verify-review-correction",
        "inspect", "finalize", "export", "export", "grade", "finalize",
        "inspect", "export",
    ]
    assert "--proposals" not in calls[2]
    assert "--atlas-directory" in calls[2]
    case = json.loads((tmp_path / "cases/frozen-review.json").read_text())
    assert case["approval_valid"] and len(case["revisions"]) == 2
    assert any(event["action"] == "masks_corrected" for event in case["audit"])


@pytest.mark.parametrize("fault, message", [
    ("skip-correction", "mask correction retained approval"),
    ("checksum", "export checksum mismatch"),
    ("draft-as-final", "expected draft export"),
])
def test_successful_exit_does_not_hide_missing_workflow_or_bad_artifacts(
        tmp_path, monkeypatch, verifier, isolated_cli, fault, message):
    cli_subprocess(monkeypatch, verifier, fault)
    with pytest.raises(ValueError, match=message):
        verifier.verify_review_workflow(["/synthetic/AutoHijdra"], tmp_path)


def test_process_failure_includes_command_and_captured_diagnostic(tmp_path, monkeypatch, verifier):
    def run(*args, **kwargs):
        return SimpleNamespace(returncode=7, stderr="missing bundled module", stdout="")

    monkeypatch.setattr(verifier, "subprocess",
                        SimpleNamespace(**{**vars(subprocess), "run": run}))
    with pytest.raises(ValueError, match="demo synthetic exited with 7.*missing bundled module"):
        verifier.verify_review_workflow(["/synthetic/AutoHijdra"], tmp_path)


def test_hidden_correction_reports_bad_case_without_creating_output(tmp_path, capsys, isolated_cli):
    entry = load_packaging("autohijdra_app")
    assert entry.main(["--verify-review-correction", str(tmp_path / "absent.json")]) == 1
    assert "Error: review workflow correction:" in capsys.readouterr().err
    assert not (tmp_path / ".artifacts").exists()


@pytest.mark.parametrize("error", [
    ValueError("invalid workflow evidence"),
    subprocess.TimeoutExpired("AutoHijdra", 600),
    FileNotFoundError("missing workflow output"),
])
def test_main_reports_workflow_failure_and_cleans_temporary_directory(
        tmp_path, monkeypatch, verifier, capsys, error):
    executable = tmp_path / ("AutoHijdra.exe" if os.name == "nt" else "AutoHijdra")
    executable.write_bytes(b"mock executable")
    (tmp_path / "models.json").write_text("{}")
    licenses = tmp_path / "licenses"
    licenses.mkdir()
    for name in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "LGPL-3.0.txt", "GPL-3.0.txt"):
        (licenses / name).write_text("fixture")
    (licenses / "BUNDLED_COMPONENTS.json").write_text('{"native_libraries": []}')
    monkeypatch.setattr(verifier, "verify_attribution", lambda folder: [])
    roots = []

    def fail(command, root):
        assert command == [str(executable.resolve())]
        roots.append(root)
        raise error

    monkeypatch.setattr(verifier, "verify_review_workflow", fail)
    assert verifier.main(["--app", str(tmp_path), "--command-line"]) == 1
    assert "FAIL: synthetic review workflow:" in capsys.readouterr().err
    assert roots and not roots[0].exists()


def test_source_packaging_entry_runs_entire_workflow_in_fresh_processes(
        tmp_path, monkeypatch, verifier, isolated_cli):
    """Exercise the actual process boundary without building/installing a bundle.

    Release CI uses the identical sequence with the frozen executable instead.
    """
    monkeypatch.setenv("PYTHONPATH", str(ROOT / "src"))
    verifier.verify_review_workflow(
        [sys.executable, str(ROOT / "packaging/autohijdra_app.py")], tmp_path)


def test_correction_imports_are_visible_to_pyinstaller_analysis():
    source = (ROOT / "packaging/autohijdra_app.py").read_text()
    assert "from autohijdra.application.corrections import MaskEditor, apply_corrections" in source
    assert "from autohijdra.volume import Volume" in source
    assert "import_module(" not in source
