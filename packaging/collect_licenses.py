"""Collect third-party licence texts for the desktop installers.

The PyInstaller bundle redistributes AutoHijdra's Python dependencies, among
them Qt for Python (PySide6, LGPL-3.0). This module finds every distribution
the bundled application depends on and returns the licence files to ship,
plus the LGPL-3.0 and GPL-3.0 texts that the PySide6 wheels do not contain.

    python packaging/collect_licenses.py --list
    python packaging/collect_licenses.py --output DIR
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import sysconfig
import time
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUNDLE_DIRECTORY = "licenses"
# Shipped in the repository because the PySide6 and shiboken6 wheels carry no
# licence text. LGPL-3.0 is a set of additional permissions on top of GPL-3.0,
# so both texts are needed.
STATIC_FILES = (
    # (file, folder inside the bundle's licence directory)
    (ROOT / "LICENSE", ""),
    (ROOT / "NOTICE", ""),
    (ROOT / "THIRD_PARTY_NOTICES.md", ""),
    (ROOT / "packaging/licenses/LGPL-3.0.txt", "Qt-PySide6"),
    (ROOT / "packaging/licenses/GPL-3.0.txt", "Qt-PySide6"),
    (ROOT / "packaging/licenses/SOURCES.md", ""),
)
_LICENSE_NAME = re.compile(r"(?i)^(licen[cs]e|copying|notice|authors|copyright)")
_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9][A-Za-z0-9_.\-]*)")
# The bundle excludes these (see autohijdra.spec), so their notices are not needed.
EXCLUDED = frozenset({"pytest", "openpyxl", "python-docx", "nnunetv2", "torch"})


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _required_name(requirement: str, extras: tuple[str, ...]) -> str | None:
    """Name of a requirement that applies on this platform with these extras."""
    try:
        from packaging.requirements import Requirement
    except ImportError:  # no marker evaluation: keep everything but other extras
        specification, _, marker = requirement.partition(";")
        wanted = re.findall(r"extra\s*==\s*['\"]([^'\"]+)['\"]", marker)
        if wanted and not any(extra in extras for extra in wanted):
            return None
        match = _REQUIREMENT.match(specification)
        return match.group(1) if match else None
    parsed = Requirement(requirement)
    if parsed.marker is not None and not any(
        parsed.marker.evaluate({"extra": extra}) for extra in (*extras, "")
    ):
        return None
    return parsed.name


def bundled_distributions(
    root: str = "autohijdra", extras: tuple[str, ...] = ("desktop",),
) -> dict[str, metadata.Distribution | None]:
    """Installed distributions reachable from ``root`` with the given extras.

    A requirement that is not installed (for example a platform-specific one)
    maps to ``None`` so the caller can report it rather than silently skip it.
    """
    found: dict[str, metadata.Distribution | None] = {}

    def visit(name: str, active: tuple[str, ...]) -> None:
        key = _normalize(name)
        if key in found or key in EXCLUDED:
            return
        try:
            distribution = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            found[key] = None
            return
        found[key] = distribution
        for requirement in distribution.requires or []:
            name = _required_name(requirement, active)
            if name:
                visit(name, ())

    visit(root, extras)
    return found


def license_files(distribution: metadata.Distribution) -> list[Path]:
    """Licence, notice and copyright files inside a distribution's metadata."""
    paths = []
    for entry in distribution.files or []:
        parts = entry.parts
        if entry.is_absolute() or ".." in parts:
            continue
        if not any(part.endswith(".dist-info") for part in parts):
            continue
        in_license_folder = "licenses" in parts or "license_files" in parts
        if in_license_folder or _LICENSE_NAME.match(parts[-1]):
            path = Path(str(distribution.locate_file(entry)))
            if path.is_file():
                paths.append(path)
    return sorted(set(paths))


def license_datas(distributions=None) -> list[tuple[str, str]]:
    """``(source file, destination folder)`` pairs for PyInstaller ``datas``."""
    datas: list[tuple[str, str]] = []
    for source, folder in STATIC_FILES:
        if not source.is_file():
            raise FileNotFoundError(f"required licence file is missing: {source}")
        datas.append((str(source), (Path(BUNDLE_DIRECTORY) / folder).as_posix()))
    if distributions is None:
        distributions = bundled_distributions()
    for name, distribution in sorted(distributions.items()):
        if distribution is None or name == "autohijdra":
            continue
        for path in license_files(distribution):
            relative = path.resolve().relative_to(Path(distribution.locate_file("")).resolve())
            # Preserve vendored package folders: several embedded dist-info
            # directories can each contain a different file named LICENSE.
            if relative.parts[0].endswith(".dist-info"):
                inner_parts = relative.parts[1:-1]
            else:
                inner_parts = relative.parts[:-1]
            if inner_parts and inner_parts[0] in {"licenses", "license_files"}:
                inner_parts = inner_parts[1:]
            inner = Path(*inner_parts) if inner_parts else Path()
            datas.append((str(path), (Path(BUNDLE_DIRECTORY) / name / inner).as_posix()))
    return datas


def _source_url(distribution):
    """Only public project URLs, never direct_url.json or editable-install paths."""
    get_all = getattr(distribution.metadata, "get_all", None)
    urls = (get_all("Project-URL") or []) if get_all else []
    return sorted(
        value.split(",", 1)[-1].strip() for value in urls
        if value.split(",", 1)[-1].strip().startswith("https://")
    )


def _python_license() -> Path | None:
    candidates = [
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        Path(sys.base_prefix) / "LICENSE.txt",
        Path(sys.base_prefix) / "LICENSE",
    ]
    return next((path for path in candidates if path.is_file()), None)


def _safe_name(value: str) -> str:
    # TOC destinations must be relative on every host (including Windows).
    value = value.replace("\\", "/")
    if value.startswith("/") or re.match(r"^[A-Za-z]:", value) or ".." in value.split("/"):
        raise ValueError("unsafe bundle destination")
    return value


