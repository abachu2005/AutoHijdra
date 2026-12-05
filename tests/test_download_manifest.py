"""Verified release availability without invented installer links."""
from importlib import util
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from research.tools import build_technical_evidence as evidence
from research.tools import technical_demo

ROOT = Path(__file__).resolve().parents[1]
spec = util.spec_from_file_location("download_updater", ROOT / "packaging/update_download_manifest.py")
updater = util.module_from_spec(spec)
spec.loader.exec_module(updater)
sync_spec = util.spec_from_file_location("download_sync", ROOT / "packaging/sync_version.py")
sync = util.module_from_spec(sync_spec)
sync_spec.loader.exec_module(sync)
# The release under test is the one the evidence builder attests.
VERSION = evidence.RELEASE.removeprefix("v")
URL = f"https://github.com/example/autohijdra/releases/tag/v{VERSION}"


def manifest_path(tmp_path):
    path = tmp_path / "version.json"
    path.write_text(json.dumps(sync._expected_download(VERSION)))
    return path


def invoke(path, assets, *extra, url=URL):
    updater.main(["--manifest", str(path), "--assets", str(assets),
                  "--release-url", url, *extra])
    return json.loads(path.read_text())


def test_all_installers_preserve_legacy_contract(tmp_path):
    path = manifest_path(tmp_path)
    for name in updater.INSTALLERS.values():
        (tmp_path / name).write_bytes(b"verified installer fixture")
    result = invoke(path, tmp_path)
    assert result["status"] == "published"
    assert set(result["downloads"]) == {"macos", "windows", "linux"}
    for platform, name in updater.INSTALLERS.items():
        entry = result["downloads"][platform]
        assert entry["url"] == URL.replace("/tag/", "/download/") + "/" + name
        assert entry["sha256"] == hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()


