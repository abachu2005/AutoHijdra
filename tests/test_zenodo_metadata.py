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
    saved = json.loads(receipt.read_text())
    assert saved["deposition_id"] == 123
    assert saved["status"] == "upload_pending"
    assert saved["pending_asset"] == "CITATION.cff"
    assert saved["asset_digests"]["CITATION.cff"]["sha256"]
    assert calls == ["POST", "PUT"]
    assert "token" not in receipt.read_text()


def configure(tmp_path, monkeypatch, *flags, assets=None):
    receipt = tmp_path / "receipt.json"
    if assets is None:
        asset = tmp_path / "release.zip"
        asset.write_bytes(b"prepared release")
        assets = [asset]
    monkeypatch.setenv("ZENODO_ACCESS_TOKEN", "local-test-not-a-real-token")
    monkeypatch.setattr(sys, "argv", [
        "publish_zenodo", "--metadata", str(ROOT / "packaging/zenodo_metadata.json"),
        "--receipt", str(receipt),
        *[arg for asset in assets for arg in ("--asset", str(asset))], *flags,
    ])
    return receipt, assets


class Remote:
    """Mock Zenodo; every write asserts its intent is already durable."""
    def __init__(self, receipt):
        self.receipt = receipt
        self.calls = []
        self.fail_upload = None
        self.fail_publish = False
        self.deposition = {"id": 123, "submitted": False, "metadata": {}, "files": [],
                           "links": {"bucket": "https://zenodo.org/api/files/test"}}

    def __call__(self, url, token, *, method="GET", data=None, **kwargs):
        publisher.allowed_url(url, method)
        self.calls.append((method, url))
        saved = json.loads(self.receipt.read_text())
        if method == "POST" and url == publisher.ROOT:
            assert saved["status"] == "create_pending"
        elif method == "PUT" and "/api/files/" in url:
            assert saved["status"] == "upload_pending"
            name = publisher.urllib.parse.unquote(url.rsplit("/", 1)[1])
            self.deposition["files"].append({
                "filename": name, "filesize": len(data),
                "checksum": "md5:" + publisher.hashlib.md5(data).hexdigest(),
            })
            if self.fail_upload == name:
                self.fail_upload = None
                raise RuntimeError("interrupted upload after server acceptance")
        elif method == "PUT":
            assert saved["status"] == "metadata_pending"
            self.deposition["metadata"] = json.loads(data)["metadata"]
        elif method == "POST":
            assert saved["status"] == "publish_pending"
            self.deposition.update(submitted=True, doi="10.5281/zenodo.123")
            self.deposition["links"]["record_html"] = "https://zenodo.org/records/123"
            if self.fail_publish:
                raise RuntimeError("interrupted publication after server acceptance")
        return json.loads(json.dumps(self.deposition))


def test_validate_only_needs_no_token_or_receipt_writes(tmp_path, monkeypatch, capsys):
    receipt, _ = configure(tmp_path, monkeypatch, "--validate-only")
    monkeypatch.delenv("ZENODO_ACCESS_TOKEN")
    monkeypatch.delenv("ZENODO_TOKEN", raising=False)
    receipt.write_text("prior receipt must remain untouched")
    monkeypatch.setattr(publisher, "request", lambda *a, **k: pytest.fail("network access"))
    publisher.main()
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "validated"
    assert result["version"] == "0.2.1"
    assert len(result["asset_digests"]["release.zip"]["sha256"]) == 64
    assert receipt.read_text() == "prior receipt must remain untouched"


def test_partial_upload_resume_reconciles_before_retry(tmp_path, monkeypatch):
    first, second = tmp_path / "first.zip", tmp_path / "second.json"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    receipt, assets = configure(tmp_path, monkeypatch, assets=[first, second])
    remote = Remote(receipt)
    remote.fail_upload = first.name
    monkeypatch.setattr(publisher, "request", remote)
    with pytest.raises(RuntimeError):
        publisher.main()
    assert json.loads(receipt.read_text())["status"] == "upload_pending"
    previous_calls = len(remote.calls)
    configure(tmp_path, monkeypatch, "--resume", assets=assets)
    publisher.main()
    retries = remote.calls[previous_calls:]
    assert retries[0] == ("GET", publisher.ROOT + "/123")
    assert sum(method == "POST" for method, _ in remote.calls) == 1
    assert [url.rsplit("/", 1)[1] for method, url in remote.calls
            if method == "PUT" and "/files/" in url] == ["first.zip", "second.json"]
    assert json.loads(receipt.read_text())["status"] == "draft"


def test_failed_unaccepted_upload_is_retried_after_get(tmp_path, monkeypatch):
    receipt, assets = configure(tmp_path, monkeypatch)
    remote = Remote(receipt)
    remote.fail_upload = assets[0].name
    monkeypatch.setattr(publisher, "request", remote)
    with pytest.raises(RuntimeError):
        publisher.main()
    remote.deposition["files"] = []  # The upload did not reach the server.
    configure(tmp_path, monkeypatch, "--resume", assets=assets)
    publisher.main()
    assert sum(method == "POST" for method, _ in remote.calls) == 1
    assert sum(method == "PUT" and "/files/" in url for method, url in remote.calls) == 2


