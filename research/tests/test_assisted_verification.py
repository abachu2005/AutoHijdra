import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from research.tools.verify_assisted_workflow import (
    distribution_versions,
    normalize_distribution_name,
    runtime_command,
    sources,
)


@pytest.mark.parametrize("name", [
    "PySide6_Essentials", "PYSIDE6-ESSENTIALS", "pyside6.essentials",
    "PySide6__..--Essentials",
])
def test_distribution_name_pep503_normalization(name):
    assert normalize_distribution_name(name) == "pyside6-essentials"


@pytest.mark.parametrize("installed", [
    "PySide6_Essentials", "PYSIDE6-ESSENTIALS", "pyside6.essentials",
])
@pytest.mark.parametrize("requested", [
    "PySide6-Essentials", "pyside6_essentials", "PYSIDE6.ESSENTIALS",
])
def test_distribution_versions_normalizes_stored_and_requested_names(installed, requested):
    distribution = SimpleNamespace(metadata={"Name": installed}, version="6.12.1")
    assert distribution_versions([requested, "missing-package"], [distribution]) == {
        requested: "6.12.1", "missing-package": "not-installed",
    }


def test_distribution_versions_reports_truly_absent_packages():
    assert distribution_versions(["PySide6-Essentials", "torch"], []) == {
        "PySide6-Essentials": "not-installed", "torch": "not-installed",
    }


def test_actual_runtime_command_uses_normalized_metadata_in_child_interpreter(tmp_path):
    # Synthetic dist-info exercises the real metadata reader and production child command.
    distribution = tmp_path / "pyside6_essentials-6.12.1.dist-info"
    distribution.mkdir()
    (distribution / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: PySide6_Essentials\nVersion: 6.12.1\n")
    command = runtime_command(Path(sys.executable))
    # -S keeps installed environments out of this isolated metadata fixture.
    command.insert(1, "-S")
    environment = {**os.environ, "PYTHONPATH": str(tmp_path)}
    process = subprocess.run(command, env=environment, check=True,
                             capture_output=True, text=True, cwd=tmp_path)
    packages = json.loads(process.stdout)["packages"]
    assert packages["PySide6-Essentials"] == "6.12.1"
    assert packages["torch"] == "not-installed"


def test_source_manifest_includes_untracked_python_and_detects_changes(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "tests").mkdir()
    config = tmp_path / "pyproject.toml"
    config.write_text("[project]\nname='fixture'\n")
    source = tmp_path / "src" / "new.py"
    source.write_text("value = 1\n")
    manifest = sources(tmp_path)
    assert set(manifest) == {"pyproject.toml", "src/new.py"}
    source.write_text("value = 2\n")
    updated = sources(tmp_path)
    assert manifest["src/new.py"] != updated["src/new.py"]
    assert manifest["pyproject.toml"] == updated["pyproject.toml"]
