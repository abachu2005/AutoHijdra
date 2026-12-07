"""Local metadata validation must precede any remote deposition writes."""
import importlib.util
import json
from pathlib import Path
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("publish_zenodo", ROOT / "packaging/publish_zenodo.py")
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)


def metadata():
    return json.loads((ROOT / "packaging/zenodo_metadata.json").read_text())


def test_prepared_software_metadata_is_unwrapped_and_valid():
    assert publisher.validate_metadata(metadata())["version"] == "0.2.1"


@pytest.mark.parametrize("key", ["title", "description", "version", "license", "creators"])
def test_missing_required_metadata_is_rejected(key):
    payload = metadata()
    del payload[key]
    with pytest.raises(ValueError):
        publisher.validate_metadata(payload)


def test_wrapped_metadata_and_nonsoftware_upload_are_rejected():
    with pytest.raises(ValueError):
        publisher.validate_metadata({"metadata": metadata()})
    payload = metadata()
    payload["upload_type"] = "dataset"
    with pytest.raises(ValueError):
        publisher.validate_metadata(payload)


def test_missing_token_cannot_create_deposition(tmp_path, monkeypatch):
    monkeypatch.delenv("ZENODO_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("ZENODO_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", [
        "publish_zenodo", "--metadata", str(ROOT / "packaging/zenodo_metadata.json"),
        "--asset", str(ROOT / "CITATION.cff"), "--receipt", str(tmp_path / "receipt.json")])
    monkeypatch.setattr(publisher, "request", lambda *a, **k: pytest.fail("remote write"))
    with pytest.raises(SystemExit):
        publisher.main()
    assert not (tmp_path / "receipt.json").exists()


def test_existing_receipt_blocks_duplicate_deposition(tmp_path, monkeypatch):
    receipt = tmp_path / "receipt.json"
    original = b'{"deposition_id":123,"status":"draft_created"}'
    receipt.write_bytes(original)
    monkeypatch.setenv("ZENODO_ACCESS_TOKEN", "local-test-not-a-real-token")
    monkeypatch.setattr(sys, "argv", [
        "publish_zenodo", "--metadata", str(ROOT / "packaging/zenodo_metadata.json"),
        "--asset", str(ROOT / "CITATION.cff"), "--receipt", str(receipt)])
    monkeypatch.setattr(publisher, "request", lambda *a, **k: pytest.fail("duplicate remote write"))
    with pytest.raises(SystemExit):
        publisher.main()
    assert receipt.read_bytes() == original


def test_upload_failure_retains_draft_identity_for_retry(tmp_path, monkeypatch):
    receipt = tmp_path / "receipt.json"
    monkeypatch.setenv("ZENODO_ACCESS_TOKEN", "local-test-not-a-real-token")
    monkeypatch.setattr(sys, "argv", [
        "publish_zenodo", "--metadata", str(ROOT / "packaging/zenodo_metadata.json"),
        "--asset", str(ROOT / "CITATION.cff"), "--receipt", str(receipt)])
    calls = []

    def request(url, token, **kwargs):
        calls.append(kwargs.get("method", "GET"))
        if len(calls) == 1:
            return {"id": 123, "links": {"bucket": "https://zenodo.org/api/files/test"}}
        raise RuntimeError("simulated interrupted upload")

    monkeypatch.setattr(publisher, "request", request)
    with pytest.raises(RuntimeError, match="interrupted upload"):
        publisher.main()
    assert json.loads(receipt.read_text()) == {
        "deposition_id": 123, "status": "draft_created"}
    assert calls == ["POST", "PUT"]
    assert "token" not in receipt.read_text()
