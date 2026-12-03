"""Cheap CLI safety checks for bounded development experiments."""
from pathlib import Path
import subprocess
import sys

import pytest


TOOLS = Path(__file__).resolve().parents[1] / "tools"


@pytest.mark.parametrize("script", [
    "pilot_swin_finetune.py", "diagnose_swin_errors.py", "check_swin_crop.py",
])
def test_existing_output_is_preserved_before_heavy_imports(tmp_path, script):
    output = tmp_path / "existing"
    output.mkdir()
    marker = output / "first-attempt"
    marker.write_text("preserve")
    result = subprocess.run(
        [sys.executable, str(TOOLS / script), "--root", str(tmp_path),
         "--output", str(output)],
        text=True, capture_output=True, timeout=15,
    )
    assert result.returncode != 0
    assert "FileExistsError" in result.stderr
    assert marker.read_text() == "preserve"


@pytest.mark.parametrize("script", [
    "pilot_swin_finetune.py", "diagnose_swin_errors.py", "check_swin_crop.py",
])
def test_help_does_not_require_model_runtime(script):
    result = subprocess.run(
        [sys.executable, str(TOOLS / script), "--help"],
        text=True, capture_output=True, timeout=15,
    )
    assert result.returncode == 0
    assert "--output" in result.stdout