class _GitHubAPIRedirectHandler(HTTPRedirectHandler):
    """Reject redirects before urllib can forward an API credential."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if target.scheme != "https" or target.hostname != "api.github.com":
            raise ValueError("untrusted authenticated attribution redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class UpstreamNotices:
    """Small, version-pinned text downloads; no archives, execution or extraction."""

    def __init__(self):
        self.cache = {}
        self.bytes = 0
        self.started = time.monotonic()

    def text(self, url):
        if url in self.cache:
            return self.cache[url]
        allowed = {"raw.githubusercontent.com", "api.github.com", "www.sqlite.org"}
        if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in allowed:
            raise ValueError("untrusted attribution URL")
        if len(self.cache) >= 512 or self.bytes >= 32 * 1024**2:
            raise ValueError("attribution download budget exceeded")
        if time.monotonic() - self.started > 600:
            raise ValueError("attribution download time budget exceeded")
        headers = {"User-Agent": "AutoHijdra-attribution/1"}
        # Hosted runner IPs share the unauthenticated GitHub API quota. Use
        # the workflow's read-only token only for the exact GitHub API host;
        # never send it to raw content or other attribution providers.
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if token and urlsplit(url).hostname == "api.github.com":
            headers["Authorization"] = "Bearer " + token
        request = Request(url, headers=headers)
        # urlopen's default redirect handler copies Authorization to the
        # redirect target. Check authenticated redirects before sending them,
        # not merely the final response URL after credentials have escaped.
        open_request = (build_opener(_GitHubAPIRedirectHandler()).open
                        if "Authorization" in headers else urlopen)
        limit = 8 * 1024**2 if urlsplit(url).hostname == "api.github.com" else 2 * 1024**2
        with open_request(request, timeout=15) as response:
            if urlsplit(response.geturl()).hostname not in allowed:
                raise ValueError("untrusted attribution redirect")
            raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("attribution response too large")
        text = raw.decode("utf-8")
        if not text.strip() or text.lstrip().lower().startswith(("<!doctype", "<html")):
            raise ValueError("empty or HTML attribution response")
        self.bytes += len(raw)
        self.cache[url] = text
        return text


def _command(arguments):
    result = subprocess.run(arguments, capture_output=True, text=True, timeout=20,
                            stdin=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError(f"{arguments[0]} could not identify native attribution")
    return result.stdout.strip()


# Every selected Qt library must map to a source module. Plugins can incorporate
# third-party code too; attribution covers the entire selected source repository,
# including optional implementations, rather than guessing wheel configure flags.
_QT_BASE = {"Core", "Gui", "Widgets", "Network", "DBus", "Concurrent", "Xml",
            "OpenGL", "OpenGLWidgets", "PrintSupport", "Sql", "Test"}
_QT_MODULES = {
    "Svg": "qtsvg", "SvgWidgets": "qtsvg",
    "Qml": "qtdeclarative", "QmlModels": "qtdeclarative",
    "QmlWorkerScript": "qtdeclarative", "Quick": "qtdeclarative",
    "QuickWidgets": "qtdeclarative", "QuickControls2": "qtdeclarative",
    "Multimedia": "qtmultimedia", "MultimediaWidgets": "qtmultimedia",
    "WaylandClient": "qtwayland", "WaylandCompositor": "qtwayland",
    "XcbQpa": "qtbase", "EglFSDeviceIntegration": "qtbase",
    "EglFsKmsSupport": "qtbase", "EglFsKmsGbmSupport": "qtbase",
    "ShaderTools": "qtshadertools",
}
# Audit whole module families, not only the first library a freezer reports.
# Public families follow Qt's source repositories; private helpers below are
# explicit CMake module declarations, with the exported "Private" suffix removed.
_QT_REPOSITORY_MODULES = {
    "qtbase": "DeviceDiscoverySupport FbSupport InputSupport KmsSupport "
              "EntryPoint TestInternals ExamplesAssetDownloader ExampleIcons "
              "WaylandGlobal",
    "qtwayland": "WlShellIntegration WaylandClientFeatures "
                 "WaylandEglClientHwIntegration WaylandEglCompositorHwIntegration "
                 "WaylandCompositorIviapplication WaylandCompositorPresentationTime "
                 "WaylandCompositorQtShell WaylandCompositorWLShell "
                 "WaylandCompositorXdgShell WaylandTextureSharing "
                 "WaylandTextureSharingExtension",
    "qtdeclarative": "QmlCore QmlAssetDownloader QmlCompiler QmlDebug QmlDom QmlFormat "
                     "QmlIntegration QmlLocalStorage QmlLS QmlMeta QmlNetwork QmlXmlListModel "
                     "QmlToolingSettings QmlTypeRegistrar PacketProtocol "
                     "LabsAnimation LabsFolderListModel LabsQmlModels LabsPlatform LabsSettings "
                     "LabsSharedImage LabsSynchronizer LabsWavefrontMesh "
                     "QuickEffects QuickParticles QuickTest QuickTestUtils QuickControlsTestUtils "
                     "QuickDialogs2 QuickDialogs2QuickImpl QuickDialogs2Utils QuickLayouts "
                     "QuickShapes QuickShapesDesignHelpers QuickTemplates2 QuickVectorImage "
                     "QuickVectorImageGenerator QuickVectorImageHelpers QuickControls2Impl "
                     "QuickControls2Basic QuickControls2BasicStyleImpl "
                     "QuickControls2Fusion QuickControls2FusionStyleImpl "
                     "QuickControls2Imagine QuickControls2ImagineStyleImpl "
                     "QuickControls2Material QuickControls2MaterialStyleImpl "
                     "QuickControls2Universal QuickControls2UniversalStyleImpl "
                     "QuickControls2FluentWinUI3StyleImpl QuickControls2IOSStyleImpl "
                     "QuickControls2MacOSStyleImpl QuickControls2WindowsStyleImpl",
    "qt3d": "3DAnimation 3DCore 3DExtras 3DInput 3DLogic 3DRender",
    "qtactiveqt": "AxContainer",
    "qtcharts": "Charts",
    "qtconnectivity": "Bluetooth Nfc",
    "qtdatavis3d": "DataVisualization",
    "qtgraphs": "Graphs GraphsWidgets",
    "qthttpserver": "HttpServer",
    "qtlocation": "Location",
    "qtpositioning": "Positioning PositioningQuick",
    "qtmultimedia": "SpatialAudio",
    "qtnetworkauth": "NetworkAuth",
    "qtquick3d": "Quick3D Quick3DAssetImport Quick3DAssetUtils Quick3DHelpers "
                 "Quick3DEffects Quick3DParticleEffects Quick3DParticles Quick3DRuntimeRender "
                 "Quick3DUtils Quick3DGlslParser Quick3DIblBaker",
    "qtquicktimeline": "QuickTimeline QuickTimelineBlendTrees",
    "qtremoteobjects": "RemoteObjects",
    "qtscxml": "Scxml StateMachine",
    "qtsensors": "Sensors",
    "qtserialport": "SerialPort",
    "qtserialbus": "SerialBus",
    "qtspeech": "TextToSpeech",
    "qttools": "Designer DesignerComponents Help UiTools",
    "qtvirtualkeyboard": "VirtualKeyboard",
    "qtwebchannel": "WebChannel WebChannelQuick",
    "qtwebengine": "WebEngineCore WebEngineQuick WebEngineWidgets Pdf PdfQuick PdfWidgets",
    "qtwebsockets": "WebSockets",
    "qtwebview": "WebView",
}
for _repository, _modules in _QT_REPOSITORY_MODULES.items():
    _QT_MODULES.update(dict.fromkeys(_modules.split(), _repository))


def _qt_repositories(files):
    repositories = {"qtbase"}
    for filename in files:
        filename = filename.replace("\\", "/")
        match = re.search(r"(?:libQt6|(?:^|/)Qt6?)([A-Z0-9][A-Za-z0-9]*?)(?:\.|/|$)", filename)
        if match:
            module = match.group(1).removesuffix("Private")
            if module in _QT_BASE:
                continue
            repository = _QT_MODULES.get(module)
            if not repository:
                raise ValueError(f"unmapped bundled Qt module: {module}")
            repositories.add(repository)
        if "/imageformats/" in filename:
            repositories.add("qtimageformats")
        if "wayland" in filename.lower():
            repositories.add("qtwayland")
    return sorted(repositories)


def _qt_notices(version, files, upstream, emit):
    result = []
    for repository in _qt_repositories(files):
        base = f"https://raw.githubusercontent.com/qt/{repository}/v{version}/"
        tree_url = f"https://api.github.com/repos/qt/{repository}/git/trees/v{version}?recursive=1"
        tree = json.loads(upstream.text(tree_url))
        if tree.get("truncated") or not isinstance(tree.get("tree"), list):
            raise ValueError(f"incomplete Qt source tree: {repository}")
        paths = {item["path"] for item in tree["tree"] if item["type"] == "blob"}
        attributions = sorted(path for path in paths if path.startswith("src/")
                              and path.endswith("qt_attribution.json"))
        if repository == "qtbase" and not attributions:
            raise ValueError("Qt embedded attribution metadata absent")
        for path in attributions:
            metadata_text = upstream.text(base + quote(path))
            # Qt's qtattributionsscanner accepts literal newlines in strings
            # (e.g. Android usage descriptions); preserve the original bytes.
            entries = json.loads(metadata_text, strict=False)
            if isinstance(entries, dict):
                entries = [entries]
            if not isinstance(entries, list) or not entries:
                raise ValueError(f"invalid Qt attribution: {path}")
            folder = f"Qt-PySide6/third-party/{repository}/{Path(path).parent.as_posix()}"
            metadata_file = emit(folder, "qt_attribution.json", metadata_text, base + quote(path))
            for index, entry in enumerate(entries):
                notices = [metadata_file]
                license_names = entry.get("LicenseFile", [])
                if isinstance(license_names, str):
                    license_names = [license_names]
                if not license_names:
                    # SPDX identifiers refer to the repository's REUSE texts.
                    identifiers = re.findall(r"[A-Za-z0-9][A-Za-z0-9.+-]*",
                                             entry.get("LicenseId", ""))
                    license_names = [f"/LICENSES/{identifier}.txt" for identifier in identifiers
                                     if identifier not in {"AND", "OR", "WITH"}]
                if not license_names:
                    raise ValueError(f"Qt attribution lacks license text: {path}")
                for filename in license_names:
                    # LicenseFile may legitimately contain ../ within the repo.
                    import posixpath
                    relative = posixpath.normpath(
                        filename[1:] if filename.startswith("/") else
                        f"{Path(path).parent.as_posix()}/{filename}")
                    if relative not in paths:
                        raise ValueError(f"Qt license not in source tree: {relative}")
                    url = base + quote(relative)
                    notices.append(emit(folder, f"{index}-{Path(relative).name}",
                                        upstream.text(url), url))
                result.append({
                    "name": f"qt-embedded-{repository}-{Path(path).parent.as_posix()}-{index}",
                    "kind": "embedded-source-attribution",
                    "version": entry.get("Version"), "license": entry.get("LicenseId"),
                    "sources": [base + quote(path), *([entry["DownloadLocation"]]
                                if entry.get("DownloadLocation") else [])],
                    "files": files, "license_files": notices,
                    "exceptions": ["Conservative coverage: all upstream attribution entries "
                                   "in the selected Qt source module are included, even when "
                                   "optional code is disabled in the wheel. This is not a claim "
                                   "that every optional implementation is present."],
                })
    return result


def _cpython_extension(source):
    """Prove a stdlib extension's origin, including Windows' sibling DLLs."""
    if not source:
        return False
    path = Path(source).resolve()
    stdlib = Path(sysconfig.get_path("stdlib")).resolve()
    if "site-packages" in path.parts or "dist-packages" in path.parts:
        return False
    if not (path.suffix.lower() in {".so", ".pyd", ".dylib"} or ".so." in path.name):
        return False
    if path.is_relative_to(stdlib):
        return True
    return (sys.platform == "win32" and path.suffix.lower() == ".pyd"
            and path.parent == Path(sys.base_prefix).resolve() / "DLLs")


def _debian_copyright(owner):
    # Following the package's installed symlink also handles documentation
    # shared with a parent package. Never guess a parent from the library name.
    copyright_file = Path("/usr/share/doc") / owner.split(":")[0] / "copyright"
    text = copyright_file.resolve(strict=True).read_text(encoding="utf-8")
    # Some machine-readable notices spell SPDX versions (Apache-2.0, GPL-2.0)
    # while Debian's common-licenses filenames omit the trailing ".0".
    aliases = {"Apache-2.0": "Apache-2", "GPL-2.0": "GPL-2",
               "GPL-3.0": "GPL-3", "LGPL-2.0": "LGPL-2"}
    for reference in sorted(set(re.findall(
            r"/usr/share/common-licenses/([A-Za-z0-9.+-]+)", text))):
        filename = reference.rstrip(".")
        path = Path("/usr/share/common-licenses") / filename
        if not path.is_file() and filename in aliases:
            path = path.with_name(aliases[filename])
        text += "\n" + path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError("empty Debian package copyright")
    return text


_CPYTHON_UCRT_DLLS = {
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
}

# Microsoft's own published Windows 10 SDK terms, pinned to an immutable
# upstream revision. These are SDK terms, not CPython's binary-build notice.
_WINDOWS_SDK_LICENSE_URL = (
    "https://raw.githubusercontent.com/microsoft/win32metadata/"
    "d31cac6680cadbaf39045301128048baccec92d2/licenses/sdk_license.txt"
)


def _windows_sdk_roots():
    """Installed SDK roots from both registry views; never environment/PATH."""
    try:
        import winreg
    except ImportError:
        return []

    roots = set()
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        for key, value in (
            (r"SOFTWARE\Microsoft\Windows Kits\Installed Roots", "KitsRoot10"),
            (r"SOFTWARE\Microsoft\Microsoft SDKs\Windows\v10.0", "InstallationFolder"),
        ):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key, 0,
                                    winreg.KEY_READ | view) as handle:
                    root, kind = winreg.QueryValueEx(handle, value)
                if kind == winreg.REG_SZ and isinstance(root, str) and root:
                    path = Path(root)
                    if path.is_absolute():
                        roots.add(path.resolve())
            except OSError:
                continue
    return sorted(roots, key=str)


def _windows_sdk_redist(path):
    """Match only an exact registered SDK UCRT DLL directory.

    The original SDK has Redist/ucrt/DLLs/<arch>; newer SDKs use
    Redist/<SDK-version>/ucrt/DLLs/<arch>. Never label arbitrary SDK
    descendants (bin, tests, nested vendor directories) redistributable.
    Resolve the directory as well as the file to reject junction escapes.
    """
    for root in _windows_sdk_roots():
        if not path.is_relative_to(root):
            continue
        parts = path.relative_to(root).parts[:-1]
        lowered = tuple(part.lower() for part in parts)
        version = None
        if len(parts) == 4 and lowered[:3] == ("redist", "ucrt", "dlls"):
            version = "unversioned"
        elif (len(parts) == 5 and lowered[0] == "redist"
              and re.fullmatch(r"10\.\d+\.\d+\.\d+", parts[1])
              and lowered[2:4] == ("ucrt", "dlls")):
            version = parts[1]
        if (version and lowered[-1] in {"x86", "x64", "arm", "arm64"}
                and (root.joinpath(*parts)).resolve() == path.parent):
            return root, version, lowered[-1]
    return None


def _windows_file_version(path):
    """Read the selected PE's version resource, not the host Windows version."""
    from ctypes import wintypes

    library = ctypes.WinDLL("version", use_last_error=True)
    size_function = library.GetFileVersionInfoSizeW
    size_function.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    size_function.restype = wintypes.DWORD
    read_function = library.GetFileVersionInfoW
    read_function.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                             wintypes.LPVOID]
    read_function.restype = wintypes.BOOL
    query_function = library.VerQueryValueW
    query_function.argtypes = [wintypes.LPCVOID, wintypes.LPCWSTR,
                              ctypes.POINTER(ctypes.c_void_p),
                              ctypes.POINTER(wintypes.UINT)]
    query_function.restype = wintypes.BOOL
    ignored = wintypes.DWORD()
    size = size_function(str(path), ctypes.byref(ignored))
    if not size or size > 1024**2:
        raise ValueError("selected SDK DLL version resource unavailable")
    buffer = ctypes.create_string_buffer(size)
    pointer, length = ctypes.c_void_p(), wintypes.UINT()
    if (not read_function(str(path), 0, size, buffer)
            or not query_function(buffer, "\\", ctypes.byref(pointer), ctypes.byref(length))
            or length.value < 13 * ctypes.sizeof(wintypes.DWORD) or not pointer.value):
        raise ValueError("selected SDK DLL version resource invalid")
    fields = ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD))
    if fields[0] != 0xFEEF04BD:
        raise ValueError("selected SDK DLL version signature invalid")
    return ".".join(str(number) for number in (
        fields[2] >> 16, fields[2] & 0xFFFF, fields[3] >> 16, fields[3] & 0xFFFF))


