"""What ships with AutoHijdra: licence texts, notices, one model registry.

These check files of the repository and of the installed package; nothing is
built or downloaded.
"""
from __future__ import annotations

import hashlib
import importlib.resources
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

from autohijdra import __version__
from autohijdra.application import assets

ROOT = Path(__file__).resolve().parents[1]


def repository_file(name: str) -> Path:
    path = ROOT / name
    if not path.is_file():
        pytest.skip(f"{name} is not part of this checkout")
    return path


def load_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, repository_file(relative))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


# ------------------------------------------------------------------ licences


def test_license_is_the_complete_apache_2_text():
    text = repository_file("LICENSE").read_text(encoding="utf-8")
    for needle in (
        "Apache License", "Version 2.0, January 2004",
        "TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION",
        "1. Definitions.", "2. Grant of Copyright License.", "3. Grant of Patent License.",
        "4. Redistribution.", "5. Submission of Contributions.", "6. Trademarks.",
        "7. Disclaimer of Warranty.", "8. Limitation of Liability.",
        "9. Accepting Warranty or Additional Liability.", "END OF TERMS AND CONDITIONS",
        "APPENDIX: How to apply the Apache License to your work.",
    ):
        assert needle in text, needle
    # Byte-identical to https://www.apache.org/licenses/LICENSE-2.0.txt
    assert hashlib.sha256(text.encode()).hexdigest() == (
        "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30")


def test_notice_and_third_party_notices_ship_in_the_repository_and_the_package():
    notice = repository_file("NOTICE").read_text(encoding="utf-8")
    assert "AutoHijdra" in notice and "THIRD_PARTY_NOTICES.md" in notice
    notices = repository_file("THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for needle in ("PySide6", "LGPL", "Qt", "NumPy", "SimpleITK", "nibabel", "pydicom",
                   "CC BY-NC 4.0", "CC BY-NC-SA 4.0"):
        assert needle in notices, needle
    # The copy inside the package (wheel, installers) is the same file.
    packaged = importlib.resources.files("autohijdra.resources").joinpath(
        "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert packaged == notices


def test_installer_collects_licence_texts_for_everything_it_bundles():
    collector = load_module("autohijdra_collect_licenses", "packaging/collect_licenses.py")
    datas = collector.license_datas()
    assert datas and all(Path(source).is_file() for source, _ in datas)
    assert all(folder == "licenses" or folder.startswith("licenses/") for _, folder in datas)
    top_level = {Path(source).name for source, folder in datas if folder == "licenses"}
    assert {"LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"} <= top_level
    qt = {Path(source).name for source, folder in datas if folder == "licenses/Qt-PySide6"}
    assert qt == {"LGPL-3.0.txt", "GPL-3.0.txt"}
    # Qt for Python is LGPL: its texts and the package's own notices are collected.
    lgpl = repository_file("packaging/licenses/LGPL-3.0.txt").read_text(encoding="utf-8")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in lgpl and "Version 3, 29 June 2007" in lgpl
    gpl = repository_file("packaging/licenses/GPL-3.0.txt").read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in gpl and "Version 3, 29 June 2007" in gpl
    bundled = {name.lower() for name in collector.bundled_distributions()}
    assert {"numpy", "scipy", "nibabel", "pydicom", "simpleitk", "typer", "pydantic"} <= bundled
    # Model and training frameworks are never part of an installer.
    assert not bundled & {"torch", "nnunetv2"}
    spec = repository_file("packaging/autohijdra.spec").read_text(encoding="utf-8")
    assert "license_datas()" in spec and "collect_analysis_licenses(a," in spec
    verifier = repository_file("packaging/verify_build.py").read_text(encoding="utf-8")
    for name in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "LGPL-3.0.txt", "GPL-3.0.txt"):
        assert f'"{name}"' in verifier


