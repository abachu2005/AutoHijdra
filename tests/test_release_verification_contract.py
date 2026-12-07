"""Release evidence contracts independent of exact platform test totals."""

from importlib import util
from datetime import date
import json
from pathlib import Path
import re
from types import SimpleNamespace

import pytest

from research.tools import verify_assisted_workflow as verification

ROOT = Path(__file__).resolve().parents[1]
spec = util.spec_from_file_location("release_sync_version", ROOT / "packaging/sync_version.py")
sync = util.module_from_spec(spec)
spec.loader.exec_module(sync)


def _check_citation_publication(citation):
    """A release may carry its date before (or without) a DOI; never the reverse.

    A published release has a date as soon as it exists, while a DOI is issued
    separately and may never be. A DOI without a release date, a malformed
    value or a duplicated key is refused.
    """
    fields = {}
    for key in ("doi", "date-released"):
        values = re.findall(rf"^{key}:[ \t]*(.*)$", citation, re.M)
        assert len(values) <= 1, f"duplicate {key}"
        if values:
            fields[key] = values[0].strip().strip("\"'")
    assert "doi" not in fields or "date-released" in fields, "a DOI needs a release date"
    if "doi" in fields:
        assert re.fullmatch(r"10\.\d{4,9}/[^\s]+", fields["doi"]), "invalid DOI"
    if "date-released" in fields:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", fields["date-released"]), "invalid release date"
        date.fromisoformat(fields["date-released"])


def test_concrete_source_version_and_citation_match():
    from importlib.resources import files
    import autohijdra

    assert autohijdra.__version__ == "0.2.1"
    assert files("autohijdra").joinpath("resources/models.json").is_file()
    assert sync.read_version(ROOT) == "0.2.1"
    assert sync._match(ROOT / "pyproject.toml", sync.PROJECT_RE, "project version") == "0.2.1"
    assert sync._match(ROOT / "CITATION.cff", sync.CITATION_RE, "citation version") == "0.2.1"
    citation = (ROOT / "CITATION.cff").read_text()
    _check_citation_publication(citation)
    # The repository's citation file never carries a DOI that was not issued.
    assert not re.search(r"^doi:", citation, re.M) or re.search(r"^date-released:", citation, re.M)
    assert sync._expected_download("0.1.1")["status"] == "unpublished"


@pytest.mark.parametrize("citation", [
    "version: 0.1.1\n",
    "version: 0.1.1\ndate-released: 2026-12-03\n",          # released, no DOI issued
    "version: 0.1.1\ndoi: 10.5281/zenodo.123456\ndate-released: 2026-12-02\n",
    "version: 0.1.1\ndoi: '10.5281/zenodo.123456'\ndate-released: \"2026-12-02\"\n",
])
def test_citation_supports_unpublished_and_published_states(citation):
    _check_citation_publication(citation)


@pytest.mark.parametrize("metadata", [
    "doi: 10.5281/zenodo.123456\n",
    "date-released: 2026-02-30\n",
    "date-released: December 3, 2026\n",
    "date-released: 2026-12-03\ndate-released: 2026-12-04\n",
    "doi: pending\ndate-released: 2026-12-02\n",
    "doi: 10.5281/zenodo.123456\ndate-released: 2026-02-30\n",
    "doi: 10.5281/zenodo.123456\ndate-released: 20261202\n",
    "doi: 10.5281/zenodo.123456\ndoi: 10.5281/zenodo.654321\ndate-released: 2026-12-02\n",
])
def test_citation_rejects_partial_or_invalid_publication_metadata(metadata):
    with pytest.raises((AssertionError, ValueError)):
        _check_citation_publication("version: 0.1.1\n" + metadata)


def test_sync_checks_citation_without_mutating(tmp_path, monkeypatch):
    files = {
        "INIT": '__version__ = "0.1.1"\n',
        "PYPROJECT": '[project]\nversion = "0.1.1"\n',
        "CITATION": "version: 0.1.0\n",
        "ISS": '#define AppVersion "0.1.1"\n',
        "VERSION_JSON": json.dumps(sync._expected_download("0.1.1")),
    }
    for name, text in files.items():
        path = tmp_path / name
        path.write_text(text)
        monkeypatch.setattr(sync, name, path)
    monkeypatch.setattr(sync, "read_version", lambda: "0.1.1")
    assert sync.main(["--check", "--expect", "0.1.1"]) == 1
    assert sync.CITATION.read_text() == "version: 0.1.0\n"
    sync._sync_packaging("0.1.1")
    assert sync.main(["--check", "--expect", "0.1.1"]) == 0
    assert json.loads(sync.VERSION_JSON.read_text())["status"] == "unpublished"


