"""No patient downloads are needed to verify archive staging."""
import hashlib
from pathlib import Path
import zipfile

import pytest

from research.tools import stage_public_archives as staging


def prepare(tmp_path, monkeypatch, name, entries):
    directory = tmp_path / name
    directory.mkdir()
    archive = directory / "upstream.zip"
    with zipfile.ZipFile(archive, "w") as stream:
        for member, data in entries:
            info = zipfile.ZipInfo(member)
            # Preserve malicious names: Windows ZipInfo normalizes backslashes.
            info.filename = member
            stream.writestr(info, data)
    monkeypatch.setitem(staging.SOURCES, name, {
        "url": "https://example.org/not-fetched",
        "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
    })
    return archive


def test_verified_archive_extracts_without_network(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch, "fixture", [("data/readme.txt", "synthetic")])
    result = staging.stage("fixture", tmp_path)
    assert result["status"] == "staged_not_evaluated"
    assert (tmp_path / "fixture/extracted/data/readme.txt").read_text() == "synthetic"


@pytest.mark.parametrize("name", ["../escape", "/absolute", "dir\\escape", "C:drive", "a\x00b"])
def test_unsafe_archive_never_extracts(tmp_path, monkeypatch, name):
    prepare(tmp_path, monkeypatch, "fixture", [(name, "bad")])
    with pytest.raises(ValueError, match="unsafe"):
        staging.stage("fixture", tmp_path)
    assert not (tmp_path / "escape").exists()


def test_corrupted_archive_fails_hash_before_extraction(tmp_path, monkeypatch):
    archive = prepare(tmp_path, monkeypatch, "fixture", [("good", "good")])
    archive.write_bytes(archive.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="checksum"):
        staging.stage("fixture", tmp_path)