def test_ambiguous_publish_resume_already_published_only_gets(tmp_path, monkeypatch):
    receipt, assets = configure(tmp_path, monkeypatch, "--publish")
    remote = Remote(receipt)
    remote.fail_publish = True
    monkeypatch.setattr(publisher, "request", remote)
    with pytest.raises(RuntimeError):
        publisher.main()
    assert json.loads(receipt.read_text())["status"] == "publish_pending"
    count = len(remote.calls)
    configure(tmp_path, monkeypatch, "--resume", "--publish", assets=assets)
    publisher.main()
    assert remote.calls[count:] == [("GET", publisher.ROOT + "/123")]
    assert json.loads(receipt.read_text())["status"] == "published"
    # Repeating explicit resume is also read-only.
    publisher.main()
    assert remote.calls[count:] == [("GET", publisher.ROOT + "/123")] * 2


def test_ambiguous_publish_still_draft_cannot_repeat_post(tmp_path, monkeypatch):
    receipt, assets = configure(tmp_path, monkeypatch, "--publish")
    remote = Remote(receipt)
    remote.fail_publish = True
    monkeypatch.setattr(publisher, "request", remote)
    with pytest.raises(RuntimeError):
        publisher.main()
    remote.deposition["submitted"] = False
    count = len(remote.calls)
    original = receipt.read_bytes()
    configure(tmp_path, monkeypatch, "--resume", "--publish", assets=assets)
    with pytest.raises(SystemExit):
        publisher.main()
    assert remote.calls[count:] == [("GET", publisher.ROOT + "/123")]
    assert receipt.read_bytes() == original


def test_ambiguous_initial_creation_requires_manual_identity(tmp_path, monkeypatch):
    receipt, assets = configure(tmp_path, monkeypatch)
    calls = []

    def interrupted(url, token, **kwargs):
        calls.append(kwargs.get("method", "GET"))
        assert json.loads(receipt.read_text())["status"] == "create_pending"
        raise RuntimeError("initial response lost")

    monkeypatch.setattr(publisher, "request", interrupted)
    with pytest.raises(RuntimeError):
        publisher.main()
    saved = json.loads(receipt.read_text())
    assert saved["operation_id"]
    assert "deposition_id" not in saved
    configure(tmp_path, monkeypatch, "--resume", assets=assets)
    with pytest.raises(SystemExit):
        publisher.main()
    assert calls == ["POST"]
    remote = Remote(receipt)
    monkeypatch.setattr(publisher, "request", remote)
    configure(tmp_path, monkeypatch, "--resume", "--deposition-id", "123", assets=assets)
    publisher.main()
    assert remote.calls[0] == ("GET", publisher.ROOT + "/123")
    assert not any(method == "POST" for method, _ in remote.calls)


@pytest.mark.parametrize("change", ["local", "remote", "extra"])
def test_resume_rejects_changed_asset_digests(tmp_path, monkeypatch, change):
    receipt, assets = configure(tmp_path, monkeypatch)
    remote = Remote(receipt)
    remote.fail_upload = assets[0].name
    monkeypatch.setattr(publisher, "request", remote)
    with pytest.raises(RuntimeError):
        publisher.main()
    if change == "local":
        assets[0].write_bytes(b"changed")
    elif change == "remote":
        remote.deposition["files"][0]["checksum"] = "md5:" + "0" * 32
    else:
        remote.deposition["files"].append({"filename": "unknown.zip", "checksum": "0" * 32})
    count = len(remote.calls)
    configure(tmp_path, monkeypatch, "--resume", assets=assets)
    with pytest.raises(SystemExit):
        publisher.main()
    assert all(method == "GET" for method, _ in remote.calls[count:])


@pytest.mark.parametrize("url", [
    "http://zenodo.org/api/files/test", "https://sandbox.zenodo.org/api/files/test",
    "https://zenodo.org.evil.test/api/files/test", "https://secret@zenodo.org/api/files/test",
    "https://zenodo.org:443/api/files/test", "https://zenodo.org/api/files/test?access_token=secret",
    "https://zenodo.org/api/files/test#secret", "https://zenodo.org/api/files/../test",
])
def test_bad_bucket_cannot_receive_credentials_or_leak(tmp_path, monkeypatch, capsys, url):
    receipt, _ = configure(tmp_path, monkeypatch)
    calls = []

    def fake(url_arg, token, **kwargs):
        calls.append(url_arg)
        return {"id": 123, "links": {"bucket": url}}

    monkeypatch.setattr(publisher, "request", fake)
    with pytest.raises(SystemExit):
        publisher.main()
    assert calls == [publisher.ROOT]
    assert url not in receipt.read_text()
    output = capsys.readouterr()
    assert "secret" not in output.err + output.out + receipt.read_text()