def _windows_sdk_attribution(path, sdk, upstream):
    root, sdk_version, architecture = sdk
    dll_version = _windows_file_version(path)
    # Prefer the selected SDK's installed plain-text terms. Do not substitute
    # an RTF file into the UTF-8 attribution inventory.
    candidates = [root / "License Agreement" / name
                  for name in ("License.txt", "license.txt")]
    candidates += [root / name for name in ("License.txt", "license.txt")]
    text = None
    for candidate in candidates:
        if candidate.is_file():
            raw = candidate.read_bytes()
            text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff"))
                              else "utf-8-sig")
            break
    sources = ["https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment"]
    if text is None:
        text = upstream.text(_WINDOWS_SDK_LICENSE_URL)
        sources.append(_WINDOWS_SDK_LICENSE_URL)
    if not text.strip() or "Distributable Code" not in text or "REDIST.TXT" not in text:
        raise ValueError("Windows SDK redistribution license unavailable or invalid")
    # Directory SDK version and DLL file version are different facts. In
    # particular the legacy, unversioned Redist directory must not inherit the
    # newest installed Include directory's SDK version.
    return "microsoft-windows-sdk-ucrt", dll_version, text, sources, [
        (f"Microsoft Windows SDK 10 UCRT redistributable; registered SDK root, "
        f"exact Redist UCRT DLL directory; SDK directory version: {sdk_version}; "
        f"architecture: {architecture}; selected DLL file version: {dll_version}. "
        "Full SDK Distributable Code conditions are preserved. This is bundled "
        "redistributable code, not a Windows OS-component exception."),
        ("License text from the selected installed SDK." if len(sources) == 1 else
         "License text from Microsoft's immutable official Windows 10 SDK terms "
         "publication; not a claim that the license publication revision is the DLL version."),
    ]


