"""What ships with AutoHijdra: licence texts, notices, one model registry.

These check files of the repository and of the installed package; nothing is
built or downloaded.
"""
from __future__ import annotations

import hashlib
import importlib.resources
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

from autohijdra import __version__
from autohijdra.application import assets

ROOT = Path(__file__).resolve().parents[1]


def repository_file(name: str) -> Path:
    path = ROOT / name
    if not path.is_file():
        pytest.skip(f"{name} is not part of this checkout")
    return path


def load_module(name: str, relative: str):
    spec = importlib.util.spec_from_file_location(name, repository_file(relative))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def attribution_network_is_mocked(monkeypatch):
    """No unit test contacts upstream, regardless of the host interpreter."""
    import io
    import urllib.request

    build_opener = urllib.request.build_opener

    class Response(io.BytesIO):
        def __init__(self, url, text):
            super().__init__(text.encode())
            self.url = url

        def geturl(self):
            return self.url

    def download(request, timeout):
        url = request.full_url
        if "/python/cpython/v" in url and url.endswith("Doc/license.rst"):
            return Response(url, "CPython incorporated-software acknowledgements\n")
        if "/python/cpython/v" in url and url.endswith("/LICENSE"):
            return Response(url, "Python Software Foundation License and history\n")
        if "/openssl/openssl/" in url and url.endswith(("/LICENSE", "/LICENSE.txt")):
            return Response(url, "OpenSSL release-specific license\n")
        raise OSError(f"unmocked attribution download: {url}")

    monkeypatch.setattr(urllib.request, "urlopen", download)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setattr(urllib.request, "build_opener", lambda *args: (
        pytest.fail("unmocked authenticated attribution download")))
    return build_opener


# ------------------------------------------------------------------ licences


def test_license_is_the_complete_apache_2_text():
    text = repository_file("LICENSE").read_text(encoding="utf-8")
    for needle in (
        "Apache License", "Version 2.0, January 2004",
        "TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION",
        "1. Definitions.", "2. Grant of Copyright License.", "3. Grant of Patent License.",
        "4. Redistribution.", "5. Submission of Contributions.", "6. Trademarks.",
        "7. Disclaimer of Warranty.", "8. Limitation of Liability.",
        "9. Accepting Warranty or Additional Liability.", "END OF TERMS AND CONDITIONS",
        "APPENDIX: How to apply the Apache License to your work.",
    ):
        assert needle in text, needle
    # Byte-identical to https://www.apache.org/licenses/LICENSE-2.0.txt
    assert hashlib.sha256(text.encode()).hexdigest() == (
        "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30")