def test_analysis_inventory_is_deterministic_and_component_specific(tmp_path, monkeypatch):
    from types import SimpleNamespace

    collector = load_module("distribution_inventory", "packaging/collect_licenses.py")
    verifier = load_module("distribution_verifier", "packaging/verify_build.py")
    source = tmp_path / "source"
    source.mkdir()
    (source / "module.py").write_text("value = 1\n")
    license_path = source / "example-1.2.3.dist-info/LICENSE"
    license_path.parent.mkdir()
    license_path.write_text("Example permissive license\n")

    class Distribution:
        version = "1.2.3"
        files = [Path("example/module.py"), Path("example-1.2.3.dist-info/LICENSE")]
        metadata = {"Name": "Example"}

        def locate_file(self, entry):
            if not str(entry):
                return source
            return source / "module.py" if entry.name == "module.py" else license_path

    monkeypatch.setattr(collector.metadata, "distributions", lambda: [Distribution()])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {"example": ["Example"]})
    analysis = SimpleNamespace(
        pure=[("example", str(source / "module.py"), "PYMODULE")],
        binaries=[], datas=[], scripts=[])
    first = collector.collect_analysis_licenses(analysis, tmp_path / "first")
    collector.collect_analysis_licenses(analysis, tmp_path / "second")
    raw = (tmp_path / "first/BUNDLED_COMPONENTS.json").read_text()
    assert raw == (tmp_path / "second/BUNDLED_COMPONENTS.json").read_text()
    assert str(tmp_path) not in raw
    inventory = json.loads(raw)
    by_name = {item["name"]: item for item in inventory["components"]}
    assert set(by_name) == {"example", "python"}
    assert by_name["example"]["version"] == "1.2.3"
    assert "example/LICENSE" in by_name["example"]["license_files"]
    bundle = tmp_path / "bundle"
    import shutil
    for destination, path, _ in first:
        target = bundle / Path(destination).relative_to("licenses")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    assert verifier.verify_attribution(bundle) == []
    (bundle / "example/LICENSE").unlink()
    assert "missing license file: example/LICENSE" in verifier.verify_attribution(bundle)