def _windows_system_directory():
    """Ask Windows for the process architecture's system directory, not PATH."""
    function = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW
    function.argtypes = [ctypes.c_wchar_p, ctypes.c_uint]
    function.restype = ctypes.c_uint
    buffer = ctypes.create_unicode_buffer(32768)
    length = function(buffer, len(buffer))
    if not length or length >= len(buffer):
        raise ValueError("Windows system directory unavailable")
    return Path(buffer.value).resolve()


def _windows_runtime_origin(path):
    """Classify resolved exact parents; never trust a Windows-looking suffix."""
    base = Path(sys.base_prefix).resolve()
    if path.parent == base:
        return "cpython-root"
    if path.parent == base / "DLLs":
        return "cpython-dlls"
    sdk = _windows_sdk_redist(path)
    if sdk:
        return f"windows-sdk-ucrt-redist/{sdk[1]}/{sdk[2]}"
    if path.parent == _windows_system_directory():
        return "windows-system"
    return "cpython-other" if path.is_relative_to(base) else "untrusted"


def _windows_source_diagnostic(path):
    """Expose only positive public installation prefixes, never user paths."""
    from pathlib import PureWindowsPath

    windows = PureWindowsPath(str(path))
    for prefix in (r"C:\Program Files (x86)\Windows Kits\10",
                   r"C:\Program Files\Windows Kits\10"):
        root = PureWindowsPath(prefix)
        if windows.is_relative_to(root):
            relative = windows.relative_to(root)
            # Positive allowlist of SDK layout characters; no arbitrary path
            # tails from user-owned directories or control characters in CI.
            if all(re.fullmatch(r"[A-Za-z0-9_. -]+", part) for part in relative.parts):
                return f"; selected public source: {root / relative}"
    sdk = _windows_sdk_redist(path)
    if sdk:
        return "; selected source: <registered-Windows-SDK>/" + path.relative_to(sdk[0]).as_posix()
    return ""