@pytest.mark.parametrize("invalid", ["absent", "empty", "symlink"])
def test_missing_invalid_installer_does_not_mutate(tmp_path, invalid):
    path = manifest_path(tmp_path)
    before = path.read_bytes()
    for name in updater.INSTALLERS.values():
        (tmp_path / name).write_bytes(b"fixture")
    target = tmp_path / updater.INSTALLERS["macos"]
    target.unlink()
    if invalid == "empty":
        target.write_bytes(b"")
    elif invalid == "symlink":
        target.symlink_to(tmp_path / updater.INSTALLERS["linux"])
    with pytest.raises(SystemExit):
        invoke(path, tmp_path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("url", [
    URL + "?token=secret", URL + "#fragment", URL.replace("https:", "http:"),
    URL.replace("github.com", "github.com.evil"), URL.replace(f"v{VERSION}", "v0.0.9"),
    f"https://github.com/releases/tag/v{VERSION}",
])
def test_release_url_rejected_without_mutation(tmp_path, url):
    path = manifest_path(tmp_path)
    before = path.read_bytes()
    with pytest.raises(SystemExit):
        invoke(path, tmp_path, url=url)
    assert path.read_bytes() == before


def test_real_source_evidence_availability_and_partial_rejection(tmp_path, monkeypatch):
    path = manifest_path(tmp_path)
    evidence.build_public_source_archive(ROOT, tmp_path / "AutoHijdra-source.zip")
    demo = tmp_path / "demo"
    technical_demo.synthetic_demo(demo)
    verification = tmp_path / "verification.json"
    verification.write_text(json.dumps(
        {"release": evidence.RELEASE, "historical": False, "status": "passed"}))
    evaluation = tmp_path / "evaluation.json"
    current = {"release": evidence.RELEASE, "historical": False, "status": "completed",
               "attempted": 1, "completed": 1, "failed": 0, "independent_validation": False}
    evaluation.write_text(json.dumps(current))
    archive = tmp_path / "AutoHijdra-technical-evidence.zip"
    evidence.build_technical_evidence(ROOT, archive, verification=verification,
                                     public_evaluation=evaluation, historical_files=(),
                                     synthetic_demo=demo / "synthetic_demo.json")
    result = invoke(path, tmp_path, "--source-evidence")
    assert result["downloads"] == {}
    assert set(result["release_assets"]) == {"source", "evidence"}
    assert result["release_assets"]["evidence"]["sha256"] == evidence.sha256(archive)
    monkeypatch.setattr(sync, "_current", lambda: {
        "package": VERSION, "pyproject": VERSION, "citation": VERSION,
        "inno": VERSION, "download": result})
    monkeypatch.setattr(sync, "read_version", lambda: VERSION)
    assert sync.main(["--check"]) == 0
    before = path.read_bytes()
    archive.unlink()
    evaluation.write_text(json.dumps({**current, "status": "partial", "partial": True,
                                     "completion": "partial", "denominator": 2,
                                     "remaining_cases": 1, "partial_reason": "unfinished"}))
    evidence.build_technical_evidence(ROOT, archive, verification=verification,
                                     public_evaluation=evaluation, historical_files=(),
                                     synthetic_demo=demo / "synthetic_demo.json")
    with pytest.raises(SystemExit):
        invoke(path, tmp_path, "--source-evidence")
    assert path.read_bytes() == before


def test_download_page_uses_verified_urls_and_hides_absent_installers(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js unavailable for download-page script execution")
    html = (ROOT / "packaging/download/index.html").read_text()
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    entry = {"url": URL.replace("/tag/", "/download/") + "/AutoHijdra-source.zip",
             "sha256": "a" * 64, "size_bytes": 1}
    harness = """
const elements = {};
global.document = {getElementById: id => elements[id] ||= {hidden:true}};
global.fetch = () => Promise.resolve({ok:true, json:() => Promise.resolve(DATA)});
SCRIPT
setImmediate(() => console.log(JSON.stringify(elements)));
"""
    for downloads in ({}, {"macos": {**entry, "url": "https://evil.example/binary"}}):
        data = {"version": VERSION, "status": "published", "release_url": URL,
                "release_assets": {"source": entry}, "downloads": downloads,
                "files": {"macos": "FALSE-INSTALLER"}}
        process = subprocess.run([node, "-e", harness.replace("DATA", json.dumps(data))
                                  .replace("SCRIPT", script)], capture_output=True, text=True, check=True)
        elements = json.loads(process.stdout)
        assert elements["download-source"]["hidden"] is False
        assert elements["download-source"]["href"] == entry["url"]
        assert elements["download-macos"]["hidden"] is True
        assert "not published" in elements["release-status"]["textContent"]


def test_reproducibility_manifest_is_external_and_reports_drift(tmp_path, monkeypatch):
    manifest_spec = util.spec_from_file_location(
        "release_reproducibility", ROOT / "packaging/build_reproducibility_manifest.py")
    release = util.module_from_spec(manifest_spec)
    manifest_spec.loader.exec_module(release)
    source = tmp_path / "source.zip"
    evidence.build_public_source_archive(ROOT, source)
    technical_demo.synthetic_demo(tmp_path / "synthetic")
    hashes = tmp_path / "source_manifest.json"
    hashes.write_text(json.dumps({"src/autohijdra/domain.py": "a" * 64}))
    verification = tmp_path / "verification.json"
    verification.write_text(json.dumps({
        "status": "passed", "source_unchanged": True, "profile": "public",
        "counts": {"passed": 10}, "source_manifest_sha256": evidence.sha256(hashes),
        "command": "/Users/private/python", "endpoint": "https://private.local",
    }))
    monkeypatch.setattr(release, "sources", lambda root: {"src/autohijdra/domain.py": "b" * 64})
    result = release.build_manifest(root=ROOT, source=source,
                                   synthetic=tmp_path / "synthetic/synthetic_demo.json",
                                   verification=verification, source_manifest=hashes)
    assert result["verification_reference"]["source_differs_from_reference"] is True
    assert result["verification_reference"]["final_source_verification"] is False
    assert result["public_evaluation"]["status"] == "pending"
    assert result["evidence_archive"]["status"] == "not_built"
    assert result["source_archive"]["sha256"] == evidence.sha256(source)
    text = json.dumps(result)
    assert "/Users" not in text and "private.local" not in text
    assert "commit" not in result["source_freeze"]
    hashes.write_text(json.dumps({"src/autohijdra/domain.py": "c" * 64}))
    with pytest.raises(ValueError, match="hash mismatch"):
        release.build_manifest(root=ROOT, source=source,
                               synthetic=tmp_path / "synthetic/synthetic_demo.json",
                               verification=verification, source_manifest=hashes)


def test_synthetic_demo_artifacts_are_byte_deterministic(tmp_path):
    first = technical_demo.synthetic_demo(tmp_path / "first")
    second = technical_demo.synthetic_demo(tmp_path / "second")
    assert first == second
    names = ["synthetic_demo.json", *first["artifact_hashes"]]
    for name in names:
        assert (tmp_path / "first" / name).read_bytes() == (tmp_path / "second" / name).read_bytes()