def test_license_collection_rejects_traversal_and_ignores_absent_packages(tmp_path, monkeypatch):
    from types import SimpleNamespace

    collector = load_module("distribution_safe_collector", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    analysis = SimpleNamespace(pure=[], binaries=[], datas=[], scripts=[])
    collector.collect_analysis_licenses(analysis, tmp_path / "licenses")
    inventory = json.loads((tmp_path / "licenses/BUNDLED_COMPONENTS.json").read_text())
    assert not inventory["required_missing"]
    assert "pyinstaller" not in {item["name"] for item in inventory["components"]}
    analysis.binaries = [("../escape.dll", "", "BINARY")]
    with pytest.raises(ValueError, match="unsafe"):
        collector.collect_analysis_licenses(analysis, tmp_path / "unsafe")


def test_missing_python_text_is_not_hidden_by_other_notices(tmp_path, monkeypatch):
    from types import SimpleNamespace

    collector = load_module("distribution_missing_python", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector, "_python_license", lambda: None)
    collector.collect_analysis_licenses(
        SimpleNamespace(pure=[], binaries=[], datas=[], scripts=[]), tmp_path)
    inventory = json.loads((tmp_path / "BUNDLED_COMPONENTS.json").read_text())
    assert "python: full interpreter LICENSE.txt missing" in inventory["required_missing"]


def test_openssl_compiled_into_python_gets_its_own_notice(tmp_path, monkeypatch):
    from types import SimpleNamespace

    collector = load_module("distribution_embedded_openssl", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "builtin_module_names", ("_ssl",))
    collector.collect_analysis_licenses(SimpleNamespace(
        pure=[], binaries=[("libpython3.11.dylib", "", "BINARY")],
        datas=[], scripts=[]), tmp_path)
    inventory = json.loads((tmp_path / "BUNDLED_COMPONENTS.json").read_text())
    openssl = next(item for item in inventory["components"] if item["name"] == "openssl")
    assert openssl["files"] == ["libpython3.11.dylib"]
    assert "OpenSSL/OpenSSL-3-LICENSE.txt" in openssl["license_files"]


def test_verifier_does_not_accept_unrelated_license_basename(tmp_path):
    verifier = load_module("distribution_precise_verifier", "packaging/verify_build.py")
    (tmp_path / "LICENSE").write_text("unrelated")
    assert verifier.verify_attribution(tmp_path) == [
        "BUNDLED_COMPONENTS.json missing: actual component inventory required"]


# ------------------------------------------------------------ model registry


def test_there_is_exactly_one_model_registry():
    packaged = importlib.resources.files("autohijdra.resources").joinpath("models.json")
    registry = json.loads(packaged.read_text(encoding="utf-8"))
    assert assets.load_model_registry() == registry
    if (ROOT / "src/autohijdra/resources/models.json").is_file():
        # No second copy in the repository that could drift from the packaged one.
        assert not (ROOT / "resources/models.json").exists()
        copies = [path for path in ROOT.glob("**/models.json")
                  if not any(part in {".venv", "build", "dist", "node_modules", ".research-cache"}
                             or part.startswith(".") for part in path.relative_to(ROOT).parts)]
        assert [path.relative_to(ROOT).as_posix() for path in copies] == [
            "src/autohijdra/resources/models.json"]


def test_registry_pins_what_can_be_verified_and_bundles_nothing():
    registry = assets.load_model_registry()
    by_id = {model["id"]: model for model in registry["models"]}
    three_d = by_id[assets.DEFAULT_MODEL_ID]
    assert assets.model_is_pinned(three_d)
    assert len(three_d["sha256"]) == 64 and three_d["size_bytes"] > 300 * 1024**2
    assert set(three_d["companion_sha256"]) == {"plans.json", "dataset.json"}
    # No SHA-256 has ever been verified for the 2D checkpoint; none is invented.
    assert by_id["charite-asah-multiclass-2d"]["sha256"] is None
    assert not assets.model_is_pinned(by_id["charite-asah-multiclass-2d"])
    for model in registry["models"]:
        assert model["redistribution"] is False and "NC" in model["license"]
        assert model["download_url"].startswith("https://zenodo.org/api/records/12579491/files/")
        files = assets.model_files(model)
        assert files[0].relative_path.endswith(f"fold_{model['fold']}/{model['checkpoint_name']}")
        assert files[0].relative_path.startswith(model["results_directory"])
    # Companion files come from a pinned upstream commit, not a moving branch.
    base = three_d["companion_download_base"]
    assert base.startswith("https://raw.githubusercontent.com/claim-berlin/")
    assert any(len(part) == 40 and set(part) <= set("0123456789abcdef") for part in base.split("/"))
    assert registry["policy"]["network_downloads"] == "explicit-command-only"


def test_models_verify_layout_matches_what_the_backend_expects(tmp_path):
    """`models fetch` writes files where nnU-Net and the backend look for them."""
    from autohijdra.segmentation import NnUNetBackend, NnUNetConfig

    model = assets.registered_model(assets.DEFAULT_MODEL_ID)
    checkpoint, *companions = assets.model_files(model)
    config = NnUNetConfig(
        executable="nnUNetv2_predict", dataset=model["dataset"],
        configuration=model["configuration"], fold=model["fold"],
        checkpoint_name=model["checkpoint_name"], environment={"nnUNet_results": str(tmp_path)},
    )
    (tmp_path / checkpoint.relative_path).parent.mkdir(parents=True)
    (tmp_path / checkpoint.relative_path).write_bytes(b"placeholder, never hashed here")
    backend = NnUNetBackend(config, {tmp_path / checkpoint.relative_path: model["sha256"]})
    assert {path.relative_to(tmp_path).as_posix() for path in backend.companion_files()} == {
        item.relative_path for item in companions}
    assert backend.companion_files() == {
        tmp_path / item.relative_path: item.sha256 for item in companions}


# ------------------------------------------------------------- distribution


def test_project_metadata_declares_the_nnunet_extra_and_a_plain_description():
    project = tomllib.loads(repository_file("pyproject.toml").read_text(encoding="utf-8"))["project"]
    extras = project["optional-dependencies"]
    assert any(item.startswith("nnunetv2") for item in extras["nnunet"])
    assert any(item.startswith("torch") for item in extras["nnunet"])
    # The base install and the desktop extra never pull in a deep-learning framework.
    for group in (project["dependencies"], extras["desktop"]):
        assert not any(item.startswith(("torch", "nnunetv2")) for item in group)
    assert "not a medical device" in project["description"]
    assert project["scripts"]["autohijdra"] == "autohijdra.cli:app"
    assert project["version"] == __version__


def test_frozen_application_entry_point_runs_the_command_line(tmp_path):
    """Installer users reach the demo and the atlas builder through the app itself."""
    entry = repository_file("packaging/autohijdra_app.py")
    version = subprocess.run([sys.executable, str(entry), "--version"],
                             capture_output=True, text=True, timeout=120)
    assert version.returncode == 0, version.stderr
    assert version.stdout.strip() == f"autohijdra {__version__}"
    demo = subprocess.run(
        [sys.executable, str(entry), "demo", "synthetic", "--output", str(tmp_path / "demo")],
        capture_output=True, text=True, timeout=300)
    assert demo.returncode == 0, demo.stderr
    assert (tmp_path / "demo/synthetic_demo.json").is_file()
    refused = subprocess.run(
        [sys.executable, str(entry), "atlas", "build", "--destination", str(tmp_path / "atlas")],
        capture_output=True, text=True, timeout=120)
    assert refused.returncode == 1
    assert refused.stderr.startswith("Error: ") and "--accept-noncommercial-license" in refused.stderr
    module = load_module("autohijdra_frozen_entry", "packaging/autohijdra_app.py")
    assert module._command_line_arguments(["-psn_0_12345"]) == []
    assert module._command_line_arguments(["-psn_0_1", "doctor"]) == ["doctor"]


def test_research_demo_and_atlas_tools_are_wrappers_around_the_packaged_code(tmp_path):
    from autohijdra.application import atlas_builder, demo
    from research.tools import build_hijdra_atlas, technical_demo

    assert build_hijdra_atlas.SOURCE_HASHES == atlas_builder.SOURCE_HASHES
    assert build_hijdra_atlas.SOURCE_PATHS == atlas_builder.SOURCE_PATHS
    first = technical_demo.synthetic_demo(tmp_path / "research")
    second = demo.synthetic_demo(tmp_path / "packaged", release=technical_demo.RELEASE)
    assert first == second
    for name in demo.DEMO_FILES:
        assert (tmp_path / "research" / name).read_bytes() == (
            tmp_path / "packaged" / name).read_bytes()
    demo.verify_synthetic_result(first, release=technical_demo.RELEASE)
    technical_demo.verify_synthetic_result(second)


def test_quickstart_workflow_commands_run_as_written(tmp_path, monkeypatch):
    """Every `autohijdra` line of the quickstart CI job works on this checkout."""
    import shlex

    from typer.testing import CliRunner

    from autohijdra.cli import app
    from autohijdra.export import verify_bundle

    workflow = repository_file(".github/workflows/quickstart.yml").read_text(encoding="utf-8")
    for needle in ("ubuntu-latest, macos-latest, windows-latest", "pip wheel --no-deps",
                   "python -m venv quickstart-env", "wheelhouse/autohijdra-*.whl"):
        assert needle in workflow, needle
    joined = workflow.replace("\\\n", " ")
    commands = [line.strip() for line in joined.splitlines() if line.strip().startswith("autohijdra ")]
    stages = [shlex.split(command)[1] for command in commands]
    for stage in ("demo", "imported-mask", "grade", "finalize", "export"):
        assert stage in stages, stage
    assert stages.index("demo") < stages.index("imported-mask") < stages.index("grade") \
        < stages.index("finalize") < stages.index("export")
    monkeypatch.chdir(tmp_path)
    for name in ("AUTOHIJDRA_ATLAS_DIR", "AUTOHIJDRA_DEBUG", "AUTOHIJDRA_NIFTI_HEADER_POLICY"):
        monkeypatch.delenv(name, raising=False)
    runner = CliRunner()
    for command in commands:
        result = runner.invoke(app, shlex.split(command)[1:])
        assert result.exit_code == 0, f"{command}\n{result.output}"
    verify_bundle(tmp_path / "quickstart/export")
    review = json.loads((tmp_path / "quickstart/export/review.json").read_text(encoding="utf-8"))
    assert review["review_state"] == "finalized"
    assert review["reviewed_totals"] == {"cistern": 13, "ventricle": 6, "total": 19}