def _native_system_attribution(source, destination, upstream):
    """Return evidence, never infer an OS exception from the basename alone."""
    path = Path(source).resolve()
    basename = path.name.lower()
    if sys.platform == "darwin" and str(path).startswith(("/System/Library/", "/usr/lib/")):
        return "apple-system-runtime", platform.mac_ver()[0], "", [
            "https://www.apple.com/legal/sla/",
        ], ["Apple OS component supplied by macOS; not an independently licensed "
            "third-party wheel. System framework/library dependency, not an "
            "application-owned replacement; no LGPL replacement exemption is implied."]
    # Query the selected file, not whichever copy happens to be importable.
    queries = (
        ("lzma", "lzma_version_string", "xz", "https://raw.githubusercontent.com/tukaani-project/xz/v{}/COPYING"),
        ("bz2", "BZ2_bzlibVersion", "bzip2", "https://raw.githubusercontent.com/libarchive/bzip2/bzip2-{}/LICENSE"),
        ("expat", "XML_ExpatVersion", "expat", "https://raw.githubusercontent.com/libexpat/libexpat/R_{}/expat/COPYING"),
        ("sqlite", "sqlite3_libversion", "sqlite", None),
        ("zlib", "zlibVersion", "zlib", "https://raw.githubusercontent.com/madler/zlib/v{}/LICENSE"),
    )
    for needle, symbol, name, template in queries:
        if needle not in basename or sys.platform == "linux" or _cpython_extension(path):
            continue
        library = ctypes.CDLL(str(path))
        function = getattr(library, symbol)
        function.restype = ctypes.c_char_p
        function.argtypes = []
        version = function().decode("ascii").split(",")[0].removeprefix("expat_")
        if not re.fullmatch(r"\d+(?:\.\d+)+", version):
            raise ValueError("invalid native runtime version")
        if name == "sqlite":
            return name, version, (
                "SQLite is in the public domain. All of the code and documentation "
                "in SQLite has been dedicated to the public domain by the authors.\n"
                "https://www.sqlite.org/copyright.html\n"), [
                "https://www.sqlite.org/copyright.html",
                f"https://sqlite.org/src/timeline?r=version-{version}",
            ], ["SQLite public-domain dedication; exact native version queried."]
        url = template.format(version.replace(".", "_") if name == "expat" else version)
        text = upstream.text(url)
        if name == "xz":
            extra = url.rsplit("/", 1)[0] + (
                "/COPYING.0BSD" if tuple(map(int, version.split("."))) >= (5, 6, 0)
                else "/COPYING")
            if extra != url:
                text += "\n" + upstream.text(extra)
        return name, version, text, [url], []
    if sys.platform == "win32":
        # CPython's libffi DLL is a versioned dependency of its exact source tag.
        if basename.startswith("libffi") and path.is_relative_to(Path(sys.base_prefix).resolve()):
            url = f"https://raw.githubusercontent.com/python/cpython/v{platform.python_version()}/PCbuild/python.props"
            props = upstream.text(url)
            match = re.search(r"libffi-(\d+\.\d+\.\d+)", props)
            if not match:
                raise ValueError("CPython libffi source version absent")
            version = match.group(1)
            license_url = f"https://raw.githubusercontent.com/python/cpython-source-deps/libffi-{version}/LICENSE"
            return "libffi", version, upstream.text(license_url), [url, license_url], [
                "CPython installation libffi DLL; version from this runtime's PCbuild dependency pin."]
        microsoft_runtime = re.fullmatch(r"(?:vcruntime|msvcp)\d+(?:_\d+)?\.dll", basename)
        ucrt = basename in _CPYTHON_UCRT_DLLS
        if microsoft_runtime or ucrt:
            if ucrt:
                sdk = _windows_sdk_redist(path)
                if sdk:
                    return _windows_sdk_attribution(path, sdk, upstream)
            origin = _windows_runtime_origin(path)
            if ucrt and origin == "windows-system":
                # PyInstaller 6.22.3 explicitly includes API-set/UCRT DLLs even
                # from system directories. These are not CPython's redist copy.
                return "microsoft-windows-runtime", platform.win32_ver()[1], "", [
                    "https://learn.microsoft.com/en-us/cpp/windows/universal-crt-deployment",
                    "https://www.microsoft.com/en-us/useterms",
                ], [
                    "Microsoft Windows system UCRT/API-set component: selected source "
                    "resolved directly inside GetSystemDirectoryW's directory. "
                    "Windows version reported by the build host, not a CPython version. "
                    "Windows operating-system terms apply; this attribution is not "
                    "a grant of redistribution rights or an LGPL replacement exemption. "
                    "Not attributed to CPython's app-local Microsoft redistributables."]
            # Exact CPython runtime directories only, never arbitrary descendants
            # such as Lib/site-packages or an untrusted PATH copy.
            if origin not in {"cpython-root", "cpython-dlls"}:
                raise ValueError("Microsoft runtime is not part of the CPython installation "
                                 f"(normalized source class: {origin})")
            url = f"https://raw.githubusercontent.com/python/cpython/v{platform.python_version()}/PC/crtlicense.txt"
            return "microsoft-cpython-runtime", platform.python_version(), upstream.text(url), [
                url, *([f"https://raw.githubusercontent.com/python/cpython/"
                        f"v{platform.python_version()}/Tools/msi/ucrt/ucrt.wixproj"] if ucrt else []),
            ], ["Microsoft Distributable Code shipped with this CPython Windows binary "
                "build. CPython's redistribution conditions are preserved verbatim; "
                "this is not a Windows OS-component exception."]
    if sys.platform == "linux":
        try:
            ownership = _command(["dpkg-query", "-S", str(path)])
        except ValueError:
            # Ubuntu usrmerge leaves package records at /lib while realpaths
            # live at /usr/lib. Query the same system path, not a basename glob.
            if not str(path).startswith("/usr/lib/"):
                raise
            ownership = _command(["dpkg-query", "-S", str(path).removeprefix("/usr")])
        owner = ownership.splitlines()[0].split(": ")[0]
        fields = _command(["dpkg-query", "-W", "-f=${Version}\t${source:Package}\t${source:Version}",
                           owner]).split("\t")
        version, package, source_version = fields
        package = package or owner.split(":")[0]
        text = _debian_copyright(owner)
        return package, version, text, [
            f"https://launchpad.net/ubuntu/+source/{quote(package)}/{quote(source_version or version)}",
            f"https://sources.debian.org/src/{quote(package)}/{quote(source_version or version)}/",
        ], []
    if sys.platform == "darwin":
        match = re.search(r"/Cellar/([^/]+)/([^/]+)/", str(path))
        if match:
            formula, cellar_version = match.groups()
            receipt = json.loads(_command(["brew", "info", "--json=v2", formula]))["formulae"][0]
            versions = {item["version"] for item in receipt["installed"]}
            if cellar_version not in versions:
                raise ValueError("Homebrew native version not installed")
            version = cellar_version.split("_")[0]
            urls = {
                "xz": f"https://raw.githubusercontent.com/tukaani-project/xz/v{version}/COPYING",
                "zlib": f"https://raw.githubusercontent.com/madler/zlib/v{version}/LICENSE",
                "expat": f"https://raw.githubusercontent.com/libexpat/libexpat/R_{version.replace('.', '_')}/expat/COPYING",
                "libffi": f"https://raw.githubusercontent.com/libffi/libffi/v{version}/LICENSE",
            }
            if formula == "sqlite":
                return formula, version, (
                    "SQLite is in the public domain. All authors have disclaimed copyright.\n"
                    "https://www.sqlite.org/copyright.html\n"), [
                        f"https://www.sqlite.org/chronology.html", receipt["urls"]["stable"]["url"],
                    ], ["Public-domain dedication: https://www.sqlite.org/copyright.html"]
            if formula in urls:
                url = urls[formula]
                return formula, version, upstream.text(url), [url, receipt["urls"]["stable"]["url"]], []
    raise ValueError(f"no attributable native package or OS exception: {destination}")


