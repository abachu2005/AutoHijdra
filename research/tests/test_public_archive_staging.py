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


def test_download_needs_the_terms_acknowledgement(tmp_path, monkeypatch):
    archive = prepare(tmp_path, monkeypatch, "fixture", [("good", "good")])
    archive.unlink()
    monkeypatch.setattr(staging.urllib.request, "urlopen", lambda *a, **k: pytest.fail("fetched"))
    with pytest.raises(ValueError, match="--accept-dataset-terms"):
        staging.stage("fixture", tmp_path)
    monkeypatch.setattr("sys.argv", ["stage", "--root", str(tmp_path), "--dataset", "bhsd"])
    with pytest.raises(ValueError, match="--accept-dataset-terms"):
        staging.main()


def test_acknowledged_download_is_verified_before_extraction(tmp_path, monkeypatch):
    archive = prepare(tmp_path, monkeypatch, "fixture", [("data/readme.txt", "synthetic")])
    payload = archive.read_bytes()
    archive.unlink()
    requested = []

    def fake_urlopen(request, timeout):
        requested.append(request.full_url)
        return __import__("io").BytesIO(payload)

    monkeypatch.setattr(staging.urllib.request, "urlopen", fake_urlopen)
    result = staging.stage("fixture", tmp_path, accept_dataset_terms=True)
    assert requested == ["https://example.org/not-fetched"]
    assert result["status"] == "staged_not_evaluated"
    assert (tmp_path / "fixture/extracted/data/readme.txt").read_text() == "synthetic"


def test_sources_are_pinned_to_immutable_locations():
    import json
    import re

    bhsd = staging.SOURCES["bhsd"]["url"]
    assert re.search(r"/resolve/[0-9a-f]{40}/label_192\.zip$", bhsd)
    assert "/resolve/main/" not in bhsd
    registry = json.loads((Path(__file__).resolve().parents[2] / "resources/datasets.json").read_text())
    by_id = {item["id"]: item for item in registry["datasets"]}
    registered = by_id["bhsd_pixel_192"]["files"][0]
    assert registered["download_url"] == bhsd
    assert registered["checksum"]["value"] == staging.SOURCES["bhsd"]["sha256"]
    assert staging.SOURCES["seg_cq500"]["url"].startswith("https://zenodo.org/api/records/8063221/")