@pytest.mark.parametrize("token", ["secret\ninjection", "secret\rheader", "secret?query", "Bearer secret"])
def test_malformed_token_not_leaked(tmp_path, monkeypatch, capsys, token):
    receipt, _ = configure(tmp_path, monkeypatch)
    monkeypatch.setenv("ZENODO_ACCESS_TOKEN", token)
    monkeypatch.setattr(publisher, "request", lambda *a, **k: pytest.fail("network access"))
    with pytest.raises(SystemExit):
        publisher.main()
    assert "secret" not in capsys.readouterr().err
    assert not receipt.exists()


@pytest.mark.parametrize("url", [
    "https://secret@zenodo.org/api/deposit/depositions/123",
    "https://zenodo.org/api/deposit/depositions/123?access_token=secret",
    "https://evil.test/api/deposit/depositions/123",
    "https://zenodo.org/api/deposit/depositions/123/actions/publish",
])
def test_request_rejects_unapproved_get_endpoints(monkeypatch, url):
    monkeypatch.setattr(publisher.urllib.request, "build_opener",
                        lambda *a: pytest.fail("network access"))
    with pytest.raises(ValueError, match="invalid Zenodo endpoint"):
        publisher.request(url, "local-token")


def test_redirects_never_forward_authorization():
    handler = publisher.NoRedirect()
    with pytest.raises(RuntimeError, match="redirects"):
        handler.redirect_request(None, None, 302, "", {}, "https://evil.test")


def test_network_error_does_not_echo_token_or_url(monkeypatch):
    class Opener:
        def open(self, *args, **kwargs):
            raise publisher.urllib.error.URLError("https://secret@evil.test?token=secret")

    monkeypatch.setattr(publisher.urllib.request, "build_opener", lambda *a: Opener())
    with pytest.raises(RuntimeError) as error:
        publisher.request(publisher.ROOT + "/123", "secret")
    assert "secret" not in str(error.value)


def test_legacy_draft_receipt_can_resume(tmp_path, monkeypatch):
    receipt, _ = configure(tmp_path, monkeypatch, "--resume")
    receipt.write_text('{"deposition_id":123,"status":"draft_created"}')
    remote = Remote(receipt)
    monkeypatch.setattr(publisher, "request", remote)
    publisher.main()
    assert remote.calls[0] == ("GET", publisher.ROOT + "/123")
    assert not any(method == "POST" for method, _ in remote.calls)
    assert json.loads(receipt.read_text())["asset_digests"]


def test_metadata_update_lost_response_is_reconciled_without_rewrite(tmp_path, monkeypatch):
    receipt, assets = configure(tmp_path, monkeypatch)
    remote = Remote(receipt)

    def interrupted(url, token, **kwargs):
        result = remote(url, token, **kwargs)
        if kwargs.get("method") == "PUT" and url == publisher.ROOT + "/123":
            raise RuntimeError("metadata response lost")
        return result

    monkeypatch.setattr(publisher, "request", interrupted)
    with pytest.raises(RuntimeError):
        publisher.main()
    assert json.loads(receipt.read_text())["status"] == "metadata_pending"
    count = len(remote.calls)
    monkeypatch.setattr(publisher, "request", remote)
    configure(tmp_path, monkeypatch, "--resume", assets=assets)
    publisher.main()
    assert all(method == "GET" for method, _ in remote.calls[count:])
    assert json.loads(receipt.read_text())["status"] == "draft"


def test_malicious_record_url_is_never_persisted_or_echoed(tmp_path, monkeypatch, capsys):
    receipt, assets = configure(tmp_path, monkeypatch, "--publish")
    remote = Remote(receipt)
    remote.fail_publish = True
    monkeypatch.setattr(publisher, "request", remote)
    with pytest.raises(RuntimeError):
        publisher.main()
    remote.deposition["links"]["record_html"] = "https://zenodo.org/records/123?token=secret"
    original = receipt.read_bytes()
    configure(tmp_path, monkeypatch, "--resume", assets=assets)
    with pytest.raises(SystemExit):
        publisher.main()
    assert receipt.read_bytes() == original
    output = capsys.readouterr()
    assert "secret" not in output.out + output.err + receipt.read_text()


def test_untrusted_receipt_fields_not_echoed_or_copied(tmp_path, monkeypatch, capsys):
    receipt, _ = configure(tmp_path, monkeypatch, "--resume")
    receipt.write_text(json.dumps({
        "deposition_id": 123, "status": "draft_created",
        "token": "secret", "record_url": "https://evil.test?token=secret",
    }))
    remote = Remote(receipt)
    monkeypatch.setattr(publisher, "request", remote)
    publisher.main()
    assert "secret" not in receipt.read_text() + capsys.readouterr().out


@pytest.mark.parametrize("identity", [True, -1, "123", "https://secret@evil.test"])
def test_malformed_receipt_identity_never_reaches_network(tmp_path, monkeypatch, capsys, identity):
    receipt, _ = configure(tmp_path, monkeypatch, "--resume")
    receipt.write_text(json.dumps({"deposition_id": identity, "status": "draft_created"}))
    monkeypatch.setattr(publisher, "request", lambda *a, **k: pytest.fail("network access"))
    with pytest.raises(SystemExit):
        publisher.main()
    assert "secret" not in capsys.readouterr().err