def collect_analysis_licenses(analysis, output: Path):
    """Collect attribution from the *actual* Analysis TOCs, after hooks run.

    Returns PyInstaller data TOCs. Source paths are used only while building;
    published JSON contains bundle-relative names, versions and public URLs.
    Missing metadata requirements are irrelevant unless their code was selected.
    """
    records = {}
    packages = metadata.packages_distributions()
    installed = {}
    for distribution in metadata.distributions():
        name = _normalize(distribution.metadata["Name"])
        installed[name] = distribution
        for entry in distribution.files or []:
            if not entry.is_absolute() and ".." not in entry.parts:
                path = Path(distribution.locate_file(entry)).resolve()
                records.setdefault(path, set()).add(name)

    components = {}
    native = []
    hooks = []
    upstream = UpstreamNotices()
    gaps = []
    downloaded = {}

    def component(name):
        if name not in components:
            distribution = installed.get(name)
            components[name] = {
                "name": name, "kind": "python-distribution",
                "version": distribution.version if distribution else None,
                "license": distribution.metadata.get("License-Expression") if distribution else None,
                "sources": _source_url(distribution) if distribution else [],
                "files": [], "license_files": [], "exceptions": [],
            }
        return components[name]

    for kind, toc in (
        ("module", analysis.pure), ("native", analysis.binaries),
        ("data", analysis.datas), ("script", analysis.scripts),
    ):
        for destination, source, *_ in toc:
            destination = _safe_name(destination)
            source_path = Path(source).resolve() if source else None
            # Existing attribution files are not evidence of bundled code.
            if destination.startswith("licenses/"):
                continue
            owners = set(records.get(source_path, ()))
            if kind == "module" and not owners:
                owners.update(_normalize(n) for n in packages.get(destination.split(".")[0], []))
            if kind == "script" and destination.startswith("pyi_rth_"):
                hooks.append(destination)
                if not owners:
                    if source_path and "_pyinstaller_hooks_contrib" in source_path.parts:
                        owners.add("pyinstaller-hooks-contrib")
                    elif source_path and "PyInstaller" in source_path.parts:
                        owners.add("pyinstaller")
            for name in sorted(owners):
                component(name)["files"].append(destination)
            if kind == "native":
                native.append({"file": destination, "components": sorted(owners),
                               "_source": str(source_path) if source else ""})

    selected = {name: installed[name] for name in components if name in installed}
    # The bootloader/loader is embedded regardless of whether hooks are selected.
    if "pyinstaller" in installed:
        selected["pyinstaller"] = installed["pyinstaller"]
        component("pyinstaller")["files"].append("embedded bootloader and loader")
    # Analysis already included dependency-graph notices. Replace them with the
    # actual selection, so unused packages do not appear in published inventory.
    analysis.datas[:] = [entry for entry in analysis.datas
                         if not entry[0].replace("\\", "/").startswith("licenses/")]
    datas = license_datas(selected)
    output.mkdir(parents=True, exist_ok=True)

    def add_text(folder, filename, text, url=None):
        _safe_name(f"{folder}/{filename}")
        path = output / folder / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        datas.append((str(path), f"licenses/{folder}"))
        if url:
            downloaded[f"{folder}/{filename}"] = url
        return f"{folder}/{filename}"

    # Own Python attribution; never accidentally rely on typing-extensions.
    python = component("python")
    python.update(kind="runtime", version=platform.python_version(),
                  license="PSF-2.0 AND historical Python licenses",
                  sources=[f"https://github.com/python/cpython/tree/v{platform.python_version()}"])
    python["files"] = ["embedded standard library", *[
        item["file"] for item in native
        if re.search(r"(?i)(libpython|python\d+|Python(?:\.framework)?(?:/|$))", item["file"])
    ]]
    python_license = _python_license()
    python_base = f"https://raw.githubusercontent.com/python/cpython/v{python['version']}/"
    try:
        add_text("Python", "LICENSE.txt",
                 python_license.read_text(encoding="utf-8") if python_license else
                 upstream.text(python_base + "LICENSE"),
                 None if python_license else python_base + "LICENSE")
        add_text("Python", "ACKNOWLEDGEMENTS.rst",
                 upstream.text(python_base + "Doc/license.rst"),
                 python_base + "Doc/license.rst")
    except (OSError, ValueError) as exc:
        gaps.append(f"python: exact-version attribution unavailable: {exc}")
    # Full stdlib third-party acknowledgements, when provided by the interpreter.
    for filename in ("LICENSE", "LICENSE.txt"):
        path = Path(sysconfig.get_path("stdlib")) / "LICENSES" / filename
        if path.is_file():
            datas.append((str(path), "licenses/Python"))
    # Windows CPython statically links these into extension modules, so there
    # may be no standalone DLL in Analysis from which to collect attribution.
    if sys.platform == "win32" and any(
        Path(item["file"]).name.startswith(("_bz2.", "_lzma.", "_ctypes.", "pyexpat."))
        for item in native
    ):
        try:
            expat_files = [item["file"] for item in native
                           if Path(item["file"]).name.startswith("pyexpat.")
                           and _cpython_extension(item["_source"])]
            if expat_files:
                header_url = python_base + "Modules/expat/expat.h"
                header = upstream.text(header_url)
                parts = [re.search(rf"^#define XML_{part}_VERSION\s+(\d+)\s*$",
                                   header, re.MULTILINE)
                         for part in ("MAJOR", "MINOR", "MICRO")]
                if not all(parts):
                    raise ValueError("CPython embedded Expat source version absent")
                url = python_base + "Modules/expat/COPYING"
                entry = component("python-embedded-expat")
                entry.update(kind="embedded-source-attribution",
                             version=".".join(part.group(1) for part in parts),
                             license="MIT", sources=[header_url, url], files=expat_files)
                entry["license_files"].append(add_text(
                    entry["name"], "COPYING", upstream.text(url), url))
            props_url = python_base + "PCbuild/python.props"
            props = (upstream.text(props_url) if any(
                Path(item["file"]).name.startswith(("_bz2.", "_lzma.", "_ctypes."))
                for item in native) else "")
            for module, dependency, filename in (
                ("_bz2", "bzip2", "LICENSE"), ("_lzma", "xz", "COPYING"),
                ("_ctypes", "libffi", "LICENSE"),
            ):
                bundled = [item["file"] for item in native
                           if Path(item["file"]).name.startswith(module + ".")]
                if not bundled:
                    continue
                match = re.search(rf"{dependency}-(\d+(?:\.\d+)+)", props)
                if not match:
                    raise ValueError(f"CPython {dependency} dependency version absent")
                version = match.group(1)
                url = (f"https://raw.githubusercontent.com/python/cpython-source-deps/"
                       f"{dependency}-{version}/{filename}")
                entry = component(f"python-embedded-{dependency}")
                entry.update(kind="embedded-source-attribution", version=version,
                             sources=[props_url, url], files=bundled)
                entry["license_files"].append(add_text(
                    entry["name"], filename, upstream.text(url), url))
                if dependency == "xz" and tuple(map(int, version.split("."))) >= (5, 6, 0):
                    extra_url = url.rsplit("/", 1)[0] + "/COPYING.0BSD"
                    entry["license_files"].append(add_text(
                        entry["name"], "COPYING.0BSD", upstream.text(extra_url), extra_url))
        except (OSError, ValueError) as exc:
            gaps.append(f"python: Windows embedded dependency notices unavailable: {exc}")

    qt_names = {"pyside6", "pyside6-essentials", "pyside6-addons", "shiboken6"}
    if qt_names & components.keys():
        from PySide6.QtCore import qVersion
        qt_version = qVersion()
        pyside_version = installed["pyside6-essentials"].version
        qt = component("qt")
        qt.update(kind="native-framework", version=qt_version, sources=[
            f"https://download.qt.io/archive/qt/{'.'.join(qt_version.split('.')[:2])}/{qt_version}/submodules/",
            f"https://code.qt.io/cgit/qt/qtbase.git/tree/?h=v{qt_version}",
        ])
        qt["license"] = "LGPL-3.0-only; embedded third-party components have separate terms"
        qt["files"] = sorted(item["file"] for item in native
                             if "PySide6/" in item["file"] or "Qt" in item["file"])
        add_text("Qt-PySide6", "NOTICE.txt",
                 f"Qt {qt_version}; Qt for Python (PySide6/shiboken6) {pyside_version}.\n"
                 "Copyright (C) The Qt Company Ltd. and other contributors.\n"
                 "Included unmodified as dynamically replaceable libraries.\n"
                 f"Qt source: {qt['sources'][0]}\n"
                 "Source tags: https://code.qt.io/cgit/pyside/pyside-setup.git/tree/"
                 f"?h=v{pyside_version}\n")
        for name in (qt_names & components.keys()) | {"qt"}:
            components[name]["license_files"].extend(
                ["Qt-PySide6/LGPL-3.0.txt", "Qt-PySide6/GPL-3.0.txt", "Qt-PySide6/NOTICE.txt"])
        try:
            for embedded in _qt_notices(qt_version, qt["files"], upstream, add_text):
                components[embedded["name"]] = embedded
            qt["license_files"].extend(
                filename for embedded in components.values()
                if embedded["name"].startswith("qt-embedded-")
                for filename in embedded["license_files"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            gaps.append(f"qt: exact-version embedded attribution unavailable: {exc}")

    openssl_versions = {}
    openssl_groups = {}
    openssl_components = {}

    def openssl_version(source):
        if not source:
            raise ValueError("OpenSSL selected source missing")
        library = ctypes.CDLL(source)
        function = getattr(library, "OpenSSL_version", None) or library.SSLeay_version
        function.restype = ctypes.c_char_p
        function.argtypes = [ctypes.c_int]
        raw = function(0).decode("ascii")
        match = re.match(r"^OpenSSL (\d+\.\d+\.\d+[a-z]?)(?:\s|$)", raw)
        if not match:
            raise ValueError("unsupported or invalid OpenSSL native version")
        return match.group(1)

    selected_openssl = [item for item in native if not item["components"] and
                        re.search(r"(?i)(libssl|libcrypto|ssleay|libeay)", item["file"])]
    # Query every crypto copy first; SSL DLLs on Windows may not export the
    # version symbol. Associate those only through resolved import source paths.
    for item in sorted(selected_openssl,
                       key=lambda item: not bool(re.search(r"(?i)(crypto|libeay)", item["file"]))):
        try:
            try:
                version = openssl_version(item["_source"])
            except AttributeError:
                if re.search(r"(?i)(crypto|libeay)", item["file"]):
                    raise
                from PyInstaller.depend.bindepend import get_imports
                dependencies = {
                    openssl_versions[str(Path(source).resolve())]
                    for name, source in get_imports(item["_source"])
                    if source and re.search(r"(?i)(crypto|libeay)", name)
                    and str(Path(source).resolve()) in openssl_versions
                }
                if len(dependencies) != 1:
                    raise ValueError("SSL dependency version not proven by selected crypto path")
                version = dependencies.pop()
            openssl_versions[item["_source"]] = version
            openssl_groups.setdefault(version, []).append(item["file"])
        except (OSError, AttributeError, ValueError, ImportError) as exc:
            gaps.append(f"{item['file']}: OpenSSL native version not verified "
                        f"({type(exc).__name__})")
    interpreter_openssl_files = []
    if "_ssl" in sys.builtin_module_names:
        # python-build-standalone may compile _ssl and OpenSSL into libpython.
        interpreter_openssl_files.extend(path for path in python["files"]
                                         if path != "embedded standard library")
    # A statically linked OpenSSL is redistributed too. PyInstaller's dependency
    # inspector can distinguish it from _ssl referring to an external libssl.
    for destination, source, *_ in analysis.binaries:
        if Path(destination).name.startswith(("_ssl.", "_hashlib.")):
            try:
                from PyInstaller.depend.bindepend import get_imports
            except ImportError:
                continue  # standalone collection has no freezer dependency
            imports = get_imports(source)
            if not any(re.search(r"(?i)(libssl|libcrypto|ssleay|libeay)", name)
                       for name, _ in imports):
                interpreter_openssl_files.append(_safe_name(destination))
    interpreter_version = None
    if interpreter_openssl_files:
        import ssl
        interpreter_version = ssl.OPENSSL_VERSION.split()[1]
        if not re.fullmatch(r"\d+\.\d+\.\d+[a-z]?", interpreter_version):
            gaps.append("openssl: unsupported interpreter OpenSSL version")
        else:
            openssl_groups.setdefault(interpreter_version, []).extend(interpreter_openssl_files)
    for version, bundled_files in sorted(openssl_groups.items()):
        name = ("openssl" if len(openssl_groups) == 1 or version == interpreter_version
                else f"openssl-{version}")
        folder = "OpenSSL" if name == "openssl" else f"OpenSSL-{version}"
        openssl = component(name)
        modern = int(version.split(".")[0]) >= 3
        openssl.update(kind="native-library", version=version,
                       sources=[f"https://github.com/openssl/openssl/tree/openssl-{version}"])
        openssl["license"] = "Apache-2.0" if modern else "legacy OpenSSL"
        openssl["files"] = sorted(set(bundled_files))
        openssl_components.update((filename, name) for filename in bundled_files)
        tag = f"openssl-{version}" if modern else (
            f"OpenSSL_{version.replace('.', '_')}")
        url = f"https://raw.githubusercontent.com/openssl/openssl/{tag}/" + (
            "LICENSE.txt" if modern else "LICENSE")
        openssl["sources"] = [f"https://github.com/openssl/openssl/tree/{tag}"]
        try:
            openssl["license_files"].append(add_text(folder, "LICENSE.txt", upstream.text(url), url))
        except (OSError, ValueError) as exc:
            gaps.append(f"{name}: exact-version license unavailable: {exc}")
        openssl["license_files"].append(add_text(folder, "NOTICE.txt",
                 f"OpenSSL {version}. Copyright The OpenSSL Project Authors.\n"
                 f"Source: {openssl['sources'][0]}\n"
                 "Dynamic library versions are queried from the selected binaries; "
                 "SSL DLLs without a version export require a resolved selected crypto dependency. "
                 "Only statically incorporated interpreter code uses ssl.OPENSSL_VERSION. "
                 "Other wheel copies retain their own attribution.\n"))

    if "pyinstaller" in components:
        pi = components["pyinstaller"]
        pi["kind"] = "freezer-runtime"
        pi["license"] = "GPL-2.0-or-later WITH Bootloader Exception; Apache-2.0 runtime hooks"
        pi["runtime_hooks"] = sorted(hooks)
        add_text("pyinstaller", "RUNTIME-HOOKS-NOTICE.txt",
                 f"PyInstaller {pi['version']} runtime hooks are Apache-2.0.\n"
                 "Copyright (c) PyInstaller Development Team.\n"
                 "Bootloader and loader: GPL-2.0-or-later with the Bootloader Exception.\n"
                 "The exception permits distributing the combined application without "
                 "restrictions arising from these files.\n"
                 f"Source: https://github.com/pyinstaller/pyinstaller/tree/v{pi['version']}\n"
                 + "\n".join(hooks) + "\n")
        datas.append((str(ROOT / "LICENSE"), "licenses/pyinstaller/runtime-hooks"))
    if "pyinstaller-hooks-contrib" in components:
        contrib = components["pyinstaller-hooks-contrib"]
        contrib["kind"] = "runtime-hooks"
        contrib["license"] = "Apache-2.0 (selected runtime hooks)"
        contrib["runtime_hooks"] = sorted(
            destination for destination in hooks if destination in contrib["files"])
        add_text("pyinstaller-hooks-contrib", "RUNTIME-HOOKS-NOTICE.txt",
                 f"PyInstaller contributed hooks {contrib['version']}.\n"
                 "Runtime hooks: Apache-2.0; standard build-time hooks are not "
                 "redistributed merely because they were used during Analysis.\n"
                 "Copyright PyInstaller Development Team and contributors.\n"
                 "Source: https://github.com/pyinstaller/pyinstaller-hooks-contrib/tree/"
                 f"v{contrib['version']}\n")
    # Preserve the selected hooks' own copyright headers rather than substituting
    # a guessed year or contributor list in the convenience notice.
    for destination, source, *_ in analysis.scripts:
        if destination.startswith("pyi_rth_") and source:
            lines = Path(source).read_text(encoding="utf-8").splitlines()
            header = []
            for line in lines:
                if line.startswith("#") or not line.strip():
                    header.append(line)
                else:
                    break
            owner = ("pyinstaller-hooks-contrib" if "_pyinstaller_hooks_contrib"
                     in Path(source).parts else "pyinstaller")
            add_text(owner, f"{destination}-COPYRIGHT.txt", "\n".join(header) + "\n")

    # Standard-library extensions belong to this interpreter, not arbitrary
    # wheel/native code. Incorporated-code notices come from this CPython tag.
    for item in native:
        source = Path(item["_source"]) if item["_source"] else None
        if item["file"] in python["files"]:
            item["components"] = sorted(set(item["components"]) | {"python"})
        elif not item["components"] and _cpython_extension(source):
            item["components"] = ["python"]
            python["files"].append(item["file"])
        if item["file"] in openssl_components:
            item["components"] = sorted(set(item["components"]) |
                                        {openssl_components[item["file"]]})
        if not item["components"]:
            try:
                name, version, text, sources, exceptions = _native_system_attribution(
                    item["_source"], item["file"], upstream)
                name = f"native-{_normalize(name)}"
                if name in components and components[name]["version"] != version:
                    name += f"-{_normalize(version)}"
                entry = component(name)
                entry.update(kind="native-library", version=version, sources=sources,
                             exceptions=exceptions)
                entry["files"].append(item["file"])
                if text:
                    notice_url = (_WINDOWS_SDK_LICENSE_URL
                                  if _WINDOWS_SDK_LICENSE_URL in sources else None)
                    entry["license_files"].append(
                        add_text(name, "COPYRIGHT.txt", text, notice_url))
                elif exceptions:
                    entry["license_files"].append(add_text(
                        name, "OS-COMPONENT-EXCEPTION.txt", "\n".join(exceptions + sources) + "\n"))
                item["components"] = [name]
            except (OSError, ValueError, AttributeError, subprocess.SubprocessError, KeyError) as exc:
                # Keep published diagnostics free of private machine paths.
                diagnostic = ""
                if sys.platform == "win32":
                    try:
                        origin = _windows_runtime_origin(Path(item["_source"]).resolve())
                    except (OSError, ValueError, AttributeError):
                        origin = "system-directory-unavailable"
                    diagnostic = f"; normalized source class: {origin}"
                    diagnostic += _windows_source_diagnostic(Path(item["_source"]).resolve())
                gaps.append(f"{item['file']}: native attribution unresolved "
                            f"({type(exc).__name__}); require package copyright or "
                            f"a source-path-proven OS-component exception{diagnostic}")
        item.pop("_source")

    # Destination collisions are errors, not silent last-file-wins copies.
    files = {}
    for source, folder in sorted(set(datas)):
        relative = _safe_name(f"{folder}/{Path(source).name}").removeprefix("licenses/")
        digest = hashlib.sha256(Path(source).read_bytes()).hexdigest()
        if relative in files and files[relative]["sha256"] != digest:
            raise ValueError(f"conflicting license destination: {relative}")
        files[relative] = {"file": relative, "sha256": digest,
                          "provenance": "versioned upstream" if relative in downloaded else
                          "repository" if Path(source).is_relative_to(ROOT / "packaging/licenses")
                          or Path(source).parent == ROOT else "installed component"}
        if relative in downloaded:
            files[relative]["source_url"] = downloaded[relative]
        prefix = relative.split("/")[0]
        name = "python" if prefix == "Python" else "openssl" if prefix == "OpenSSL" else prefix
        if name in components:
            components[name]["license_files"].append(relative)
    for name, item in sorted(components.items()):
        item["files"] = sorted(set(item["files"]))
        item["license_files"] = sorted(set(item["license_files"]))
        if name == "autohijdra":
            item["license_files"] = ["LICENSE", "NOTICE"]
        if not item["license_files"]:
            gaps.append(f"{name}: no license text collected")
    if "pyinstaller" in components and not any(
        path.startswith("pyinstaller/") and Path(path).name == "COPYING.txt" for path in files
    ):
        gaps.append("pyinstaller: COPYING.txt with bootloader exception missing")
    if "python" in components and "Python/LICENSE.txt" not in files:
        gaps.append("python: full interpreter LICENSE.txt missing")
    if "Python/ACKNOWLEDGEMENTS.rst" not in files:
        gaps.append("python: version-matched incorporated-software acknowledgements missing")
    if "openssl" in components and not any(
        path.startswith("OpenSSL/") and "LICENSE" in Path(path).name for path in files
    ):
        gaps.append("openssl: required license text missing")
    inventory = {
        "schema_version": 1, "platform": sys.platform,
        "python_version": platform.python_version(),
        "components": [components[name] for name in sorted(components)],
        "native_libraries": sorted(native, key=lambda item: item["file"]),
        "runtime_hooks": sorted(hooks),
        "license_files": [files[name] for name in sorted(files)],
        "required_missing": gaps,
        "review_gaps": [],
    }
    path = output / "BUNDLED_COMPONENTS.json"
    path.write_text(json.dumps(inventory, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if gaps:
        raise ValueError("required installer attribution missing: " + "; ".join(gaps))
    return [(f"{folder}/{Path(source).name}", source, "DATA") for source, folder in datas] + [
        ("licenses/BUNDLED_COMPONENTS.json", str(path), "DATA")]


def missing_license_texts() -> list[str]:
    """Bundled distributions for which no licence file would be shipped."""
    covered_elsewhere = {"pyside6-essentials", "shiboken6", "autohijdra"}
    return sorted(
        name for name, distribution in bundled_distributions().items()
        if distribution is not None and name not in covered_elsewhere
        and not license_files(distribution)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="print what would be collected")
    parser.add_argument("--output", type=Path, help="copy the files into this directory")
    args = parser.parse_args(argv)
    datas = license_datas()
    for name, distribution in sorted(bundled_distributions().items()):
        if distribution is None:
            print(f"note: {name} is not installed here; nothing collected for it", file=sys.stderr)
    for name in missing_license_texts():
        print(f"warning: {name} ships no licence file in its metadata", file=sys.stderr)
    if args.output is not None:
        for source, folder in datas:
            target = args.output / Path(folder).relative_to(BUNDLE_DIRECTORY)
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target / Path(source).name)
    if args.list or args.output is None:
        for source, folder in datas:
            print(f"{folder}/{Path(source).name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
