"""Lightweight safety checks; these do not replace real checkpoint evaluation."""
import importlib.util
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "research/tools/test_swin_checkpoint.py"


def test_checkpoint_hash_is_streamed(tmp_path):
    spec = importlib.util.spec_from_file_location("swin_smoke", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    value = tmp_path / "value"
    value.write_bytes(b"abc")
    assert module.sha256(value) == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_tampered_checkpoint_fails_before_import_or_output(tmp_path):
    checkpoint = tmp_path / "checkpoint"
    checkpoint.write_bytes(b"not model weights")
    output = tmp_path / "output"
    result = subprocess.run(
        [sys.executable, str(RUNNER), "--checkpoint", str(checkpoint),
         "--sha256", "0" * 64, "--image", "missing.nii.gz",
         "--reference", "missing-reference.nii.gz", "--output", str(output)],
        text=True, capture_output=True,
    )
    assert result.returncode != 0
    assert "checkpoint checksum mismatch" in result.stderr
    assert not output.exists()


def test_existing_attempt_is_not_overwritten(tmp_path):
    import hashlib

    checkpoint = tmp_path / "checkpoint"
    checkpoint.write_bytes(b"not model weights")
    output = tmp_path / "output"
    output.mkdir()
    marker = output / "preserved"
    marker.write_text("first attempt")
    result = subprocess.run(
        [sys.executable, str(RUNNER), "--checkpoint", str(checkpoint),
         "--sha256", hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
         "--image", "missing.nii.gz", "--reference", "missing-reference.nii.gz",
         "--output", str(output)],
        text=True, capture_output=True,
    )
    assert result.returncode != 0
    assert "choose a fresh output directory" in result.stderr
    assert marker.read_text() == "first attempt"
