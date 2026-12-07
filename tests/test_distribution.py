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


def test_windows_cpython_dependency_notices_are_not_os_exceptions(tmp_path, monkeypatch):
    collector = load_module("distribution_windows_native", "packaging/collect_licenses.py")
    monkeypatch.setattr(collector.sys, "platform", "win32")
    monkeypatch.setattr(collector.sys, "base_prefix", str(tmp_path))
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


def test_qt_eglfs_kms_gbm_has_exact_qtbase_coverage(monkeypatch):
    collector = load_module("distribution_qt_gbm", "packaging/collect_licenses.py")
    files = ["PySide6/Qt/lib/libQt6EglFsKmsGbmSupport.so.6"]
    assert collector._qt_repositories(files) == ["qtbase"]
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
    assert all("/qt/qtbase/" in url and "/v6.10.1" in url for url in requested)
    with pytest.raises(ValueError, match="unmapped"):
        collector._qt_repositories(["libQt6EglFsKmsUnknownSupport.so.6"])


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