def test_source_freeze_tracks_release_assets_not_unrelated_archives(tmp_path):
    inputs = [
        "pyproject.toml", "CITATION.cff", "src/new.py",
        "src/autohijdra/resources/models.json", "resources/atlases/manifest.json",
        "research/schema/study_schema.json", "research/templates/workbook.xlsx",
        "packaging/windows/installer.iss", ".github/workflows/test.yml",
        "research/aans/build_refined_abstract.py", "docs/RELEASE_NOTES_0.1.1.md",
    ]
    excluded = [
        "research/epilepsy_prognosis/src/other.py",
        "research/aans/archive/huge/build_refined_abstract.py",
        "src/__pycache__/generated.py", "src/volume.nii.gz",
        "packaging/dist/_internal/models.json", "packaging/build/generated.py",
        "research/generated/workbook.xlsx",
    ]
    for name in inputs + excluded:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture")
    before = verification.sources(tmp_path)
    assert set(before) == set(inputs)
    target = tmp_path / "research/templates/workbook.xlsx"
    target.write_text("changed workbook")
    assert before[target.relative_to(tmp_path).as_posix()] != verification.sources(tmp_path)[target.relative_to(tmp_path).as_posix()]


def _junit(tmp_path, extra="", profile="full"):
    path = tmp_path / "pytest.xml"
    cases = "".join(
        f'<testcase classname="tests.{name}" name="test_{index}"/>'
        for name, minimum in verification.required_suites(profile).items()
        for index in range(minimum)
    )
    path.write_text(f"<testsuites><testsuite>{cases}{extra}</testsuite></testsuites>")
    return path


def test_required_suites_allow_environment_count_variation(tmp_path):
    baseline = verification.junit_evidence(_junit(tmp_path))
    assert baseline["required_suite_deficits"] == {}
    varied = verification.junit_evidence(_junit(
        tmp_path, '<testcase classname="research.tests.test_optional" name="optional">'
        '<skipped message="Torch is not installed"/></testcase>'
        '<testcase classname="tests.test_extra" name="extra"/>'))
    assert varied["required_suite_deficits"] == {}
    assert varied["counts"]["tests"] == baseline["counts"]["tests"] + 2
    assert varied["counts"]["skipped"] == 1
    assert not varied["desktop_acceptance_skipped"]


def test_missing_required_suite_and_desktop_skip_are_explicit(tmp_path):
    path = tmp_path / "pytest.xml"
    path.write_text(
        '<testsuite><testcase classname="tests.test_desktop_gui" name="gui">'
        '<skipped message="desktop missing"/></testcase></testsuite>')
    record = verification.junit_evidence(path)
    assert "test_desktop_gui" in record["required_suite_deficits"]
    assert record["desktop_acceptance_skipped"] == ["tests.test_desktop_gui.gui"]


def test_missing_junit_cannot_satisfy_required_suites(tmp_path):
    record = verification.junit_evidence(tmp_path / "not-produced.xml")
    assert record["counts"]["tests"] == 0
    assert set(record["required_suite_deficits"]) == set(verification.REQUIRED_SUITES)


def test_public_coverage_does_not_require_private_spreadsheets(tmp_path):
    path = _junit(tmp_path, profile="public")
    assert verification.junit_evidence(path, "public")["required_suite_deficits"] == {}
    assert "test_research_package" in verification.junit_evidence(path)["required_suite_deficits"]
    assert "test_technical_evidence" in verification.required_suites("public")


