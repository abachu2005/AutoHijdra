"""Interrupted acquisition must remain safely retryable without trusting partial bytes."""
import hashlib

import pytest

from autohijdra.application.assets import AssetError, download_verified


def test_interrupted_download_restarts_and_verifies(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"public-model-test" * 100)
    target = tmp_path / "model" / "checkpoint.pth"
    expected = hashlib.sha256(source.read_bytes()).hexdigest()

    def interrupted(*_):
        raise OSError("simulated connection interruption")

    with pytest.raises(AssetError, match="connection interruption"):
        download_verified(source.as_uri(), target, sha256=expected, progress=interrupted)
    assert not target.exists()
    assert not target.with_name(target.name + ".part").exists()
    report = download_verified(source.as_uri(), target, sha256=expected)
    assert report["status"] == "downloaded"
    assert target.read_bytes() == source.read_bytes()
    assert download_verified(source.as_uri(), target, sha256=expected)["status"] == "already-present"


def test_stale_partial_does_not_become_a_checkpoint(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"verified")
    target = tmp_path / "checkpoint.pth"
    target.with_name(target.name + ".part").write_bytes(b"unfinished")
    download_verified(
        source.as_uri(), target, sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    )
    assert target.read_bytes() == b"verified"
    assert not target.with_name(target.name + ".part").exists()


def test_corrupt_existing_asset_is_preserved_and_refused(tmp_path):
    source = tmp_path / "source.bin"
    source.write_bytes(b"verified")
    target = tmp_path / "checkpoint.pth"
    target.write_bytes(b"researcher existing bytes")
    with pytest.raises(AssetError, match="exists but"):
        download_verified(
            source.as_uri(), target, sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        )
    assert target.read_bytes() == b"researcher existing bytes"