def test_notice_and_third_party_notices_ship_in_the_repository_and_the_package():
    notice = repository_file("NOTICE").read_text(encoding="utf-8")
    assert "AutoHijdra" in notice and "THIRD_PARTY_NOTICES.md" in notice
    notices = repository_file("THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for needle in ("PySide6", "LGPL", "Qt", "NumPy", "SimpleITK", "nibabel", "pydicom",
                   "CC BY-NC 4.0", "CC BY-NC-SA 4.0"):
        assert needle in notices, needle
    # The copy inside the package (wheel, installers) is the same file.
    packaged = importlib.resources.files("autohijdra.resources").joinpath(
        "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert packaged == notices


def test_installer_collects_licence_texts_for_everything_it_bundles():
    collector = load_module("autohijdra_collect_licenses", "packaging/collect_licenses.py")
    datas = collector.license_datas()
    assert datas and all(Path(source).is_file() for source, _ in datas)
    assert all(folder == "licenses" or folder.startswith("licenses/") for _, folder in datas)
    top_level = {Path(source).name for source, folder in datas if folder == "licenses"}
    assert {"LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md"} <= top_level
    qt = {Path(source).name for source, folder in datas if folder == "licenses/Qt-PySide6"}
    assert qt == {"LGPL-3.0.txt", "GPL-3.0.txt"}
    # Qt for Python is LGPL: its texts and the package's own notices are collected.
    lgpl = repository_file("packaging/licenses/LGPL-3.0.txt").read_text(encoding="utf-8")
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in lgpl and "Version 3, 29 June 2007" in lgpl
    gpl = repository_file("packaging/licenses/GPL-3.0.txt").read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in gpl and "Version 3, 29 June 2007" in gpl
    bundled = {name.lower() for name in collector.bundled_distributions()}
    assert {"numpy", "scipy", "nibabel", "pydicom", "simpleitk", "typer", "pydantic"} <= bundled
    # Model and training frameworks are never part of an installer.
    assert not bundled & {"torch", "nnunetv2"}
    spec = repository_file("packaging/autohijdra.spec").read_text(encoding="utf-8")
    assert "license_datas()" in spec and "collect_analysis_licenses(a," in spec
    verifier = repository_file("packaging/verify_build.py").read_text(encoding="utf-8")
    for name in ("LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "LGPL-3.0.txt", "GPL-3.0.txt"):
        assert f'"{name}"' in verifier


def test_analysis_inventory_is_deterministic_and_component_specific(tmp_path, monkeypatch):
    from types import SimpleNamespace

    collector = load_module("distribution_inventory", "packaging/collect_licenses.py")
    verifier = load_module("distribution_verifier", "packaging/verify_build.py")
    source = tmp_path / "source"
    source.mkdir()
    (source / "module.py").write_text("value = 1\n")
    license_path = source / "example-1.2.3.dist-info/LICENSE"
    license_path.parent.mkdir()
    license_path.write_text("Example permissive license\n")

    class Distribution:
        version = "1.2.3"
        files = [Path("example/module.py"), Path("example-1.2.3.dist-info/LICENSE")]
        metadata = {"Name": "Example"}

        def locate_file(self, entry):
            if not str(entry):
                return source
            return source / "module.py" if entry.name == "module.py" else license_path

    monkeypatch.setattr(collector.metadata, "distributions", lambda: [Distribution()])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {"example": ["Example"]})
    analysis = SimpleNamespace(
        pure=[("example", str(source / "module.py"), "PYMODULE")],
        binaries=[], datas=[], scripts=[])
    first = collector.collect_analysis_licenses(analysis, tmp_path / "first")
    collector.collect_analysis_licenses(analysis, tmp_path / "second")
    raw = (tmp_path / "first/BUNDLED_COMPONENTS.json").read_text()
    assert raw == (tmp_path / "second/BUNDLED_COMPONENTS.json").read_text()
    assert str(tmp_path) not in raw
    inventory = json.loads(raw)
    by_name = {item["name"]: item for item in inventory["components"]}
    assert set(by_name) == {"example", "python"}
    assert by_name["example"]["version"] == "1.2.3"
    assert "example/LICENSE" in by_name["example"]["license_files"]
    bundle = tmp_path / "bundle"
    import shutil
    for destination, path, _ in first:
        target = bundle / Path(destination).relative_to("licenses")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    assert verifier.verify_attribution(bundle) == []
    (bundle / "example/LICENSE").unlink()
    assert "missing license file: example/LICENSE" in verifier.verify_attribution(bundle)


def test_license_collection_rejects_traversal_and_ignores_absent_packages(tmp_path, monkeypatch):
    from types import SimpleNamespace

    collector = load_module("distribution_safe_collector", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    analysis = SimpleNamespace(pure=[], binaries=[], datas=[], scripts=[])
    collector.collect_analysis_licenses(analysis, tmp_path / "licenses")
    inventory = json.loads((tmp_path / "licenses/BUNDLED_COMPONENTS.json").read_text())
    assert not inventory["required_missing"]
    assert "pyinstaller" not in {item["name"] for item in inventory["components"]}
    analysis.binaries = [("../escape.dll", "", "BINARY")]
    with pytest.raises(ValueError, match="unsafe"):
        collector.collect_analysis_licenses(analysis, tmp_path / "unsafe")


def test_missing_python_text_is_not_hidden_by_other_notices(tmp_path, monkeypatch):
    from types import SimpleNamespace

    collector = load_module("distribution_missing_python", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector, "_python_license", lambda: None)
    monkeypatch.setattr(collector.UpstreamNotices, "text",
                        lambda self, url: (_ for _ in ()).throw(OSError("offline")))
    with pytest.raises(ValueError, match="required installer attribution missing"):
        collector.collect_analysis_licenses(
            SimpleNamespace(pure=[], binaries=[], datas=[], scripts=[]), tmp_path)
    inventory = json.loads((tmp_path / "BUNDLED_COMPONENTS.json").read_text())
    assert "python: full interpreter LICENSE.txt missing" in inventory["required_missing"]


def test_openssl_compiled_into_python_gets_its_own_notice(tmp_path, monkeypatch):
    from types import SimpleNamespace

    collector = load_module("distribution_embedded_openssl", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "builtin_module_names", ("_ssl",))
    monkeypatch.setattr(collector.sys, "platform", "darwin")
    collector.collect_analysis_licenses(SimpleNamespace(
        pure=[], binaries=[("libpython3.11.dylib", "", "BINARY")],
        datas=[], scripts=[]), tmp_path)
    inventory = json.loads((tmp_path / "BUNDLED_COMPONENTS.json").read_text())
    openssl = next(item for item in inventory["components"] if item["name"] == "openssl")
    assert openssl["files"] == ["libpython3.11.dylib"]
    assert "OpenSSL/LICENSE.txt" in openssl["license_files"]


def test_verifier_does_not_accept_unrelated_license_basename(tmp_path):
    verifier = load_module("distribution_precise_verifier", "packaging/verify_build.py")
    (tmp_path / "LICENSE").write_text("unrelated")
    assert verifier.verify_attribution(tmp_path) == [
        "BUNDLED_COMPONENTS.json missing: actual component inventory required"]


def test_python_notices_match_312_runtime_and_have_public_provenance(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collector = load_module("distribution_python312", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.platform, "python_version", lambda: "3.12.16")
    monkeypatch.setattr(collector, "_python_license", lambda: None)
    collector.collect_analysis_licenses(
        SimpleNamespace(pure=[], binaries=[], datas=[], scripts=[]), tmp_path)
    inventory = json.loads((tmp_path / "BUNDLED_COMPONENTS.json").read_text())
    python = next(item for item in inventory["components"] if item["name"] == "python")
    assert python["version"] == "3.12.16"
    assert not inventory["review_gaps"]
    for record in inventory["license_files"]:
        if record["file"].startswith("Python/"):
            assert "/v3.12.16/" in record["source_url"]
            assert record["provenance"] == "versioned upstream"


def test_qt_embedded_notices_preserve_exact_metadata_and_license(tmp_path, monkeypatch):
    collector = load_module("distribution_qt_embedded", "packaging/collect_licenses.py")
    metadata_text = json.dumps({
        "Id": "zlib", "Version": "1.4", "LicenseId": "Zlib",
        "LicenseFile": "LICENSE", "Copyright": "Copyright zlib authors",
        "DownloadLocation": "https://example.org/zlib-1.4.tar.gz",
    })
    urls = []

    def text(self, url):
        urls.append(url)
        if "api.github.com" in url:
            return json.dumps({"tree": [
                {"path": "src/3rdparty/zlib/qt_attribution.json", "type": "blob"},
                {"path": "src/3rdparty/zlib/LICENSE", "type": "blob"},
            ], "truncated": False})
        return metadata_text if url.endswith(".json") else "Exact upstream zlib text"

    monkeypatch.setattr(collector.UpstreamNotices, "text", text)
    emitted = {}

    def emit(folder, filename, text, url):
        path = f"{folder}/{filename}"
        emitted[path] = (text, url)
        return path

    entries = collector._qt_notices(
        "6.12.1", ["PySide6/Qt/lib/libQt6Core.so.6"], collector.UpstreamNotices(), emit)
    assert entries[0]["version"] == "1.4"
    assert entries[0]["license"] == "Zlib"
    assert emitted[entries[0]["license_files"][0]][0] == metadata_text
    assert emitted[entries[0]["license_files"][1]][0] == "Exact upstream zlib text"
    assert all("/v6.12.1/" in url or "/v6.12.1?" in url for url in urls)
    assert collector._qt_repositories([
        "QtCore.framework/Versions/A/QtCore",
        "PySide6/Qt/plugins/imageformats/libqjpeg.so",
        "PySide6/Qt/lib/libQt6Svg.so.6",
    ]) == ["qtbase", "qtimageformats", "qtsvg"]
    with pytest.raises(ValueError, match="unmapped"):
        collector._qt_repositories(["libQt6Unmapped.so.6"])


def test_qt_rejects_incomplete_tree_and_missing_license(monkeypatch):
    collector = load_module("distribution_qt_fail_closed", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.UpstreamNotices, "text",
                        lambda self, url: '{"truncated": true, "tree": []}')
    with pytest.raises(ValueError, match="incomplete"):
        collector._qt_notices("6.12.1", [], collector.UpstreamNotices(), lambda *args: "")
    def text(self, url):
        if "api.github.com" in url:
            return '{"tree": [{"type": "blob", "path": "src/qt_attribution.json"}]}'
        return '{"Id": "test", "LicenseFile": "../escape/LICENSE"}'
    monkeypatch.setattr(collector.UpstreamNotices, "text", text)
    with pytest.raises(ValueError, match="not in source tree"):
        collector._qt_notices("6.12.1", [], collector.UpstreamNotices(), lambda *args: "")


def test_unknown_native_is_a_build_failure_not_a_review_gap(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collector = load_module("distribution_unknown_native", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector, "_native_system_attribution",
                        lambda *args: (_ for _ in ()).throw(ValueError("unknown")))
    with pytest.raises(ValueError, match="mystery.dll: native attribution unresolved"):
        collector.collect_analysis_licenses(SimpleNamespace(
            pure=[], binaries=[("mystery.dll", str(tmp_path / "mystery.dll"), "BINARY")],
            datas=[], scripts=[]), tmp_path / "attribution")
    inventory = json.loads((tmp_path / "attribution/BUNDLED_COMPONENTS.json").read_text())
    assert not inventory["review_gaps"]
    assert inventory["required_missing"]
    assert str(tmp_path) not in json.dumps(inventory)


def test_native_os_exception_needs_system_path_and_is_documented(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from pathlib import Path, PurePosixPath
    collector = load_module("distribution_os_native", "packaging/collect_licenses.py")
    class ResolvedSystemPath(PurePosixPath):
        def resolve(self):
            return self

    # Simulate the target OS path semantics as well as its platform name.
    monkeypatch.setattr(collector, "Path", lambda value: (
        ResolvedSystemPath(value) if str(value).startswith("/usr/lib/") else Path(value)))
    monkeypatch.setattr(collector.sys, "platform", "darwin")
    name, _, text, sources, exceptions = collector._native_system_attribution(
        "/usr/lib/libSystem.B.dylib", "libSystem.B.dylib", collector.UpstreamNotices())
    assert name == "apple-system-runtime" and not text
    assert sources and "LGPL" in exceptions[0]
    with pytest.raises(ValueError, match="no attributable"):
        collector._native_system_attribution(
            str(tmp_path / "libSystem.B.dylib"), "libSystem.B.dylib", collector.UpstreamNotices())
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    collector.collect_analysis_licenses(SimpleNamespace(
        pure=[], binaries=[("libSystem.B.dylib", "/usr/lib/libSystem.B.dylib", "BINARY")],
        datas=[], scripts=[]), tmp_path / "attribution")
    inventory = json.loads((tmp_path / "attribution/BUNDLED_COMPONENTS.json").read_text())
    assert inventory["native_libraries"][0]["components"] == ["native-apple-system-runtime"]
    component = next(item for item in inventory["components"]
                     if item["name"] == "native-apple-system-runtime")
    assert component["exceptions"] and component["license_files"]


def test_upstream_download_bounds_and_host_validation(monkeypatch):
    import io
    collector = load_module("distribution_bounded_network", "packaging/collect_licenses.py")
    upstream = collector.UpstreamNotices()
    with pytest.raises(ValueError, match="untrusted"):
        upstream.text("https://localhost/LICENSE")
    with pytest.raises(ValueError, match="untrusted"):
        upstream.text("http://raw.githubusercontent.com/project/LICENSE")
    class Response(io.BytesIO):
        def geturl(self):
            return "https://raw.githubusercontent.com/project/v1/LICENSE"
    monkeypatch.setattr(collector, "urlopen", lambda *args, **kwargs: Response(b"x" * (2 * 1024**2 + 1)))
    with pytest.raises(ValueError, match="too large"):
        upstream.text("https://raw.githubusercontent.com/project/v1/LICENSE")
    upstream.bytes = 32 * 1024**2
    with pytest.raises(ValueError, match="budget"):
        upstream.text("https://raw.githubusercontent.com/project/v1/LICENSE")


@pytest.mark.parametrize("gh_token,github_token,expected", [
    ("workflow-token", "fallback-token", "workflow-token"),
    ("", "fallback-token", "fallback-token"),
    (None, None, None),
])
def test_upstream_api_bearer_is_exact_host_only(
    monkeypatch, capsys, caplog, gh_token, github_token, expected,
):
    import io
    from types import SimpleNamespace

    collector = load_module("distribution_api_auth", "packaging/collect_licenses.py")
    for name, value in (("GH_TOKEN", gh_token), ("GITHUB_TOKEN", github_token)):
        if value is not None:
            monkeypatch.setenv(name, value)
    requests = []
    body = b"Exact upstream license\n"

    class Response(io.BytesIO):
        def geturl(self):
            return self.url

    def download(request, timeout):
        assert timeout == 15
        requests.append(request)
        response = Response(body)
        response.url = request.full_url
        return response

    monkeypatch.setattr(collector, "urlopen", download)
    monkeypatch.setattr(collector, "build_opener", lambda handler: SimpleNamespace(open=download))
    upstream = collector.UpstreamNotices()
    urls = [
        "https://api.github.com/repos/qt/qtbase/git/trees/v6.10.1?recursive=1",
        "https://raw.githubusercontent.com/qt/qtbase/v6.10.1/LICENSE",
        "https://www.sqlite.org/copyright.html",
    ]
    for url in urls:
        assert upstream.text(url) == body.decode()
        assert upstream.text(url) == body.decode()  # Cached without another request.
    assert len(requests) == 3 and upstream.bytes == 3 * len(body)
    assert requests[0].get_header("Authorization") == (
        f"Bearer {expected}" if expected else None)
    assert all(request.get_header("Authorization") is None for request in requests[1:])
    assert all(request.get_header("User-agent") == "AutoHijdra-attribution/1"
               for request in requests)
    for url in ("https://api.github.com.evil.example/LICENSE",
                "https://evil-api.github.com/LICENSE", "http://api.github.com/LICENSE"):
        with pytest.raises(ValueError, match="untrusted"):
            upstream.text(url)
    output = capsys.readouterr()
    assert output.out == output.err == "" and caplog.text == ""


@pytest.mark.parametrize("target,allowed", [
    ("https://api.github.com/repos/qt/qtbase/git/trees/pinned", True),
    ("https://raw.githubusercontent.com/qt/qtbase/v1/LICENSE", False),
    ("https://www.sqlite.org/copyright.html", False),
    ("https://api.github.com.evil.example/LICENSE", False),
    ("http://api.github.com/LICENSE", False),
])
def test_authenticated_redirect_is_checked_before_second_request(
    monkeypatch, capsys, caplog, attribution_network_is_mocked, target, allowed,
):
    import io
    from email.message import Message
    from urllib.request import BaseHandler
    from urllib.response import addinfourl

    collector = load_module("distribution_api_redirect", "packaging/collect_licenses.py")
    monkeypatch.setenv("GH_TOKEN", "redirect-secret")
    url = "https://api.github.com/repos/qt/qtbase/git/trees/v1"
    sent = []

    class Transport(BaseHandler):
        handler_order = 100

        def https_open(self, request):
            sent.append((request.full_url, request.get_header("Authorization")))
            headers = Message()
            code = 302 if len(sent) == 1 else 200
            if code == 302:
                headers["Location"] = target
            response = addinfourl(io.BytesIO(b"Exact pinned notice\n"), headers,
                                 request.full_url, code)
            response.msg = "Found" if code == 302 else "OK"
            return response

    monkeypatch.setattr(collector, "build_opener", lambda handler: (
        attribution_network_is_mocked(handler, Transport())))
    upstream = collector.UpstreamNotices()
    if allowed:
        assert upstream.text(url) == "Exact pinned notice\n"
        assert sent == [(url, "Bearer redirect-secret"), (target, "Bearer redirect-secret")]
    else:
        with pytest.raises(ValueError, match="untrusted authenticated") as error:
            upstream.text(url)
        assert sent == [(url, "Bearer redirect-secret")]
        assert not upstream.cache and upstream.bytes == 0
        assert "redirect-secret" not in str(error.value)
    output = capsys.readouterr()
    assert output.out == output.err == "" and caplog.text == ""


@pytest.mark.parametrize("host,limit", [
    ("api.github.com", 8 * 1024**2),
    ("raw.githubusercontent.com", 2 * 1024**2),
])
@pytest.mark.parametrize("invalid", ["oversize", "empty", "html", "redirect"])
def test_authenticated_notices_keep_response_validation(monkeypatch, host, limit, invalid):
    import io
    from types import SimpleNamespace

    collector = load_module("distribution_api_validation", "packaging/collect_licenses.py")
    monkeypatch.setenv("GH_TOKEN", "validation-secret")
    url = f"https://{host}/project/v1/LICENSE"
    raw = {"oversize": b"x" * (limit + 1), "empty": b" \n",
           "html": b" <!DOCTYPE html>", "redirect": b"License"}[invalid]

    class Response(io.BytesIO):
        def geturl(self):
            return "https://evil.example/LICENSE" if invalid == "redirect" else url

        def read(self, size):
            assert size == limit + 1
            return super().read(size)

    download = lambda *args, **kwargs: Response(raw)
    monkeypatch.setattr(collector, "urlopen", download)
    monkeypatch.setattr(collector, "build_opener", lambda handler: SimpleNamespace(open=download))
    upstream = collector.UpstreamNotices()
    with pytest.raises(ValueError):
        upstream.text(url)
    assert not upstream.cache and upstream.bytes == 0


@pytest.mark.parametrize("budget", ["bytes", "count", "time"])
def test_authenticated_notices_keep_download_budgets(monkeypatch, budget):
    collector = load_module("distribution_api_budget", "packaging/collect_licenses.py")
    monkeypatch.setenv("GH_TOKEN", "budget-secret")
    upstream = collector.UpstreamNotices()
    if budget == "bytes":
        upstream.bytes = 32 * 1024**2
    elif budget == "count":
        upstream.cache = {str(index): "notice" for index in range(512)}
    else:
        upstream.started = collector.time.monotonic() - 601
    monkeypatch.setattr(collector, "build_opener", lambda *args: (
        pytest.fail("exhausted budget must prevent network access")))
    with pytest.raises(ValueError, match="budget"):
        upstream.text("https://api.github.com/repos/qt/qtbase/git/trees/v1")


def test_windows_cpython_dependency_notices_are_not_os_exceptions(tmp_path, monkeypatch):
    collector = load_module("distribution_windows_native", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector.sys, "base_prefix", str(tmp_path))
    monkeypatch.setattr(collector, "_windows_system_directory", lambda: tmp_path / "System32")
    monkeypatch.setattr(collector.platform, "python_version", lambda: "3.12.16")
    requested = []
    def text(self, url):
        requested.append(url)
        return "<libffiDir>libffi-3.4.4</libffiDir>" if url.endswith("python.props") else "Exact license"
    monkeypatch.setattr(collector.UpstreamNotices, "text", text)
    name, version, text, _, exceptions = collector._native_system_attribution(
        str(tmp_path / "DLLs/libffi-8.dll"), "libffi-8.dll", collector.UpstreamNotices())
    assert (name, version, text) == ("libffi", "3.4.4", "Exact license")
    assert any("/v3.12.16/" in url for url in requested)
    name, _, _, _, exceptions = collector._native_system_attribution(
        str(tmp_path / "vcruntime140.dll"), "vcruntime140.dll", collector.UpstreamNotices())
    assert name == "microsoft-cpython-runtime"
    assert "not a Windows OS-component exception" in exceptions[0]
    with pytest.raises(ValueError, match="not part"):
        collector._native_system_attribution(
            str(tmp_path.parent / "vcruntime140.dll"), "vcruntime140.dll",
            collector.UpstreamNotices())


def test_native_version_query_uses_selected_binary(tmp_path, monkeypatch):
    collector = load_module("distribution_query_native", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.sys, "platform", "win32")
    loaded = []
    # Function attributes model a ctypes symbol.
    library = type("Library", (), {})()
    library.lzma_version_string = lambda: b"5.8.1"
    monkeypatch.setattr(collector.ctypes, "CDLL", lambda path: loaded.append(path) or library)
    requested = []
    monkeypatch.setattr(collector.UpstreamNotices, "text",
                        lambda self, url: requested.append(url) or "License text")
    path = tmp_path / "liblzma.dll"
    name, version, text, _, _ = collector._native_system_attribution(
        str(path), path.name, collector.UpstreamNotices())
    assert loaded == [str(path)]
    assert (name, version) == ("xz", "5.8.1")
    assert text == "License text\nLicense text"
    assert requested[-1].endswith("/v5.8.1/COPYING.0BSD")


def test_windows_embedded_bzip_notice_is_required(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collector = load_module("distribution_windows_embedded", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector, "_native_system_attribution",
                        lambda *args: ("test-runtime", "1", "Native notice", [], []))
    requested = []
    def text(self, url):
        requested.append(url)
        return "bzip2-1.0.8" if url.endswith("python.props") else "Exact upstream notice"
    monkeypatch.setattr(collector.UpstreamNotices, "text", text)
    collector.collect_analysis_licenses(SimpleNamespace(
        pure=[], binaries=[("_bz2.pyd", str(tmp_path / "_bz2.pyd"), "BINARY")],
        datas=[], scripts=[]), tmp_path / "attribution")
    inventory = json.loads((tmp_path / "attribution/BUNDLED_COMPONENTS.json").read_text())
    bzip = next(item for item in inventory["components"]
                if item["name"] == "python-embedded-bzip2")
    assert bzip["version"] == "1.0.8"
    assert bzip["files"] == ["_bz2.pyd"]
    assert bzip["license_files"] == ["python-embedded-bzip2/LICENSE"]
    assert any("/cpython-source-deps/bzip2-1.0.8/LICENSE" in url for url in requested)


@pytest.mark.parametrize("missing", [None, "header", "license"])
def test_windows_pyexpat_is_python_with_pinned_embedded_notice(tmp_path, monkeypatch, missing):
    from types import SimpleNamespace
    collector = load_module("distribution_windows_pyexpat", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector.sys, "base_prefix", str(tmp_path / "python"))
    original_get_path = collector.sysconfig.get_path
    monkeypatch.setattr(collector.sysconfig, "get_path", lambda key: (
        str(tmp_path / "python/Lib") if key == "stdlib" else original_get_path(key)))
    monkeypatch.setattr(collector.platform, "python_version", lambda: "3.12.10")
    monkeypatch.setattr(collector.ctypes, "CDLL",
                        lambda *args: pytest.fail("CPython pyexpat has no exported Expat symbol"))
    requested = []

    def text(self, url):
        requested.append(url)
        if url.endswith("Modules/expat/expat.h"):
            return "" if missing == "header" else (
                "#define XML_MAJOR_VERSION 2\n#define XML_MINOR_VERSION 7\n"
                "#define XML_MICRO_VERSION 1\n")
        if url.endswith("Modules/expat/COPYING"):
            if missing == "license":
                raise OSError("missing embedded notice")
            return "Copyright Expat maintainers\nPermission is hereby granted\n"
        return "Exact CPython license and incorporated software notice\n"

    monkeypatch.setattr(collector.UpstreamNotices, "text", text)
    source = tmp_path / "python/DLLs/pyexpat.pyd"
    assert collector._cpython_extension(source)
    assert not collector._cpython_extension(tmp_path / "vendor/pyexpat.pyd")
    assert not collector._cpython_extension(tmp_path / "python/Lib/site-packages/pyexpat.pyd")
    analysis = SimpleNamespace(pure=[], binaries=[("pyexpat.pyd", str(source), "EXTENSION")],
                               datas=[], scripts=[])
    output = tmp_path / "attribution"
    if missing:
        with pytest.raises(ValueError, match="Windows embedded dependency notices unavailable"):
            collector.collect_analysis_licenses(analysis, output)
        assert json.loads((output / "BUNDLED_COMPONENTS.json").read_text())["required_missing"]
        return
    collector.collect_analysis_licenses(analysis, output)
    inventory = json.loads((output / "BUNDLED_COMPONENTS.json").read_text())
    assert inventory["native_libraries"] == [{"file": "pyexpat.pyd", "components": ["python"]}]
    expat = next(item for item in inventory["components"] if item["name"] == "python-embedded-expat")
    assert expat["version"] == "2.7.1"
    assert expat["files"] == ["pyexpat.pyd"]
    assert expat["license_files"] == ["python-embedded-expat/COPYING"]
    assert expat["sources"] == [
        "https://raw.githubusercontent.com/python/cpython/v3.12.10/Modules/expat/expat.h",
        "https://raw.githubusercontent.com/python/cpython/v3.12.10/Modules/expat/COPYING",
    ]
    assert not any(url.endswith("python.props") for url in requested)
    assert not inventory["required_missing"]


def test_missing_native_version_symbol_remains_an_attribution_failure(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collector = load_module("distribution_missing_native_symbol", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector.ctypes, "CDLL", lambda *args: object())
    with pytest.raises(ValueError, match="libexpat.dll: native attribution unresolved"):
        collector.collect_analysis_licenses(SimpleNamespace(
            pure=[], binaries=[("libexpat.dll", str(tmp_path / "libexpat.dll"), "BINARY")],
            datas=[], scripts=[]), tmp_path / "attribution")
    inventory = json.loads((tmp_path / "attribution/BUNDLED_COMPONENTS.json").read_text())
    assert inventory["native_libraries"][0]["components"] == []
    assert inventory["required_missing"] and not inventory["review_gaps"]


@pytest.mark.parametrize("module,repository", [
    ("EglFsKmsGbmSupport", "qtbase"),
    ("WlShellIntegration", "qtwayland"),
])
def test_qt_platform_helpers_have_exact_repository_notice_coverage(monkeypatch, module, repository):
    collector = load_module("distribution_qt_gbm", "packaging/collect_licenses.py")
    files = [f"PySide6/Qt/lib/libQt6{module}.so.6"]
    assert collector._qt_repositories(files) == sorted({"qtbase", repository})
    requested = []
    def text(self, url):
        requested.append(url)
        if "api.github.com" in url:
            return json.dumps({"tree": [
                {"path": "src/3rdparty/test/qt_attribution.json", "type": "blob"},
                {"path": "src/3rdparty/test/LICENSE", "type": "blob"},
            ]})
        return '{"Id": "test", "LicenseFile": "LICENSE"}' if url.endswith(".json") else "License"
    monkeypatch.setattr(collector.UpstreamNotices, "text", text)
    notices = collector._qt_notices("6.10.1", files, collector.UpstreamNotices(),
                                   lambda folder, name, *_: f"{folder}/{name}")
    assert notices and all(item["files"] == files for item in notices)
    assert all("/v6.10.1" in url for url in requested)
    assert any(f"/qt/{repository}/" in url for url in requested)
    with pytest.raises(ValueError, match="unmapped"):
        collector._qt_repositories(["libQt6EglFsKmsUnknownSupport.so.6"])


@pytest.mark.parametrize("module,repository", [
    ("WlShellIntegration", "qtwayland"),
    ("WaylandEglClientHwIntegration", "qtwayland"),
    ("WaylandEglCompositorHwIntegration", "qtwayland"),
    ("WaylandClientFeatures", "qtwayland"),
    ("WaylandCompositorWLShell", "qtwayland"),
    ("QmlMeta", "qtdeclarative"),
    ("QuickControls2MaterialStyleImpl", "qtdeclarative"),
    ("QuickDialogs2QuickImpl", "qtdeclarative"),
    ("3DRender", "qt3d"),
    ("Positioning", "qtpositioning"),
    ("StateMachine", "qtscxml"),
    ("Pdf", "qtwebengine"),
])
def test_qt_repository_families_cover_all_library_formats(module, repository):
    collector = load_module("distribution_qt_families", "packaging/collect_licenses.py")
    for filename in (
        f"PySide6/Qt/lib/libQt6{module}.so.6",
        f"PySide6\\Qt6{module}.dll",
        f"{'Qt' + module}.framework/Versions/A/Qt{module}",
        f"libQt6{module}Private.so.6",
    ):
        assert collector._qt_repositories([filename]) == sorted({"qtbase", repository})
    with pytest.raises(ValueError, match="unmapped"):
        collector._qt_repositories(["libQt6QuickControls2UnknownStyle.so.6"])


@pytest.mark.parametrize("basename", [
    "ucrtbase.dll",
    *[f"api-ms-win-crt-{name}-l1-1-0.dll" for name in (
        "runtime", "environment", "convert", "stdio", "string", "filesystem", "heap",
        "time", "math", "process", "locale", "conio", "utility", "private")],
    *[f"api-ms-win-core-{name}.dll" for name in (
        "synch-l1-2-0", "kernel32-legacy-l1-1-1", "file-l1-1-0", "memory-l1-1-0",
        "sysinfo-l1-2-0", "timezone-l1-1-0", "errorhandling-l1-1-0", "namedpipe-l1-1-0",
        "sysinfo-l1-1-0", "processthreads-l1-1-0", "file-l2-1-0", "util-l1-1-0",
        "datetime-l1-1-0", "string-l1-1-0", "console-l1-1-0", "handle-l1-1-0",
        "libraryloader-l1-1-0", "localization-l1-2-0", "rtlsupport-l1-1-0",
        "processthreads-l1-1-1", "fibers-l1-1-1", "profile-l1-1-0", "interlocked-l1-1-0",
        "fibers-l1-1-0", "synch-l1-1-0", "heap-l1-1-0", "processenvironment-l1-1-0",
        "debug-l1-1-0", "file-l1-2-0")],
])
def test_windows_ucrt_requires_proven_runtime_directory(tmp_path, monkeypatch, basename):
    collector = load_module("distribution_ucrt_provenance", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector.sys, "base_prefix", str(tmp_path / "python"))
    system = tmp_path / "Windows/System32"
    monkeypatch.setattr(collector, "_windows_system_directory", lambda: system)
    monkeypatch.setattr(collector.platform, "python_version", lambda: "3.12.10")
    monkeypatch.setattr(collector.platform, "win32_ver", lambda: ("2025Server", "10.0.26100", "", ""))
    requested = []
    monkeypatch.setattr(collector.UpstreamNotices, "text",
                        lambda self, url: requested.append(url) or "Exact Microsoft conditions")
    name, version, text, sources, exceptions = collector._native_system_attribution(
        str(tmp_path / "python" / basename), basename, collector.UpstreamNotices())
    assert (name, version, text) == (
        "microsoft-cpython-runtime", "3.12.10", "Exact Microsoft conditions")
    assert requested == ["https://raw.githubusercontent.com/python/cpython/v3.12.10/PC/crtlicense.txt"]
    assert sources[1].endswith("/v3.12.10/Tools/msi/ucrt/ucrt.wixproj")
    assert "not a Windows OS-component exception" in exceptions[0]
    name, version, text, sources, exceptions = collector._native_system_attribution(
        str(tmp_path / "python/DLLs" / basename), basename, collector.UpstreamNotices())
    assert (name, version, text) == (
        "microsoft-cpython-runtime", "3.12.10", "Exact Microsoft conditions")
    name, version, text, sources, exceptions = collector._native_system_attribution(
        str(system / basename), basename, collector.UpstreamNotices())
    assert (name, version, text) == ("microsoft-windows-runtime", "10.0.26100", "")
    assert "GetSystemDirectoryW" in exceptions[0]
    assert not any("cpython" in url for url in sources)
    assert len(requested) == 2  # No CPython license downloaded for the system copy.
    for parent in ("vendor", "python/Lib/site-packages/vendor", "python/DLLs/vendor",
                   "Windows/System32/vendor", "fake/Windows/System32"):
        with pytest.raises(ValueError, match="not part"):
            collector._native_system_attribution(
                str(tmp_path / parent / basename), basename, collector.UpstreamNotices())
    for unknown in ("api-ms-win-unknown.dll", "api-ms-win-crt-mystery-l1-1-0.dll",
                    "api-ms-win-core-mystery-l1-1-0.dll"):
        with pytest.raises(ValueError, match="no attributable"):
            collector._native_system_attribution(
                str(tmp_path / "python" / unknown), unknown, collector.UpstreamNotices())


@pytest.mark.parametrize("source,expected", [
    (r"C:\hostedtoolcache\windows\Python\3.12.10\x64\ucrtbase.dll", "cpython-root"),
    (r"c:\HOSTEDTOOLCACHE\windows\Python\3.12.10\x64\DLLS\ucrtbase.dll", "cpython-dlls"),
    (r"C:\Windows\SYSTEM32\api-ms-win-core-heap-l1-1-0.dll", "windows-system"),
    (r"C:\Windows\System32\vendor\ucrtbase.dll", "untrusted"),
    (r"D:\vendor\Windows\System32\ucrtbase.dll", "untrusted"),
    (r"C:\hostedtoolcache\windows\Python\3.12.10\x64\Lib\site-packages\ucrtbase.dll",
     "cpython-other"),
])
def test_windows_runtime_classifies_actual_setup_python_and_system_paths(monkeypatch, source, expected):
    from pathlib import PureWindowsPath
    collector = load_module("distribution_windows_real_paths", "packaging/collect_licenses.py")

    class ResolvedWindowsPath(PureWindowsPath):
        def resolve(self):
            return self

    monkeypatch.setattr(collector, "Path", ResolvedWindowsPath)
    monkeypatch.setattr(collector.sys, "base_prefix",
                        r"C:\hostedtoolcache\windows\Python\3.12.10\x64")
    monkeypatch.setattr(collector, "_windows_system_directory",
                        lambda: ResolvedWindowsPath(r"C:\Windows\System32"))
    assert collector._windows_runtime_origin(ResolvedWindowsPath(source)) == expected


def test_windows_sdk_roots_use_both_registry_views_not_path(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collector = load_module("distribution_sdk_registry", "packaging/collect_licenses.py")
    root = tmp_path / "registered-sdk"
    calls = []

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    def open_key(hive, name, reserved, access):
        calls.append((hive, name, access))
        if "Installed Roots" not in name:
            raise FileNotFoundError()
        return Key()

    registry = SimpleNamespace(
        HKEY_LOCAL_MACHINE=1, KEY_READ=2, KEY_WOW64_32KEY=4, KEY_WOW64_64KEY=8,
        REG_SZ=1, OpenKey=open_key,
        QueryValueEx=lambda key, value: (str(root), 1))
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setenv("WindowsSdkDir", str(tmp_path / "fake"))
    assert collector._windows_sdk_roots() == [root.resolve()]
    assert len(calls) == 4 and {call[2] for call in calls} == {6, 10}


@pytest.mark.parametrize("layout,version", [
    ("Redist/ucrt/DLLs/x64", "unversioned"),
    ("Redist/10.0.26100.0/ucrt/DLLs/x64", "10.0.26100.0"),
    ("redist/10.0.22621.0/UCRT/dlls/arm64", "10.0.22621.0"),
])
def test_windows_sdk_ucrt_exact_source_and_license(tmp_path, monkeypatch, layout, version):
    collector = load_module("distribution_sdk_redist", "packaging/collect_licenses.py")
    root = tmp_path / "Windows Kits/10"
    source = root / layout / "ucrtbase.dll"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"selected PE")
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector, "_windows_sdk_roots", lambda: [root.resolve()])
    monkeypatch.setattr(collector, "_windows_file_version", lambda path: "10.0.26100.4946")
    requested = []
    terms = "Microsoft Windows SDK\nDistributable Code\nREDIST.TXT\nFull terms"
    monkeypatch.setattr(collector.UpstreamNotices, "text",
                        lambda self, url: requested.append(url) or terms)
    assert collector._windows_sdk_redist(source.resolve())[1] == version
    name, dll_version, text, sources, notes = collector._native_system_attribution(
        str(source), source.name, collector.UpstreamNotices())
    assert (name, dll_version, text) == (
        "microsoft-windows-sdk-ucrt", "10.0.26100.4946", terms)
    assert requested == [collector._WINDOWS_SDK_LICENSE_URL]
    assert sources[-1] == collector._WINDOWS_SDK_LICENSE_URL
    assert f"SDK directory version: {version}" in notes[0]
    assert "not a Windows OS-component exception" in notes[0]
    assert not any("cpython" in url for url in sources)
    installed = root / "License Agreement/License.txt"
    installed.parent.mkdir()
    installed.write_text(terms + "\nSelected installed terms", encoding="utf-8")
    requested.clear()
    result = collector._native_system_attribution(
        str(source), source.name, collector.UpstreamNotices())
    # The notice deliberately preserves installed CRLF bytes; read_text()
    # performs universal-newline conversion on Windows.
    assert result[2] == installed.read_bytes().decode("utf-8") and not requested
    installed.write_text(terms, encoding="utf-16")
    assert collector._native_system_attribution(
        str(source), source.name, collector.UpstreamNotices())[2] == installed.read_bytes().decode("utf-16")
    installed.write_text("unrelated license", encoding="utf-8")
    with pytest.raises(ValueError, match="license unavailable or invalid"):
        collector._native_system_attribution(
            str(source), source.name, collector.UpstreamNotices())


@pytest.mark.parametrize("layout", [
    "bin/10.0.26100.0/x64", "Redist/10.0.26100.0/ucrt/DLLs/x64/vendor",
    "Redist/bogus/ucrt/DLLs/x64", "Redist/ucrt/DLLs/unknown",
    "vendor/Redist/ucrt/DLLs/x64",
])
def test_windows_sdk_rejects_non_redist_descendants(tmp_path, monkeypatch, layout):
    collector = load_module("distribution_sdk_reject", "packaging/collect_licenses.py")
    root = tmp_path / "sdk"
    monkeypatch.setattr(collector, "_windows_sdk_roots", lambda: [root])
    assert collector._windows_sdk_redist(root / layout / "ucrtbase.dll") is None
    assert collector._windows_sdk_redist(
        tmp_path / "fake/sdk/Redist/ucrt/DLLs/x64/ucrtbase.dll") is None


def test_windows_sdk_symlink_escape_is_rejected(tmp_path, monkeypatch):
    collector = load_module("distribution_sdk_escape", "packaging/collect_licenses.py")
    root = tmp_path / "sdk"
    target = tmp_path / "private/ucrtbase.dll"
    target.parent.mkdir()
    target.write_bytes(b"foreign")
    source = root / "Redist/ucrt/DLLs/x64/ucrtbase.dll"
    source.parent.mkdir(parents=True)
    source.symlink_to(target)
    monkeypatch.setattr(collector, "_windows_sdk_roots", lambda: [root])
    assert collector._windows_sdk_redist(source.resolve()) is None


@pytest.mark.parametrize("failure", ["none", "size", "read", "query", "signature"])
def test_windows_sdk_version_reads_selected_pe_resource(tmp_path, monkeypatch, failure):
    import ctypes
    from ctypes import wintypes
    from types import SimpleNamespace
    collector = load_module("distribution_sdk_pe_version", "packaging/collect_licenses.py")
    selected = tmp_path / "sdk/ucrtbase.dll"
    fields = (wintypes.DWORD * 13)()
    fields[0] = 0 if failure == "signature" else 0xFEEF04BD
    fields[2], fields[3] = (10 << 16), (26100 << 16) | 4946
    calls = []

    def size(path, ignored):
        calls.append(path)
        return 0 if failure == "size" else ctypes.sizeof(fields)

    def read(path, ignored, length, buffer):
        calls.append(path)
        return failure != "read"

    def query(buffer, subblock, pointer, length):
        assert subblock == "\\"
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(fields)
        ctypes.cast(length, ctypes.POINTER(wintypes.UINT))[0] = ctypes.sizeof(fields)
        return failure != "query"

    monkeypatch.setattr(collector.ctypes, "WinDLL", lambda name, **kwargs: SimpleNamespace(
        GetFileVersionInfoSizeW=size, GetFileVersionInfoW=read, VerQueryValueW=query),
        raising=False)
    if failure == "none":
        assert collector._windows_file_version(selected) == "10.0.26100.4946"
    else:
        with pytest.raises(ValueError, match="version"):
            collector._windows_file_version(selected)
    assert calls and set(calls) == {str(selected)}


def test_windows_sdk_inventory_all_actual_crt_names_and_fail_closed(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collector = load_module("distribution_sdk_inventory", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector.sys, "builtin_module_names", ())
    root = tmp_path / "SDK"
    monkeypatch.setattr(collector, "_windows_sdk_roots", lambda: [root])
    monkeypatch.setattr(collector, "_windows_file_version", lambda path: "10.0.26100.4946")
    parent = root / "Redist/10.0.26100.0/ucrt/DLLs/x64"
    terms = "Microsoft Windows SDK\nDistributable Code\nREDIST.TXT\nFull exact terms"
    monkeypatch.setattr(collector.UpstreamNotices, "text",
                        lambda self, url: terms if url == collector._WINDOWS_SDK_LICENSE_URL
                        else "Exact interpreter notice")
    analysis = SimpleNamespace(pure=[], datas=[], scripts=[], binaries=[
        (name, str(parent / name), "BINARY")
        for name in sorted(collector._CPYTHON_UCRT_DLLS)])
    collector.collect_analysis_licenses(analysis, tmp_path / "output")
    raw = (tmp_path / "output/BUNDLED_COMPONENTS.json").read_text()
    inventory = json.loads(raw)
    assert all(item["components"] == ["native-microsoft-windows-sdk-ucrt"]
               for item in inventory["native_libraries"])
    component = next(item for item in inventory["components"]
                     if item["name"] == "native-microsoft-windows-sdk-ucrt")
    assert component["version"] == "10.0.26100.4946"
    assert component["license_files"] == ["native-microsoft-windows-sdk-ucrt/COPYRIGHT.txt"]
    assert (tmp_path / "output" / component["license_files"][0]).read_text() == terms
    license_entry = next(item for item in inventory["license_files"]
                         if item["file"] == component["license_files"][0])
    assert license_entry["source_url"] == collector._WINDOWS_SDK_LICENSE_URL
    assert license_entry["provenance"] == "versioned upstream"
    assert not inventory["required_missing"] and str(tmp_path) not in raw
    monkeypatch.setattr(collector.UpstreamNotices, "text", lambda self, url: (
        (_ for _ in ()).throw(ValueError("unavailable")) if url == collector._WINDOWS_SDK_LICENSE_URL
        else "Exact interpreter notice"))
    with pytest.raises(ValueError, match="windows-sdk-ucrt-redist/10.0.26100.0/x64"):
        collector.collect_analysis_licenses(analysis, tmp_path / "failed")
    raw = (tmp_path / "failed/BUNDLED_COMPONENTS.json").read_text()
    assert str(tmp_path) not in raw
    assert "<registered-Windows-SDK>/Redist/10.0.26100.0/ucrt/DLLs/x64/" in raw
    assert not json.loads(raw)["native_libraries"][0]["components"]


def test_windows_source_diagnostics_positive_public_prefix_only(monkeypatch):
    from pathlib import PureWindowsPath
    collector = load_module("distribution_public_sdk_diagnostic", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector, "_windows_sdk_roots", lambda: [])
    public = PureWindowsPath(r"C:\Program Files (x86)\Windows Kits\10\Redist\ucrt\DLLs\x64\ucrtbase.dll")
    assert str(public) in collector._windows_source_diagnostic(public)
    for private in (r"C:\Users\private\Windows Kits\10\ucrtbase.dll",
                    r"D:\vendor\Windows Kits\10\ucrtbase.dll",
                    r"C:\Program Files (x86)\Windows Kits\100\ucrtbase.dll"):
        assert collector._windows_source_diagnostic(PureWindowsPath(private)) == ""


def test_windows_system_inventory_has_os_notice_and_safe_failure_diagnostic(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collector = load_module("distribution_windows_system_inventory", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector.sys, "base_prefix", str(tmp_path / "python"))
    monkeypatch.setattr(collector.sys, "builtin_module_names", ())
    monkeypatch.setattr(collector.platform, "win32_ver", lambda: ("2025Server", "10.0.26100", "", ""))
    system = tmp_path / "Windows/System32"
    monkeypatch.setattr(collector, "_windows_system_directory", lambda: system)
    requested = []
    monkeypatch.setattr(collector.UpstreamNotices, "text",
                        lambda self, url: requested.append(url) or "Exact Python notice")
    binaries = [(name, str(system / name), "BINARY")
                for name in sorted(collector._CPYTHON_UCRT_DLLS)]
    collector.collect_analysis_licenses(SimpleNamespace(
        pure=[], binaries=binaries, datas=[], scripts=[]), tmp_path / "output")
    raw = (tmp_path / "output/BUNDLED_COMPONENTS.json").read_text()
    inventory = json.loads(raw)
    assert all(item["components"] == ["native-microsoft-windows-runtime"]
               for item in inventory["native_libraries"])
    component = next(item for item in inventory["components"]
                     if item["name"] == "native-microsoft-windows-runtime")
    assert component["version"] == "10.0.26100"
    notice = "native-microsoft-windows-runtime/OS-COMPONENT-EXCEPTION.txt"
    assert component["license_files"] == [notice]
    assert "Windows operating-system terms" in (tmp_path / "output" / notice).read_text()
    assert not inventory["required_missing"] and str(tmp_path) not in raw
    assert not any(url.endswith("crtlicense.txt") for url in requested)
    for name in ("api-ms-win-crt-mystery-l1-1-0.dll", "ucrtbase.dll"):
        source = system / name if "mystery" in name else tmp_path / "python/Lib/site-packages" / name
        with pytest.raises(ValueError, match="native attribution unresolved"):
            collector.collect_analysis_licenses(SimpleNamespace(
                pure=[], binaries=[(name, str(source), "BINARY")], datas=[], scripts=[]),
                tmp_path / "failed")
        raw = (tmp_path / "failed/BUNDLED_COMPONENTS.json").read_text()
        assert "normalized source class:" in raw and str(tmp_path) not in raw
        assert not json.loads(raw)["native_libraries"][0]["components"]


def test_windows_runtime_rejects_symlink_escape_and_unavailable_system_directory(tmp_path, monkeypatch):
    collector = load_module("distribution_windows_runtime_escape", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.sys, "platform", "win32")
    base = tmp_path / "python"
    base.mkdir()
    monkeypatch.setattr(collector.sys, "base_prefix", str(base))
    monkeypatch.setattr(collector, "_windows_system_directory", lambda: tmp_path / "System32")
    target = tmp_path / "vendor/ucrtbase.dll"
    target.parent.mkdir()
    target.write_bytes(b"foreign runtime")
    (base / "ucrtbase.dll").symlink_to(target)
    with pytest.raises(ValueError, match="not part"):
        collector._native_system_attribution(
            str(base / "ucrtbase.dll"), "ucrtbase.dll", collector.UpstreamNotices())
    monkeypatch.setattr(collector, "_windows_system_directory",
                        lambda: (_ for _ in ()).throw(ValueError("unavailable")))
    with pytest.raises(ValueError, match="unavailable"):
        collector._native_system_attribution(
            str(target), "ucrtbase.dll", collector.UpstreamNotices())


@pytest.mark.parametrize("result", ["success", "zero", "overflow"])
def test_windows_system_directory_comes_from_process_architecture_api(tmp_path, monkeypatch, result):
    from types import SimpleNamespace
    collector = load_module("distribution_system_directory_api", "packaging/collect_licenses.py")
    system = str(tmp_path / "actual-system")
    loaded = []

    def directory(buffer, size):
        if result == "zero":
            return 0
        if result == "overflow":
            return size
        buffer.value = system
        return len(system)

    monkeypatch.setattr(collector.ctypes, "WinDLL", lambda name, **kwargs: (
        loaded.append((name, kwargs)) or SimpleNamespace(GetSystemDirectoryW=directory)),
        raising=False)
    monkeypatch.setenv("WINDIR", str(tmp_path / "fake-Windows"))
    monkeypatch.setenv("PATH", str(tmp_path / "fake-PATH"))
    if result == "success":
        assert collector._windows_system_directory() == Path(system).resolve()
    else:
        with pytest.raises(ValueError, match="unavailable"):
            collector._windows_system_directory()
    assert loaded == [("kernel32", {"use_last_error": True})]


@pytest.mark.parametrize("version", ["3.0.16", "1.1.1w"])
def test_openssl_selected_version_can_differ_from_interpreter(tmp_path, monkeypatch, version):
    from types import SimpleNamespace
    import ssl
    collector = load_module("distribution_selected_openssl", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "builtin_module_names", ())
    monkeypatch.setattr(ssl, "OPENSSL_VERSION", "OpenSSL 3.6.0 1 Oct 2025")
    loaded, requested = [], []
    library = SimpleNamespace(OpenSSL_version=lambda _: f"OpenSSL {version} release date".encode())
    monkeypatch.setattr(collector.ctypes, "CDLL", lambda source: loaded.append(source) or library)
    def text(self, url):
        requested.append(url)
        return "Exact selected OpenSSL license" if "/openssl/openssl/" in url else "CPython notice"
    monkeypatch.setattr(collector.UpstreamNotices, "text", text)
    source = str(tmp_path / "vendor/libcrypto-3-x64.dll")
    collector.collect_analysis_licenses(SimpleNamespace(
        pure=[], binaries=[("libcrypto-3-x64.dll", source, "BINARY")],
        datas=[], scripts=[]), tmp_path / "output")
    inventory = json.loads((tmp_path / "output/BUNDLED_COMPONENTS.json").read_text())
    component = next(item for item in inventory["components"] if item["name"] == "openssl")
    tag = f"openssl-{version}" if version.startswith("3.") else "OpenSSL_1_1_1w"
    assert loaded == [source]
    assert component["version"] == version
    assert component["files"] == ["libcrypto-3-x64.dll"]
    assert component["license"] == ("Apache-2.0" if version.startswith("3.") else "legacy OpenSSL")
    assert any(f"/{tag}/LICENSE" in url for url in requested)
    assert not any("/openssl-3.6.0/" in url for url in requested)
    assert inventory["native_libraries"][0]["components"] == ["openssl"]
    assert not inventory["required_missing"]


@pytest.mark.parametrize("failure", ["symbol", "invalid", "notice"])
def test_openssl_unknown_version_or_missing_exact_notice_fails_closed(tmp_path, monkeypatch, failure):
    from types import SimpleNamespace
    collector = load_module("distribution_openssl_fail_closed", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "builtin_module_names", ())
    library = (object() if failure == "symbol" else SimpleNamespace(
        OpenSSL_version=lambda _: b"LibreSSL 3.0.16" if failure == "invalid" else b"OpenSSL 3.0.16"))
    monkeypatch.setattr(collector.ctypes, "CDLL", lambda _: library)
    def text(self, url):
        if failure == "notice" and "/openssl/openssl/" in url:
            raise OSError("exact notice unavailable")
        return "CPython notice"
    monkeypatch.setattr(collector.UpstreamNotices, "text", text)
    with pytest.raises(ValueError, match="required installer attribution missing"):
        collector.collect_analysis_licenses(SimpleNamespace(
            pure=[], binaries=[("libcrypto-3-x64.dll", str(tmp_path / "libcrypto-3-x64.dll"), "BINARY")],
            datas=[], scripts=[]), tmp_path / "output")
    inventory = json.loads((tmp_path / "output/BUNDLED_COMPONENTS.json").read_text())
    assert inventory["required_missing"] and not inventory["review_gaps"]


@pytest.mark.parametrize("resolved", [True, False])
def test_openssl_ssl_dependency_and_multiple_versions_are_exact(tmp_path, monkeypatch, resolved):
    from types import SimpleNamespace
    collector = load_module("distribution_multiple_openssl", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "builtin_module_names", ())
    crypto = str(tmp_path / "python/libcrypto-3-x64.dll")
    other = str(tmp_path / "vendor/libcrypto-3-x64.dll")
    ssl_source = str(tmp_path / "python/libssl-3-x64.dll")
    def library(source):
        if source == ssl_source:
            return object()  # Windows SSL DLL does not export OpenSSL_version.
        version = "3.0.16" if source == crypto else "3.6.0"
        return SimpleNamespace(OpenSSL_version=lambda _: f"OpenSSL {version}".encode())
    monkeypatch.setattr(collector.ctypes, "CDLL", library)
    monkeypatch.setattr(collector.UpstreamNotices, "text", lambda self, url: "Exact release notice")
    # Model the freezer without installing it or inspecting foreign PE files.
    monkeypatch.setitem(sys.modules, "PyInstaller", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "PyInstaller.depend", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "PyInstaller.depend.bindepend", SimpleNamespace(
        get_imports=lambda source: {("libcrypto-3-x64.dll", crypto if resolved else
                                    str(tmp_path / "unselected/libcrypto-3-x64.dll"))}))
    analysis = SimpleNamespace(pure=[], binaries=[
        ("libssl-3-x64.dll", ssl_source, "BINARY"),  # Comes first in Analysis.
        ("libcrypto-3-x64.dll", crypto, "BINARY"),
        ("vendor/libcrypto-3-x64.dll", other, "BINARY")], datas=[], scripts=[])
    if not resolved:
        with pytest.raises(ValueError, match="OpenSSL native version not verified"):
            collector.collect_analysis_licenses(analysis, tmp_path / "output")
        return
    collector.collect_analysis_licenses(analysis, tmp_path / "output")
    inventory = json.loads((tmp_path / "output/BUNDLED_COMPONENTS.json").read_text())
    components = {item["name"]: item for item in inventory["components"]}
    assert components["openssl-3.0.16"]["files"] == ["libcrypto-3-x64.dll", "libssl-3-x64.dll"]
    assert components["openssl-3.6.0"]["files"] == ["vendor/libcrypto-3-x64.dll"]
    for version in ("3.0.16", "3.6.0"):
        assert components[f"openssl-{version}"]["version"] == version
        assert f"OpenSSL-{version}/LICENSE.txt" in components[f"openssl-{version}"]["license_files"]
    assert not inventory["required_missing"]


def test_windows_ucrt_inventory_preserves_exact_notice_and_missing_notice_fails(tmp_path, monkeypatch):
    from types import SimpleNamespace
    collector = load_module("distribution_ucrt_inventory", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector.sys, "base_prefix", str(tmp_path / "python"))
    monkeypatch.setattr(collector.sys, "builtin_module_names", ())
    monkeypatch.setattr(collector.platform, "python_version", lambda: "3.12.10")
    notice = "Microsoft Distributable Code\nComplete exact redistribution conditions\n"
    monkeypatch.setattr(collector.UpstreamNotices, "text",
                        lambda self, url: notice if url.endswith("crtlicense.txt") else "Python notice")
    binaries = [(name, str(tmp_path / "python" / name), "BINARY")
                for name in sorted(collector._CPYTHON_UCRT_DLLS)]
    collector.collect_analysis_licenses(SimpleNamespace(
        pure=[], binaries=binaries, datas=[], scripts=[]), tmp_path / "output")
    inventory = json.loads((tmp_path / "output/BUNDLED_COMPONENTS.json").read_text())
    assert all(item["components"] == ["native-microsoft-cpython-runtime"]
               for item in inventory["native_libraries"])
    assert (tmp_path / "output/native-microsoft-cpython-runtime/COPYRIGHT.txt").read_text() == notice
    assert not inventory["required_missing"]
    def missing(self, url):
        if url.endswith("crtlicense.txt"):
            raise OSError("missing exact Microsoft notice")
        return "Python notice"
    monkeypatch.setattr(collector.UpstreamNotices, "text", missing)
    with pytest.raises(ValueError, match="native attribution unresolved"):
        collector.collect_analysis_licenses(SimpleNamespace(
            pure=[], binaries=binaries[:1], datas=[], scripts=[]), tmp_path / "missing")


@pytest.mark.parametrize("library,owner", [
    ("libpango-1.0.so.0", "libpango-1.0-0:amd64"),
    ("libpangoft2-1.0.so.0", "libpangoft2-1.0-0:amd64"),
    ("libpangocairo-1.0.so.0", "libpangocairo-1.0-0:amd64"),
])
def test_linux_pango_copyright_symlink_and_common_license_alias(tmp_path, monkeypatch, library, owner):
    collector = load_module("distribution_linux_pango", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.sys, "platform", "linux")
    doc = tmp_path / "doc"
    parent = doc / "libpango-parent"
    parent.mkdir(parents=True)
    (doc / owner.split(":")[0]).symlink_to(parent, target_is_directory=True)
    (parent / "copyright").write_text(
        'Copyright Pango authors\nSee /usr/share/common-licenses/Apache-2.0\'\n'
        'and "/usr/share/common-licenses/LGPL-2.1".\n')
    common = tmp_path / "common"
    common.mkdir()
    (common / "Apache-2").write_text("Complete Apache notice")
    (common / "LGPL-2.1").write_text("Complete LGPL notice")
    real_path = Path
    monkeypatch.setattr(collector, "Path", lambda value: (
        doc if str(value) == "/usr/share/doc" else
        common if str(value) == "/usr/share/common-licenses" else real_path(value)))
    queries = []
    def command(args):
        queries.append(args)
        if args[1] == "-S":
            return f"{owner}: {tmp_path / library}"
        assert args[-1] == owner
        return "1.52.1+ds-1build1\tpango1.0\t1.52.1+ds-1"
    monkeypatch.setattr(collector, "_command", command)
    name, version, text, sources, exceptions = collector._native_system_attribution(
        str(tmp_path / library), library, collector.UpstreamNotices())
    assert (name, version) == ("pango1.0", "1.52.1+ds-1build1")
    assert all(needle in text for needle in (
        "Copyright Pango authors", "Complete Apache notice", "Complete LGPL notice"))
    assert "1.52.1%2Bds-1" in sources[1] and not exceptions
    assert queries[0] == ["dpkg-query", "-S", str(tmp_path / library)]
    (common / "Apache-2").unlink()
    with pytest.raises(FileNotFoundError):
        collector._debian_copyright(owner)
    (parent / "copyright").unlink()
    with pytest.raises(FileNotFoundError):
        collector._debian_copyright(owner)


def test_macos_native_inventory_maps_only_exact_relocated_destinations(tmp_path):
    verifier = load_module("distribution_mac_relocation", "packaging/verify_build.py")
    app = tmp_path / "AutoHijdra.app"
    (app / "Contents/MacOS").mkdir(parents=True)
    frameworks = app / "Contents/Frameworks"
    resources = app / "Contents/Resources"
    resources.mkdir()
    destinations = [
        "python3.12/lib-dynload/_asyncio.cpython-312-darwin.so",
        "package.v1/native.so",
        "vendor.v1/QtCore.framework/Versions/A/helper.dylib",
    ]
    for destination in destinations:
        parts = destination.split("/")
        for index, part in enumerate(parts[:-1]):
            if part.endswith(".framework"):
                break
            parts[index] = part.replace(".", "__dot__")
        target = frameworks.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"native")
        link = resources / destination
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
    inventory = {"native_libraries": [{"file": name} for name in destinations]}
    assert verifier.unindexed_native_artifacts(app, inventory) == []
    unexpected = frameworks / "unrelated/native.so"
    unexpected.parent.mkdir()
    unexpected.write_bytes(b"same basename is not attribution")
    assert verifier.unindexed_native_artifacts(app, inventory) == [
        "Contents/Frameworks/unrelated/native.so"]
    # A Resource copy is not the freezer's cross-link and is not exempt.
    link = resources / destinations[0]
    link.unlink()
    link.write_bytes(b"unindexed copy")
    assert f"Contents/Resources/{destinations[0]}" in verifier.unindexed_native_artifacts(app, inventory)
    inventory["native_libraries"].append({"file": "../native.so"})
    with pytest.raises(ValueError, match="unsafe native"):
        verifier.unindexed_native_artifacts(app, inventory)


def test_onedir_native_inventory_retains_exact_subdirectories(tmp_path):
    verifier = load_module("distribution_onedir_native", "packaging/verify_build.py")
    target = tmp_path / "_internal/package/native.dll"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"native")
    inventory = {"native_libraries": [{"file": "package/native.dll"}]}
    assert verifier.unindexed_native_artifacts(tmp_path, inventory) == []
    extra = tmp_path / "other/native.dll"
    extra.parent.mkdir()
    extra.write_bytes(b"unindexed")
    assert verifier.unindexed_native_artifacts(tmp_path, inventory) == ["other/native.dll"]


def test_verifier_rejects_review_gaps_unowned_native_and_wrong_python_version(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import shutil
    collector = load_module("distribution_verifier_fixture", "packaging/collect_licenses.py")
    verifier = load_module("distribution_strict_verifier", "packaging/verify_build.py")
    monkeypatch.setattr(collector.metadata, "distributions", lambda: [])
    monkeypatch.setattr(collector.metadata, "packages_distributions", lambda: {})
    datas = collector.collect_analysis_licenses(
        SimpleNamespace(pure=[], binaries=[], datas=[], scripts=[]), tmp_path / "source")
    bundle = tmp_path / "bundle"
    for destination, path, _ in datas:
        target = bundle / Path(destination).relative_to("licenses")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    inventory_path = bundle / "BUNDLED_COMPONENTS.json"
    inventory = json.loads(inventory_path.read_text())
    inventory["review_gaps"] = ["unclosed native"]
    inventory["native_libraries"] = [{"file": "unknown.dll", "components": []}]
    next(item for item in inventory["components"] if item["name"] == "python")["version"] = "3.12.16"
    inventory["python_version"] = "3.11.15"
    inventory_path.write_text(json.dumps(inventory))
    errors = verifier.verify_attribution(bundle)
    assert "unclosed attribution: unclosed native" in errors
    assert "unknown.dll: native attribution missing" in errors
    assert "python: runtime version mismatch" in errors


# ------------------------------------------------------------ model registry


def test_there_is_exactly_one_model_registry():
    packaged = importlib.resources.files("autohijdra.resources").joinpath("models.json")
    registry = json.loads(packaged.read_text(encoding="utf-8"))
    assert assets.load_model_registry() == registry
    if (ROOT / "src/autohijdra/resources/models.json").is_file():
        # No second copy in the repository that could drift from the packaged one.
        assert not (ROOT / "resources/models.json").exists()
        copies = [path for path in ROOT.glob("**/models.json")
                  if not any(part in {".venv", "build", "dist", "node_modules", ".research-cache"}
                             or part.startswith(".") for part in path.relative_to(ROOT).parts)]
        assert [path.relative_to(ROOT).as_posix() for path in copies] == [
            "src/autohijdra/resources/models.json"]


def test_registry_pins_what_can_be_verified_and_bundles_nothing():
    registry = assets.load_model_registry()
    by_id = {model["id"]: model for model in registry["models"]}
    three_d = by_id[assets.DEFAULT_MODEL_ID]
    assert assets.model_is_pinned(three_d)
    assert len(three_d["sha256"]) == 64 and three_d["size_bytes"] > 300 * 1024**2
    assert set(three_d["companion_sha256"]) == {"plans.json", "dataset.json"}
    # No SHA-256 has ever been verified for the 2D checkpoint; none is invented.
    assert by_id["charite-asah-multiclass-2d"]["sha256"] is None
    assert not assets.model_is_pinned(by_id["charite-asah-multiclass-2d"])
    for model in registry["models"]:
        assert model["redistribution"] is False and "NC" in model["license"]
        assert model["download_url"].startswith("https://zenodo.org/api/records/12579491/files/")
        files = assets.model_files(model)
        assert files[0].relative_path.endswith(f"fold_{model['fold']}/{model['checkpoint_name']}")
        assert files[0].relative_path.startswith(model["results_directory"])
    # Companion files come from a pinned upstream commit, not a moving branch.
    base = three_d["companion_download_base"]
    assert base.startswith("https://raw.githubusercontent.com/claim-berlin/")
    assert any(len(part) == 40 and set(part) <= set("0123456789abcdef") for part in base.split("/"))
    assert registry["policy"]["network_downloads"] == "explicit-command-only"


def test_models_verify_layout_matches_what_the_backend_expects(tmp_path):
    """`models fetch` writes files where nnU-Net and the backend look for them."""
    from autohijdra.segmentation import NnUNetBackend, NnUNetConfig

    model = assets.registered_model(assets.DEFAULT_MODEL_ID)
    checkpoint, *companions = assets.model_files(model)
    config = NnUNetConfig(
        executable="nnUNetv2_predict", dataset=model["dataset"],
        configuration=model["configuration"], fold=model["fold"],
        checkpoint_name=model["checkpoint_name"], environment={"nnUNet_results": str(tmp_path)},
    )
    (tmp_path / checkpoint.relative_path).parent.mkdir(parents=True)
    (tmp_path / checkpoint.relative_path).write_bytes(b"placeholder, never hashed here")
    backend = NnUNetBackend(config, {tmp_path / checkpoint.relative_path: model["sha256"]})
    assert {path.relative_to(tmp_path).as_posix() for path in backend.companion_files()} == {
        item.relative_path for item in companions}
    assert backend.companion_files() == {
        tmp_path / item.relative_path: item.sha256 for item in companions}


# ------------------------------------------------------------- distribution


def test_project_metadata_declares_the_nnunet_extra_and_a_plain_description():
    project = tomllib.loads(repository_file("pyproject.toml").read_text(encoding="utf-8"))["project"]
    extras = project["optional-dependencies"]
    assert any(item.startswith("nnunetv2") for item in extras["nnunet"])
    assert any(item.startswith("torch") for item in extras["nnunet"])
    # The base install and the desktop extra never pull in a deep-learning framework.
    for group in (project["dependencies"], extras["desktop"]):
        assert not any(item.startswith(("torch", "nnunetv2")) for item in group)
    assert "not a medical device" in project["description"]
    assert project["scripts"]["autohijdra"] == "autohijdra.cli:app"
    assert project["version"] == __version__


def test_frozen_application_entry_point_runs_the_command_line(tmp_path):
    """Installer users reach the demo and the atlas builder through the app itself."""
    entry = repository_file("packaging/autohijdra_app.py")
    version = subprocess.run([sys.executable, str(entry), "--version"],
                             capture_output=True, text=True, timeout=120)
    assert version.returncode == 0, version.stderr
    assert version.stdout.strip() == f"autohijdra {__version__}"
    demo = subprocess.run(
        [sys.executable, str(entry), "demo", "synthetic", "--output", str(tmp_path / "demo")],
        capture_output=True, text=True, timeout=300)
    assert demo.returncode == 0, demo.stderr
    assert (tmp_path / "demo/synthetic_demo.json").is_file()
    refused = subprocess.run(
        [sys.executable, str(entry), "atlas", "build", "--destination", str(tmp_path / "atlas")],
        capture_output=True, text=True, timeout=120)
    assert refused.returncode == 1
    assert refused.stderr.startswith("Error: ") and "--accept-noncommercial-license" in refused.stderr
    module = load_module("autohijdra_frozen_entry", "packaging/autohijdra_app.py")
    assert module._command_line_arguments(["-psn_0_12345"]) == []
    assert module._command_line_arguments(["-psn_0_1", "doctor"]) == ["doctor"]


def test_research_demo_and_atlas_tools_are_wrappers_around_the_packaged_code(tmp_path):
    from autohijdra.application import atlas_builder, demo
    from research.tools import build_hijdra_atlas, technical_demo

    assert build_hijdra_atlas.SOURCE_HASHES == atlas_builder.SOURCE_HASHES
    assert build_hijdra_atlas.SOURCE_PATHS == atlas_builder.SOURCE_PATHS
    first = technical_demo.synthetic_demo(tmp_path / "research")
    second = demo.synthetic_demo(tmp_path / "packaged", release=technical_demo.RELEASE)
    assert first == second
    for name in demo.DEMO_FILES:
        assert (tmp_path / "research" / name).read_bytes() == (
            tmp_path / "packaged" / name).read_bytes()
    demo.verify_synthetic_result(first, release=technical_demo.RELEASE)
    technical_demo.verify_synthetic_result(second)


def test_quickstart_workflow_commands_run_as_written(tmp_path, monkeypatch):
    """Every `autohijdra` line of the quickstart CI job works on this checkout."""
    import shlex

    from typer.testing import CliRunner

    from autohijdra.cli import app
    from autohijdra.export import verify_bundle

    workflow = repository_file(".github/workflows/quickstart.yml").read_text(encoding="utf-8")
    for needle in ("ubuntu-latest, macos-latest, windows-latest", "pip wheel --no-deps",
                   "python -m venv quickstart-env", "wheelhouse/autohijdra-*.whl"):
        assert needle in workflow, needle
    joined = workflow.replace("\\\n", " ")
    commands = [line.strip() for line in joined.splitlines() if line.strip().startswith("autohijdra ")]
    stages = [shlex.split(command)[1] for command in commands]
    for stage in ("demo", "imported-mask", "grade", "finalize", "export"):
        assert stage in stages, stage
    assert stages.index("demo") < stages.index("imported-mask") < stages.index("grade") \
        < stages.index("finalize") < stages.index("export")
    monkeypatch.chdir(tmp_path)
    for name in ("AUTOHIJDRA_ATLAS_DIR", "AUTOHIJDRA_DEBUG", "AUTOHIJDRA_NIFTI_HEADER_POLICY"):
        monkeypatch.delenv(name, raising=False)
    runner = CliRunner()
    for command in commands:
        result = runner.invoke(app, shlex.split(command)[1:])
        assert result.exit_code == 0, f"{command}\n{result.output}"
    verify_bundle(tmp_path / "quickstart/export")
    review = json.loads((tmp_path / "quickstart/export/review.json").read_text(encoding="utf-8"))
    assert review["review_state"] == "finalized"
    assert review["reviewed_totals"] == {"cistern": 13, "ventricle": 6, "total": 19}