def test_public_selection_matches_source_archive_exclusions(tmp_path):
    from research.tools.build_technical_evidence import SOURCE_EXCLUDED, source_name_allowed

    command = verification.test_command(Path("python"), tmp_path / "pytest.xml", "public")
    excluded = {arg.removeprefix("--ignore=") for arg in command if arg.startswith("--ignore=")}
    assert excluded == {name for name in SOURCE_EXCLUDED if name.endswith(".py")}
    for suite in verification.required_suites("public"):
        assert any(source_name_allowed(f"{directory}/{suite}.py")
                   and (ROOT / directory / f"{suite}.py").is_file()
                   for directory in ("tests", "research/tests"))
    assert not any(arg.startswith("--ignore=") for arg in
                   verification.test_command(Path("python"), tmp_path / "full.xml"))


def test_profile_contract_cannot_be_weakened_by_mutating_return_value():
    contract = verification.required_suites("public")
    contract.clear()
    assert verification.required_suites("public")["test_domain"] == 1
    with pytest.raises(ValueError, match="profile"):
        verification.required_suites("arbitrary")


def test_runner_registers_only_valid_pytest_hooks():
    manager = pytest.PytestPluginManager()
    manager.register(verification)
    manager.check_pending()


@pytest.mark.parametrize("tag, key", [("failure", "failures"), ("error", "errors")])
def test_real_failures_are_counted(tmp_path, tag, key):
    record = verification.junit_evidence(_junit(
        tmp_path, f'<testcase classname="tests.test_extra" name="broken"><{tag}/></testcase>'))
    assert record["counts"][key] == 1


def test_libreoffice_absent_is_explicit(monkeypatch):
    monkeypatch.setattr(verification.shutil, "which", lambda name: None)
    assert verification.libreoffice_unavailable_reason() == "LibreOffice executable is not installed"


def test_libreoffice_missing_mac_application_is_explicit(tmp_path, monkeypatch):
    launcher = tmp_path / "soffice"
    launcher.write_text(f'#!/bin/bash\nexec "{tmp_path}/LibreOffice.app/Contents/MacOS/soffice" "$@"\n')
    monkeypatch.setattr(verification.shutil, "which", lambda name: str(launcher))
    monkeypatch.setattr(verification.sys, "platform", "darwin")
    assert "launcher target is unavailable" in verification.libreoffice_unavailable_reason()


def test_existing_libreoffice_is_not_skipped_even_if_it_might_fail(tmp_path, monkeypatch):
    target = tmp_path / "LibreOffice.app/Contents/MacOS/soffice"
    target.parent.mkdir(parents=True)
    target.write_text("application")
    launcher = tmp_path / "soffice"
    launcher.write_text(f'#!/bin/bash\nexec "{target}" "$@"\n')
    monkeypatch.setattr(verification.shutil, "which", lambda name: str(launcher))
    monkeypatch.setattr(verification.sys, "platform", "darwin")
    assert verification.libreoffice_unavailable_reason() is None


def test_only_external_spreadsheet_test_receives_availability_skip(monkeypatch):
    def item(filename, name):
        markers = []
        return SimpleNamespace(path=Path(filename), name=name, add_marker=markers.append, markers=markers)

    spreadsheet = item("test_research_package.py", verification.SPREADSHEET_TEST)
    ordinary = item("test_research_package.py", "test_workbook_formula")
    other = item("test_other.py", verification.SPREADSHEET_TEST)
    monkeypatch.setattr(verification, "libreoffice_unavailable_reason", lambda: "not installed")
    verification.pytest_collection_modifyitems([spreadsheet, ordinary, other])
    assert len(spreadsheet.markers) == 1
    assert not ordinary.markers and not other.markers


def test_clean_test_environment_drops_source_and_pythonhome_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", "/other/src")
    monkeypatch.setenv("PYTHONHOME", "/other/python")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-x")
    monkeypatch.setenv("QT_QPA_PLATFORM", "xcb")
    environment = verification.test_environment(tmp_path, tmp_path / "package-env")
    assert environment["PYTHONPATH"] == str(tmp_path)
    assert "PYTHONHOME" not in environment
    assert environment["PYTEST_ADDOPTS"] == ""
    assert environment["QT_QPA_PLATFORM"] == "offscreen"
    assert environment["AUTOHIJDRA_VERIFICATION_PACKAGE_ENV"] == str(tmp_path / "package-env")


def test_clean_session_rejects_source_import(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOHIJDRA_VERIFICATION_PACKAGE_ENV", str(tmp_path / "other-env"))
    with pytest.raises(pytest.UsageError, match="source instead"):
        verification.pytest_sessionstart(None)
